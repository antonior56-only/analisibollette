#!/usr/bin/env python3
"""
Sincronizzazione automatica silenziosa ARERA -> GitHub (Bollette Pro).
1) Controlla se ha già sincronizzato oggi (evita ripetizioni se il PC viene riavviato più volte).
2) Esegue retry automatico di rete (utile all'avvio di Windows quando il Wi-Fi impiega alcuni secondi).
3) Scarica gli Open Data ufficiali ARERA di oggi (Domestico & Impresa, Fisso & Variabile).
4) Confronta lo SHA1 Git blob e pubblica arera_offers.json e arera_offers.js su GitHub solo se cambiati.
"""

import base64
import datetime
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
TOKEN_FILE = SCRIPT_DIR / ".github_token"
STATE_FILE = SCRIPT_DIR / ".last_sync_date"
LOG_FILE = SCRIPT_DIR / "sync_arera.log"

GITHUB_OWNER = "antonior56-only"
GITHUB_REPO = "analisibollette"
GITHUB_BRANCH = "main"
EC_GITHUB_REPO = "offertelucegas"
EC_GITHUB_BRANCH = "main"

sys.path.insert(0, str(SCRIPT_DIR))
import fetch_arera_opendata  # noqa: E402


def log(msg):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def git_blob_sha1(raw_bytes):
    header = f"blob {len(raw_bytes)}\0".encode("ascii")
    return hashlib.sha1(header + raw_bytes).hexdigest()


def github_api(method, path, token, payload=None, repo=GITHUB_REPO):
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{repo}/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "BollettePro-AutoSync/1.2",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_file_to_github(rel_path, local_path, token, commit_msg, repo=GITHUB_REPO, branch=GITHUB_BRANCH):
    raw_bytes = local_path.read_bytes()
    local_sha = git_blob_sha1(raw_bytes)
    b64_content = base64.b64encode(raw_bytes).decode("ascii")

    sha = None
    try:
        existing = github_api("GET", f"contents/{rel_path}?ref={branch}", token, repo=repo)
        sha = existing.get("sha")
        if sha and sha == local_sha:
            log(f"[SKIP] {repo}/{rel_path} è già identico su GitHub (SHA {sha[:8]}).")
            return False
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise

    body = {
        "message": commit_msg,
        "content": b64_content,
        "branch": branch,
    }
    if sha:
        body["sha"] = sha
    github_api("PUT", f"contents/{rel_path}", token, body, repo=repo)
    log(f"[OK] Pubblicato {repo}/{rel_path} ({len(raw_bytes):,} byte) su GitHub.")
    return True


def main():
    force = "--force" in sys.argv
    today_str = datetime.date.today().isoformat()

    if not force and STATE_FILE.exists():
        last_done = STATE_FILE.read_text(encoding="utf-8").strip()
        if last_done == today_str:
            log(f"Già sincronizzato oggi ({today_str}). Nessuna azione necessaria.")
            return 0

    if not TOKEN_FILE.exists():
        log("ERRORE: Token GitHub mancante. Esegui prima setup_auto_sync.bat.")
        return 1

    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not token:
        log("ERRORE: File .github_token vuoto.")
        return 1

    max_attempts = 1 if force else 4
    for attempt in range(1, max_attempts + 1):
        log(f"Avvio download Open Data ufficiali ARERA (tentativo {attempt}/{max_attempts})...")
        try:
            fetch_arera_opendata.main()
            commit_msg = f"Aggiornamento automatico Open Data ARERA ({today_str})"
            upload_file_to_github("arera_offers.json", ROOT_DIR / "arera_offers.json", token, commit_msg, repo=GITHUB_REPO, branch=GITHUB_BRANCH)
            upload_file_to_github("arera_offers.js", ROOT_DIR / "arera_offers.js", token, commit_msg, repo=GITHUB_REPO, branch=GITHUB_BRANCH)
            if (ROOT_DIR / "ec_arera_data.json").exists():
                upload_file_to_github("arera_data.json", ROOT_DIR / "ec_arera_data.json", token, commit_msg, repo=EC_GITHUB_REPO, branch=EC_GITHUB_BRANCH)
            if (ROOT_DIR / "ec_arera_data.js").exists():
                upload_file_to_github("arera_data.js", ROOT_DIR / "ec_arera_data.js", token, commit_msg, repo=EC_GITHUB_REPO, branch=EC_GITHUB_BRANCH)
            STATE_FILE.write_text(today_str, encoding="utf-8")
            log("OK - Sincronizzazione completata per analisibollette e offertelucegas!")
            return 0
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")[:300]
            log(f"ERRORE GitHub API ({e.code}): {err_body}")
            if e.code in (401, 403, 404, 422):
                return 1
        except Exception as exc:
            log(f"ERRORE tentativo {attempt}: {exc}")

        if attempt < max_attempts:
            time.sleep(25)

    return 1


if __name__ == "__main__":
    sys.exit(main())
