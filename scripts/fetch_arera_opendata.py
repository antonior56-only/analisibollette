#!/usr/bin/env python3
"""
Scarica gli Open Data ufficiali del Portale Offerte ARERA (Acquirente Unico)
per Energia Elettrica (Luce) e Gas Naturale (Mercato Libero Domestico),
parsa tutte le offerte attive (Prezzo Fisso e Prezzo Variabile con TUTTI i codici indice ARERA),
e genera `arera_offers.json` + `arera_offers.js` pronti per Bollette Pro (GitHub Pages e locale).

Zero dipendenze esterne: usa solo la libreria standard Python 3.
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
VENDORS_PATH = Path(__file__).resolve().parent / "vendors.json"
OUT_JSON = ROOT_DIR / "arera_offers.json"
OUT_JS = ROOT_DIR / "arera_offers.js"
EC_OUT_JSON = ROOT_DIR / "ec_arera_data.json"
EC_OUT_JS = ROOT_DIR / "ec_arera_data.js"
EC_LOCAL_DIR = Path(r"C:\Users\ar\Downloads\offertelucegas")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/xml,text/xml,text/csv,*/*;q=0.9",
    "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": "https://www.ilportaleofferte.it/portaleOfferte/it/open-data.page",
}


def http_get_bytes(url, timeout=35):
    """Scarica un URL usando curl (con header browser reali e HTTP/2), con fallback automatico a urllib."""
    curl_bin = shutil.which("curl")
    curl_err = None
    if curl_bin:
        cmd = [
            curl_bin, "-fsSL",
            "--connect-timeout", "12",
            "--max-time", str(timeout),
            "-A", HEADERS["User-Agent"],
            "-H", "Accept: " + HEADERS["Accept"],
            "-H", "Accept-Language: " + HEADERS["Accept-Language"],
            "-H", "Referer: " + HEADERS["Referer"],
            url,
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode == 0 and res.stdout:
            return res.stdout
        curl_err = res.stderr.decode("utf-8", errors="ignore").strip()
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception as exc:
        raise RuntimeError(f"curl: {curl_err or 'n/a'} | urllib: {exc}") from exc

# Riferimenti ufficiali di fallback (aggiornati a Novembre 2026) nel caso il CSV storico ARERA sia fermo a mesi precedenti
DEFAULT_INDICES = {
    "punNetto": 0.248850,       # €/kWh netto perdite (GME Nov 2026)
    "psvCmem": 0.964319,        # €/Smc CMEM,m ARERA (Nov 2026)
    "meseRif": "Novembre 2026",
    "meseIso": "2026-11",
}

# Quote Forward 4 trimestri Acquirente Unico / Portale Offerte (art. 17 Regolamento ARERA) — calibrate su Portale Offerte (16 Dic. 2026)
DEFAULT_FORWARDS = {
    "labels": ["Q4-2026", "Q1-2027", "Q2-2027", "Q3-2027"],
    "luce": [0.193701, 0.140615, 0.155169, 0.222347],   # €/kWh netto perdite (media 0,1780 €/kWh — calibrato su Portale Offerte 16/12/2026)
    "gas": [1.070291, 0.862959, 0.813926, 1.075256],    # €/Smc PSV forward (media stagionale 0,9494 €/Smc — Dic. 2026)
    "luceWeights": [0.25, 0.25, 0.25, 0.25],
    "gasWeights": [0.35, 0.40, 0.15, 0.10],             # profilo stagionale riscaldamento domestico
    "updatedLabel": "Calibrato su Portale Offerte ARERA (16 Dic. 2026)",
    "source": "Portale Offerte ARERA / Acquirente Unico",
}

ENJOY_FORWARD_URL = "https://www.enjoyenergy.it/guide/guida-luce-gas/guida-indici-energetici-italia/"

CSV_INDICES_URL = (
    "https://www.ilportaleofferte.it/portaleOfferte/resources/cms/documents/"
    "5d6f1085b4d5f20821af55764e647671.csv"
)


def parse_float(val):
    if val is None:
        return None
    s = str(val).strip().replace(",", ".")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_arera_date(val):
    """Parsa date ARERA tipo '04/12/2026_00:00:00' o '2026-12-04'."""
    if not val:
        return None
    s = str(val).strip().split("_")[0].split(" ")[0]
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def local_name(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def child_text(elem, name):
    if elem is None:
        return ""
    for ch in elem:
        if local_name(ch.tag) == name:
            return (ch.text or "").strip()
    return ""


def find_children(elem, name):
    if elem is None:
        return []
    return [ch for ch in elem if local_name(ch.tag) == name]


def find_descendants(elem, name):
    if elem is None:
        return []
    return [n for n in elem.iter() if local_name(n.tag) == name]


def fetch_latest_indices():
    """Tenta di leggere il CSV storico ARERA; usa il dato più recente tra CSV e DEFAULT_INDICES."""
    idx = dict(DEFAULT_INDICES)
    history_map = {}
    try:
        raw_csv = http_get_bytes(CSV_INDICES_URL, timeout=15)
        lines = raw_csv.decode("utf-8-sig", errors="ignore").splitlines()
        best_ym = ""
        best_pun = None
        best_psv = None
        for line in lines[1:]:
            cols = line.split(";")
            if len(cols) < 3:
                continue
            ym_raw = cols[0].strip()
            if len(ym_raw) >= 6 and ym_raw[:6].isdigit():
                ym = ym_raw[:4] + "-" + ym_raw[4:6]
                pun = parse_float(cols[1])
                psv = parse_float(cols[2])
                cmem = parse_float(cols[4]) if len(cols) > 4 else None
                gas_val = cmem if (cmem and cmem > 0) else psv
                if pun and gas_val:
                    history_map[ym] = {
                        "date": ym + "-01",
                        "pun": round(pun, 6),
                        "psv": round(gas_val, 6),
                    }
                if ym >= best_ym and pun and gas_val:
                    best_ym = ym
                    best_pun = pun
                    best_psv = gas_val
        if best_ym and best_ym > idx["meseIso"]:
            idx["punNetto"] = round(best_pun, 6)
            idx["psvCmem"] = round(best_psv, 6)
            idx["meseIso"] = best_ym
            months_it = [
                "", "Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno",
                "Luglio", "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"
            ]
            y, m = int(best_ym[:4]), int(best_ym[5:7])
            idx["meseRif"] = f"{months_it[m]} {y}"
    except Exception as exc:
        print(f"[WARN] CSV indici ARERA non leggibile ({exc}), uso indici ufficiali {idx['meseRif']}.")
    history_map.setdefault(
        idx["meseIso"],
        {"date": idx["meseIso"] + "-01", "pun": idx["punNetto"], "psv": idx["psvCmem"]},
    )
    history = [history_map[k] for k in sorted(history_map.keys(), reverse=True)[:12]]
    return idx, history


def fetch_latest_forwards():
    """
    Tenta di aggiornare automaticamente i 4 forward trimestrali Acquirente Unico dalla pagina pubblica
    Enjoy Energy; se la struttura cambia o non è raggiungibile, usa DEFAULT_FORWARDS.
    """
    fw = json.loads(json.dumps(DEFAULT_FORWARDS))
    try:
        html = http_get_bytes(ENJOY_FORWARD_URL, timeout=15).decode("utf-8", errors="ignore")
        # Cerca 4 righe tipo Q4-2026 / Q1-2027 ... con valori F0 luce (0,08..0,45) e PSV gas (0,30..1,80)
        rows = re.findall(
            r"(Q[1-4][-/\s]?202[6-9])[^0-9]{1,80}(\d[.,]\d{4,6}).{1,260}?(\d[.,]\d{4,6})",
            re.sub(r"<[^>]+>", " ", html),
            re.I | re.S,
        )
        parsed = []
        seen_q = set()
        for q_lbl, v1_s, v2_s in rows:
            q_norm = re.sub(r"[\s/]+", "-", q_lbl.upper())
            if q_norm in seen_q:
                continue
            v1 = parse_float(v1_s)
            v2 = parse_float(v2_s)
            if v1 and v2 and (0.07 <= v1 <= 0.45) and (0.25 <= v2 <= 1.80):
                seen_q.add(q_norm)
                parsed.append((q_norm, round(v1, 6), round(v2, 6)))
            if len(parsed) == 4:
                break
        if len(parsed) == 4:
            fw["labels"] = [x[0] for x in parsed]
            fw["luce"] = [x[1] for x in parsed]
            fw["gas"] = [x[2] for x in parsed]
            fw["updatedLabel"] = f"Auto-aggiornato ({datetime.date.today().strftime('%d/%m/%Y')})"
            print(f"[OK] Forward 4 trimestri letti da Enjoy Energy: {fw['labels']} Luce={fw['luce']} Gas={fw['gas']}")
        else:
            print(f"[INFO] Tabella forward non riconosciuta automaticamente ({len(parsed)}/4), uso default {fw['labels']}.")
    except Exception as exc:
        print(f"[INFO] Lettura automatica forward saltata ({exc}), uso default {fw['labels']}.")
    return fw


def download_arera_xml(kind, max_days_back=10):
    """Scarica l'XML ufficiale Open Data ARERA più recente (kind: 'E' Luce, 'G' Gas), coprendo anche ponti/festività."""
    today = datetime.date.today()
    for delta in range(max_days_back):
        d = today - datetime.timedelta(days=delta)
        ymd = d.strftime("%Y%m%d")
        period = d.strftime("%Y_%m")
        filename = f"PO_Offerte_{kind}_MLIBERO_{ymd}.xml"
        url = f"https://www.ilportaleofferte.it/portaleOfferte/resources/opendata/csv/offerteML/{period}/{filename}"
        try:
            raw = http_get_bytes(url, timeout=40)
            if len(raw) > 10000:
                print(f"[OK] Scaricato {filename} ({len(raw):,} byte)")
                return raw, d.isoformat(), filename
        except Exception as exc:
            print(f"[INFO] {filename} non disponibile ({exc})")
    raise RuntimeError(f"Impossibile scaricare XML ARERA tipo {kind} negli ultimi {max_days_back} giorni.")


def clean_vendor_name(raw_name):
    if not raw_name:
        return "Fornitore"
    s = re.sub(r"\s+", " ", raw_name).strip()
    return s


def extract_withdrawal_penalty(elem):
    """
    Estrae da <CondizioniContrattuali> l'eventuale presenza di oneri/penali di recesso anticipato
    (TIPOLOGIA_CONDIZIONE == '05', Delibera ARERA 250/2023/R/com).
    Restituisce (has_penalty: bool, description: str).
    """
    descs = []
    for cond in find_descendants(elem, "CondizioniContrattuali"):
        if child_text(cond, "TIPOLOGIA_CONDIZIONE") == "05":
            d = re.sub(r"\s+", " ", child_text(cond, "DESCRIZIONE") or "").strip()
            if re.search(r"\b(nessun[ao]?\s+(onere|penale)|non\s+(è|sono)\s+previst)", d, re.I):
                continue
            descs.append(d or "Previsti oneri in caso di recesso anticipato.")
    if not descs:
        return False, ""
    full = " · ".join(dict.fromkeys(descs))
    if len(full) > 260:
        full = full[:257].rstrip() + "…"
    return True, full


def parse_xml_offers(xml_bytes, commodity, vendors_map, indices):
    """
    Parsa tutte le offerte attive dall'XML Open Data ARERA per:
    - Domestico (TIPO_CLIENTE == '01'): Fisso e Variabile
    - Altri Usi / Impresa (TIPO_CLIENTE == '02'): Fisso e Variabile
    """
    today = datetime.date.today()
    is_gas = commodity == "gas"
    base_index = indices["psvCmem"] if is_gas else indices["punNetto"]

    fix_offers = []
    var_offers = []
    fix_biz_offers = []
    var_biz_offers = []
    total_seen = 0
    skipped_inactive = 0

    import io
    context = ET.iterparse(io.BytesIO(xml_bytes), events=("end",))
    for _event, elem in context:
        if local_name(elem.tag) != "offerta":
            continue
        total_seen += 1

        try:
            ident = next((c for c in elem if local_name(c.tag) == "IdentificativiOfferta"), None)
            det = next((c for c in elem if local_name(c.tag) == "DettaglioOfferta"), None)
            val = next((c for c in elem if local_name(c.tag) == "ValiditaOfferta"), None)
            if det is None:
                elem.clear()
                continue

            # Domestico (01) oppure Altri Usi / Impresa (02)
            tipo_cliente = child_text(det, "TIPO_CLIENTE")
            if tipo_cliente not in ("01", "02"):
                elem.clear()
                continue
            is_biz = tipo_cliente == "02"

            # Solo offerte singole (escludi offerte dual-fuel obbligatorie)
            offerta_singola = child_text(det, "OFFERTA_SINGOLA").upper()
            if offerta_singola == "NO":
                elem.clear()
                continue

            # Solo offerte attivabili per Cambio Fornitore (01) o Tutte (99)
            att_codes = [c.text.strip() for c in det if local_name(c.tag) == "TIPOLOGIA_ATT_CONTR" and c.text]
            if att_codes and ("01" not in att_codes) and ("99" not in att_codes):
                elem.clear()
                continue

            # Accetta sia Prezzo Fisso (01) sia Prezzo Variabile (02) con formula ufficiale ARERA:
            # Luce Variabile: (PUN + spread) * 1.10; Gas Variabile: CMEM,m + spread
            tipo_offerta = child_text(det, "TIPO_OFFERTA")
            if tipo_offerta not in ("01", "02"):
                elem.clear()
                continue
            is_var = tipo_offerta == "02"

            # Validità temporale attiva oggi
            d_start = parse_arera_date(child_text(val, "DATA_INIZIO")) if val is not None else None
            d_end = parse_arera_date(child_text(val, "DATA_FINE")) if val is not None else None
            if (d_start and today < d_start) or (d_end and today > d_end):
                skipped_inactive += 1
                elem.clear()
                continue

            # Escludi offerte con restrizioni territoriali strette (es. solo pochi comuni) nella classifica nazionale.
            # Nel tracciato SII ARERA <ZoneOfferta> è l'UNIONE di Regioni intere + Province intere + singoli Comuni extra
            # (es. Hera Comm copre 15 Regioni intere + 12 Province + 588 Comuni -> ~85% d'Italia, NON è un'offerta locale!).
            zone_node = next((c for c in elem if local_name(c.tag) == "ZoneOfferta"), None)
            is_local_only = False
            if zone_node is not None:
                regioni = [c.text.strip() for c in zone_node if local_name(c.tag) == "REGIONE" and c.text]
                province = [c.text.strip() for c in zone_node if local_name(c.tag) == "PROVINCIA" and c.text]
                comuni = [c.text.strip() for c in zone_node if local_name(c.tag) == "COMUNE" and c.text]
                approx_prov_cov = (len(regioni) * 5.0) + len(province) + (len(comuni) / 80.0)
                if (regioni or province or comuni) and len(regioni) < 10 and approx_prov_cov < 38:
                    is_local_only = True
            if is_local_only:
                elem.clear()
                continue

            # Estrai eventuali limiti di consumo (CONSUMO_MIN / CONSUMO_MAX) da CaratteristicheOfferta
            car_node = next((c for c in elem if local_name(c.tag) == "CaratteristicheOfferta"), None)
            consumo_min = parse_float(child_text(car_node, "CONSUMO_MIN")) if car_node is not None else None
            consumo_max = parse_float(child_text(car_node, "CONSUMO_MAX")) if car_node is not None else None

            piva = child_text(ident, "PIVA_UTENTE") if ident is not None else ""
            cod_offerta = child_text(ident, "COD_OFFERTA") if ident is not None else ""
            nome_offerta = child_text(det, "NOME_OFFERTA") or "Offerta"
            descr_offerta = child_text(det, "DESCRIZIONE")
            desc_all = (nome_offerta + " " + descr_offerta).lower()

            # Escludi offerte riservate a convenzioni chiuse / dipendenti / forze armate non sottoscrivibili dal pubblico generale
            if re.search(r"\b(convenzione\s+gdf|guardia\s+di\s+finanza|forze\s+armate|riservat[ao]\s+ai\s+dipendenti|collaboratori\d*|dipendenti\s+del\s+gruppo)\b", desc_all, re.I):
                elem.clear()
                continue

            contatti = next((c for c in det if local_name(c.tag) == "Contatti"), None)
            raw_url_off = child_text(contatti, "URL_OFFERTA") if contatti is not None else ""
            raw_url_site = child_text(contatti, "URL_SITO_VENDITORE") if contatti is not None else ""
            offer_url = raw_url_off or raw_url_site
            if offer_url and not re.match(r"^https?://", offer_url, re.I):
                offer_url = "https://" + offer_url.lstrip("/")

            fornitore = clean_vendor_name(vendors_map.get(piva, ""))
            # Includi solo operatori presenti nel registro ufficiale vendors.json (niente P.IVA sconosciute/generiche)
            if not fornitore or fornitore == "Fornitore":
                elem.clear()
                continue

            tipo_prezzo_node = next((c for c in elem if local_name(c.tag) == "TipoPrezzo"), None)
            fasce_code = child_text(tipo_prezzo_node, "TIPOLOGIA_FASCE") if tipo_prezzo_node is not None else ""
            fascia_label = "" if is_gas else ("Monoraria" if fasce_code == "01" else ("A fasce" if fasce_code else ""))

            # Estrai riferimento indice per offerte variabili (nel tracciato SII il nodo padre può essere RiferimentiPrezzoEnergia o RiferimentoPrezzoEnergia)
            idx_nodes = find_descendants(elem, "IDX_PREZZO_ENERGIA")
            idx_code = (idx_nodes[0].text or "").strip() if (idx_nodes and idx_nodes[0].text) else ""
            if is_var and idx_code:
                # Accetta solo indici PUN (Luce: 01..05, 12, 13) e PSV/CMEM (Gas: 06..08, 14); scarta TTF/PFOR/MGP/99 non compatibili
                allowed_luce_idx = {"01", "02", "03", "04", "05", "12", "13"}
                allowed_gas_idx = {"06", "07", "08", "14"}
                if (not is_gas and idx_code not in allowed_luce_idx) or (is_gas and idx_code not in allowed_gas_idx):
                    elem.clear()
                    continue

            # Estrai componenti prezzo da ComponenteImpresa classificando per UNITA_MISURA (01=€/anno, 02=€/kW, 05=€/mese, 03=€/kWh, 04=€/Smc)
            fixed_annual = 0.0
            energy_bands = {}  # fascia -> list of prices
            energy_flat = []
            want_energy_um = "04" if is_gas else "03"
            ref_cons = (1500.0 if is_biz else 800.0) if is_gas else (5000.0 if is_biz else 2000.0)
            ref_kw = 6.0 if is_biz else 3.0

            for comp in find_descendants(elem, "ComponenteImpresa"):
                intervalli = find_descendants(comp, "IntervalloPrezzi")
                if not intervalli:
                    continue
                comp_bands = {}
                comp_flat = []
                comp_fixed = []
                for iv in intervalli:
                    p = parse_float(child_text(iv, "PREZZO"))
                    if p is None:
                        continue
                    # Se l'intervallo ha scaglioni CONSUMO_DA / CONSUMO_A, pesa la quota effettiva sul consumo di riferimento
                    c_da = parse_float(child_text(iv, "CONSUMO_DA"))
                    c_a = parse_float(child_text(iv, "CONSUMO_A"))
                    tier_weight = 1.0
                    if c_da is not None or c_a is not None:
                        lo = max(0.0, c_da or 0.0)
                        hi = c_a if (c_a is not None and c_a > lo) else ref_cons
                        if lo >= ref_cons:
                            continue
                        tier_weight = max(0.0, min(ref_cons, hi) - lo) / ref_cons
                        if tier_weight <= 0:
                            continue

                    # Peso temporale se presente PeriodoValidita con DURATA < 12 mesi
                    pv_node = next((c for c in iv if local_name(c.tag) == "PeriodoValidita"), None)
                    dur_m = parse_float(child_text(pv_node, "DURATA")) if pv_node is not None else None
                    time_weight = (min(12.0, dur_m) / 12.0) if (dur_m and 0 < dur_m < 12) else 1.0

                    um = child_text(iv, "UNITA_MISURA")  # 01=€/anno, 02=€/kW, 03=€/kWh, 04=€/Smc, 05=€/mese
                    if um == "01":
                        comp_fixed.append((p * time_weight, time_weight))
                    elif um == "05":
                        comp_fixed.append((p * 12.0 * time_weight, time_weight))
                    elif um == "02" and not is_gas:
                        comp_fixed.append((p * ref_kw * time_weight, time_weight))
                    elif um == want_energy_um:
                        fascia = child_text(iv, "FASCIA_COMPONENTE")  # 01=Mono, 02=F1, 03=F2, 04=F3, 05/06/07=F23
                        if fascia in ("06", "07"):
                            fascia = "05"
                        w_tot = tier_weight * time_weight
                        if fascia in ("02", "03", "04", "05"):
                            comp_bands.setdefault(fascia, []).append((p, w_tot))
                        else:
                            comp_flat.append((p, w_tot))
                if comp_fixed:
                    # Se ci sono più periodi temporali distinti somma le quote pesate, altrimenti media
                    w_sum = sum(w for _, w in comp_fixed)
                    if len(comp_fixed) > 1 and w_sum <= 1.05:
                        fixed_annual += sum(val for val, _ in comp_fixed)
                    else:
                        fixed_annual += sum(val for val, _ in comp_fixed) / len(comp_fixed)
                if comp_bands:
                    for f_k, pairs in comp_bands.items():
                        w_s = sum(w for _, w in pairs)
                        val_f = (sum(p_v * w for p_v, w in pairs) / w_s) if w_s > 0 else (sum(p_v for p_v, _ in pairs) / len(pairs))
                        energy_bands.setdefault(f_k, []).append(val_f)
                elif comp_flat:
                    w_s = sum(w for _, w in comp_flat)
                    val_fl = (sum(p_v * w for p_v, w in comp_flat) / w_s) if w_s > 0 else (sum(p_v for p_v, _ in comp_flat) / len(comp_flat))
                    energy_flat.append(val_fl)

            # Calcola prezzo unitario medio ponderato (profilo domestico ARERA: 39,5% F1, 27% F2, 33,5% F3)
            unit_sum = sum(energy_flat)
            if energy_bands:
                f1 = sum(energy_bands.get("02", [])) if "02" in energy_bands else None
                f2 = sum(energy_bands.get("03", [])) if "03" in energy_bands else None
                f3 = sum(energy_bands.get("04", [])) if "04" in energy_bands else None
                f23 = sum(energy_bands.get("05", [])) if "05" in energy_bands else None
                if f1 is not None and f2 is not None and f3 is not None:
                    unit_sum += 0.395 * f1 + 0.270 * f2 + 0.335 * f3
                elif f1 is not None and f23 is not None:
                    unit_sum += 0.395 * f1 + 0.605 * f23
                else:
                    band_means = [sum(v) for v in energy_bands.values()]
                    unit_sum += sum(band_means) / len(band_means)

            # Verifica se il venditore Luce dichiara dispacciamento proprio fisso (solo TIPO_DISPACCIAMENTO == '13', es. VALORE_DISP=0.000000 già incluso nel prezzo)
            # senza dispacciamento regolato ARERA (01..12, 14): in tal caso non va sommato CDISPd (0,016776 €/kWh) due volte!
            include_disp = False
            if not is_gas:
                disp_nodes = find_descendants(elem, "Dispacciamento")
                disp_codes = {child_text(dn, "TIPO_DISPACCIAMENTO") for dn in disp_nodes if child_text(dn, "TIPO_DISPACCIAMENTO")}
                if disp_codes and disp_codes == {"13"}:
                    extra_disp = sum(parse_float(child_text(dn, "VALORE_DISP")) or 0.0 for dn in disp_nodes)
                    if 0.0 <= extra_disp <= 0.08:
                        unit_sum += extra_disp
                        include_disp = True

            # Verifica plausibilità prezzi
            max_fix = 600 if is_biz else 360
            if fixed_annual < -100 or fixed_annual > max_fix:
                elem.clear()
                continue

            if is_var:
                # Per offerte variabili: unit_sum è lo SPREAD rispetto all'indice (PUN o PSV)
                # Filtra eventuali offerte anomale che hanno già incluso l'indice dentro PREZZO
                spread = unit_sum
                if is_gas:
                    if spread < -0.05 or spread > 0.60:
                        elem.clear()
                        continue
                    final_unit = round(base_index + spread, 4)
                else:
                    if spread < -0.02 or spread > 0.25:
                        elem.clear()
                        continue
                    final_unit = round(base_index + spread, 5)
            else:
                spread = None
                if is_gas:
                    if unit_sum <= 0.25 or unit_sum > 2.50:
                        elem.clear()
                        continue
                    final_unit = round(unit_sum, 4)
                else:
                    if unit_sum <= 0.06 or unit_sum > 0.80:
                        elem.clear()
                        continue
                    final_unit = round(unit_sum, 5)

            # Controlla se i prezzi Luce nell'XML includono già perdite (nel tracciato ARERA PREZZO_BASE è di norma lordo perdite per fisso, netto per PUN)
            include_perdite = (not is_gas) and (not is_var)

            # Sconto automatico primo anno (art. 14-16 Reg. ARERA: solo sconti automatici maturati entro i primi 12 mesi, senza scaglioni minimi)
            bonus_anno = 0.0
            for sc in find_descendants(elem, "Sconto"):
                cond_node = next((c for c in sc if local_name(c.tag) == "Condizione"), None)
                cond_code = child_text(cond_node, "CONDIZIONE_APPLICAZIONE") if cond_node is not None else "99"
                # 00 = sempre applicabile / 01 = attivazione web/SDD; scarta sconti con prodotti/hardware extra nella descrizione
                sc_desc = (child_text(sc, "NOME") + " " + child_text(sc, "DESCRIZIONE")).lower()
                if cond_code not in ("00", "01") or re.search(r"\b(acquist|prodotto|kit|stay\s+tech|fotovolta|caldaia|climatizz)\b", sc_desc):
                    continue
                pv_sc = next((c for c in sc if local_name(c.tag) == "PeriodoValidita"), None)
                mese_val = parse_float(child_text(pv_sc, "MESE_VALIDITA")) if pv_sc is not None else None
                if mese_val and mese_val > 12:
                    continue
                dur_sc = parse_float(child_text(pv_sc, "DURATA")) if pv_sc is not None else None
                for ps in find_children(sc, "PrezziSconto"):
                    if parse_float(child_text(ps, "VALIDO_DA")) not in (None, 0.0):
                        continue
                    um = child_text(ps, "UNITA_MISURA")
                    val_sc = parse_float(child_text(ps, "PREZZO"))
                    if not val_sc or val_sc <= 0:
                        continue
                    if um in ("01", ""):
                        # Se lo sconto totale è spalmato su >12 mesi (es. 24 o 36 mesi), accredita solo la quota dei primi 12 mesi
                        first_yr = val_sc * (12.0 / dur_sc) if (dur_sc and dur_sc > 12) else val_sc
                        if first_yr <= 180:
                            bonus_anno += first_yr
                    elif um == "05":
                        months = min(12.0, dur_sc) if (dur_sc and dur_sc > 0) else 12.0
                        first_yr = val_sc * months
                        if first_yr <= 180:
                            bonus_anno += first_yr

            # Costo indicativo per ordinamento (Domestico: 2000 kWh / 800 Smc; Impresa: 5000 kWh / 1500 Smc)
            if is_gas:
                ref_c = 1500.0 if is_biz else 800.0
                rank_cost = ref_c * final_unit + fixed_annual - bonus_anno
            else:
                ref_c = 5000.0 if is_biz else 2000.0
                p_lordo = final_unit if include_perdite else final_unit * 1.10
                disp_rank = 0.0 if include_disp else 0.016776
                rank_cost = ref_c * (p_lordo + disp_rank) + fixed_annual - bonus_anno

            has_penalty, penalty_desc = extract_withdrawal_penalty(elem)

            rec = {
                "nome": f"{fornitore} — {nome_offerta}",
                "fornitore": fornitore,
                "offerta": nome_offerta,
                "codice": cod_offerta,
                "scadenza": d_end.strftime("%d/%m/%Y") if d_end else "",
                "fascia": fascia_label,
                "url": offer_url,
                "quotaFissaAnno": round(fixed_annual, 2),
                "bonusAnno": round(bonus_anno, 2),
                "penaleRecesso": has_penalty,
                "_rank": round(rank_cost, 2),
            }
            if has_penalty and penalty_desc:
                rec["penaleRecessoDesc"] = penalty_desc
            if consumo_min and consumo_min > 0:
                rec["consumoMin"] = round(consumo_min, 0)
            if consumo_max and 500 <= consumo_max < 9000000:
                rec["consumoMax"] = round(consumo_max, 0)
            if is_gas:
                rec["prezzoSmc"] = final_unit
                if is_var:
                    rec["spread"] = round(spread, 4)
                    rec["idxCode"] = idx_code or "PSV"
                    rec["nota"] = f"Cod. {cod_offerta} • PSV + {spread:.4f} €/Smc • scad. {rec['scadenza']}"
                else:
                    rec["nota"] = f"Cod. {cod_offerta} • Fisso {final_unit:.4f} €/Smc • scad. {rec['scadenza']}"
            else:
                rec["prezzoNetto"] = final_unit
                rec["includePerdite"] = include_perdite
                if include_disp:
                    rec["includeDisp"] = True
                if is_var:
                    rec["spread"] = round(spread, 4)
                    rec["idxCode"] = idx_code or "PUN"
                    rec["nota"] = f"Cod. {cod_offerta} • PUN + {spread:.4f} €/kWh • scad. {rec['scadenza']}"
                else:
                    rec["nota"] = f"Cod. {cod_offerta} • Fisso {final_unit:.4f} €/kWh • scad. {rec['scadenza']}"

            if is_biz:
                if is_var:
                    var_biz_offers.append(rec)
                else:
                    fix_biz_offers.append(rec)
            else:
                if is_var:
                    var_offers.append(rec)
                else:
                    fix_offers.append(rec)
        finally:
            elem.clear()

    def dedup_and_top(lst, limit=25):
        if not lst:
            return []
        seen_keys = set()
        unique_items = []
        lst.sort(key=lambda x: x["_rank"])
        for item in lst:
            # Distingue anche fascia (Monoraria vs A fasce) e bonusAnno per non perdere varianti reali
            k = (
                item["fornitore"].lower(),
                item.get("prezzoSmc", item.get("prezzoNetto")),
                item["quotaFissaAnno"],
                item.get("bonusAnno", 0.0),
                item.get("fascia", ""),
            )
            if k in seen_keys:
                continue
            seen_keys.add(k)
            unique_items.append(item)

        # Prendi le migliori sul consumo medio + garantisci presenza delle top 3 a minor canone fisso (bassi consumi) e top 3 a minor prezzo unitario (alti consumi)
        selected = list(unique_items[: max(1, limit - 6)])
        selected_codes = {x["codice"] for x in selected}
        by_low_fixed = sorted(unique_items, key=lambda x: (x["quotaFissaAnno"] - x.get("bonusAnno", 0.0), x["_rank"]))
        by_low_unit = sorted(unique_items, key=lambda x: (x.get("prezzoSmc", x.get("prezzoNetto", 999.0)), x["_rank"]))
        for extra_pool in (by_low_fixed[:4], by_low_unit[:4], unique_items):
            for cand in extra_pool:
                if len(selected) >= limit:
                    break
                if cand["codice"] not in selected_codes:
                    selected.append(cand)
                    selected_codes.add(cand["codice"])

        selected.sort(key=lambda x: x["_rank"])
        return [{kk: vv for kk, vv in item.items() if kk != "_rank"} for item in selected[:limit]]

    top_fix = dedup_and_top(fix_offers, 25)
    top_var = dedup_and_top(var_offers, 25)
    top_fix_biz = dedup_and_top(fix_biz_offers, 25)
    top_var_biz = dedup_and_top(var_biz_offers, 25)
    print(
        f"[{commodity.upper()}] Viste {total_seen} offerte (scadute: {skipped_inactive}) -> "
        f"Domestico: {len(fix_offers)} fis/{len(var_offers)} var (top {len(top_fix)}+{len(top_var)}) | "
        f"Impresa/AltriUsi: {len(fix_biz_offers)} fis/{len(var_biz_offers)} var (top {len(top_fix_biz)}+{len(top_var_biz)})"
    )
    return top_fix, top_var, top_fix_biz, top_var_biz


def weighted_forward_avg(values, weights, fallback):
    if not values or not weights or len(values) != len(weights):
        return fallback
    w_sum = sum(weights)
    if w_sum <= 0:
        return fallback
    return sum(v * w for v, w in zip(values, weights)) / w_sum


def build_energia_chiara_offers(xml_bytes, commodity, vendors_map, indices, forwards, limit=50):
    """
    Genera la selezione Top `limit` per categoria (Fisso/Variabile x Domestico/Altri usi)
    nel formato nativo di Energia Chiara (`offertelucegas`), con calcolo allineato al
    Portale Offerte ARERA:
    - tutti i codici indice ARERA (Luce: 01..05,12,13; Gas: 06..08,14)
    - Forward 4 trimestri Acquirente Unico + perdite di rete (+10%) su Luce variabile
    - mappatura fasce corretta (01=Mono, 02=F1, 03=F2, 04=F3, 05/06/07=F23)
    - supporto completo UNITA_MISURA (01, 02, 05, 03/04), scaglioni e durate
    - flag `includeDisp` per evitare doppio conteggio del dispacciamento (TIPO_DISPACCIAMENTO=13)
    """
    import io
    import unicodedata

    today = datetime.date.today()
    is_gas = commodity == "gas"
    fwd_luce = weighted_forward_avg(forwards.get("luce"), forwards.get("luceWeights"), indices["punNetto"])
    fwd_gas = weighted_forward_avg(forwards.get("gas"), forwards.get("gasWeights"), indices["psvCmem"])
    fwd_base = fwd_gas if is_gas else fwd_luce

    buckets = {
        ("01", False): [],
        ("01", True): [],
        ("02", False): [],
        ("02", True): [],
    }

    context = ET.iterparse(io.BytesIO(xml_bytes), events=("end",))
    for _event, elem in context:
        if local_name(elem.tag) != "offerta":
            continue
        try:
            ident = next((c for c in elem if local_name(c.tag) == "IdentificativiOfferta"), None)
            det = next((c for c in elem if local_name(c.tag) == "DettaglioOfferta"), None)
            val = next((c for c in elem if local_name(c.tag) == "ValiditaOfferta"), None)
            if det is None:
                continue

            tipo_cliente = child_text(det, "TIPO_CLIENTE")
            if tipo_cliente not in ("01", "02"):
                continue
            is_biz = tipo_cliente == "02"

            if child_text(det, "OFFERTA_SINGOLA").upper() == "NO":
                continue

            att_codes = [c.text.strip() for c in det if local_name(c.tag) == "TIPOLOGIA_ATT_CONTR" and c.text]
            if att_codes and ("01" not in att_codes) and ("99" not in att_codes):
                continue

            tipo_offerta = child_text(det, "TIPO_OFFERTA")
            if tipo_offerta not in ("01", "02"):
                continue
            is_var = tipo_offerta == "02"

            d_start = parse_arera_date(child_text(val, "DATA_INIZIO")) if val is not None else None
            d_end = parse_arera_date(child_text(val, "DATA_FINE")) if val is not None else None
            if (d_start and today < d_start) or (d_end and today > d_end):
                continue

            zone_node = next((c for c in elem if local_name(c.tag) == "ZoneOfferta"), None)
            zones = {"region": [], "province": [], "municipality": []}
            if zone_node is not None:
                for z in zone_node:
                    zv = (z.text or "").strip()
                    if not zv:
                        continue
                    ln = local_name(z.tag)
                    if ln == "REGIONE":
                        zones["region"].append(zv.zfill(2))
                    elif ln == "PROVINCIA":
                        zones["province"].append(zv.zfill(3))
                    elif ln == "COMUNE":
                        zones["municipality"].append(zv.zfill(6))

            piva = child_text(ident, "PIVA_UTENTE") if ident is not None else ""
            cod_offerta = child_text(ident, "COD_OFFERTA") if ident is not None else ""
            nome_offerta = child_text(det, "NOME_OFFERTA") or "Offerta"
            descr_offerta = child_text(det, "DESCRIZIONE")
            desc_all = (nome_offerta + " " + descr_offerta).lower()

            if re.search(r"\b(convenzione\s+gdf|guardia\s+di\s+finanza|forze\s+armate|riservat[ao]\s+ai\s+dipendenti|collaboratori\d*|dipendenti\s+del\s+gruppo)\b", desc_all, re.I):
                continue

            fornitore = clean_vendor_name(vendors_map.get(piva, ""))
            if not fornitore or fornitore == "Fornitore":
                continue

            idx_nodes = find_descendants(elem, "IDX_PREZZO_ENERGIA")
            idx_code = (idx_nodes[0].text or "").strip() if (idx_nodes and idx_nodes[0].text) else ""
            if is_var and idx_code:
                allowed_luce_idx = {"01", "02", "03", "04", "05", "12", "13"}
                allowed_gas_idx = {"06", "07", "08", "14"}
                if (not is_gas and idx_code not in allowed_luce_idx) or (is_gas and idx_code not in allowed_gas_idx):
                    continue

            fixed_annual = 0.0
            energy_bands = {}
            energy_flat = []
            want_energy_um = "04" if is_gas else "03"
            ref_cons = (1500.0 if is_biz else 800.0) if is_gas else (5000.0 if is_biz else 2000.0)
            ref_kw = 6.0 if is_biz else 3.0

            for comp in find_descendants(elem, "ComponenteImpresa"):
                intervalli = find_descendants(comp, "IntervalloPrezzi")
                if not intervalli:
                    continue
                comp_bands = {}
                comp_flat = []
                comp_fixed = []
                for iv in intervalli:
                    p = parse_float(child_text(iv, "PREZZO"))
                    if p is None:
                        continue
                    c_da = parse_float(child_text(iv, "CONSUMO_DA"))
                    c_a = parse_float(child_text(iv, "CONSUMO_A"))
                    tier_weight = 1.0
                    if c_da is not None or c_a is not None:
                        lo = max(0.0, c_da or 0.0)
                        hi = c_a if (c_a is not None and c_a > lo) else ref_cons
                        if lo >= ref_cons:
                            continue
                        tier_weight = max(0.0, min(ref_cons, hi) - lo) / ref_cons
                        if tier_weight <= 0:
                            continue
                    pv_node = next((c for c in iv if local_name(c.tag) == "PeriodoValidita"), None)
                    dur_m = parse_float(child_text(pv_node, "DURATA")) if pv_node is not None else None
                    time_weight = (min(12.0, dur_m) / 12.0) if (dur_m and 0 < dur_m < 12) else 1.0

                    um = child_text(iv, "UNITA_MISURA")
                    if um == "01":
                        comp_fixed.append((p * time_weight, time_weight))
                    elif um == "05":
                        comp_fixed.append((p * 12.0 * time_weight, time_weight))
                    elif um == "02" and not is_gas:
                        comp_fixed.append((p * ref_kw * time_weight, time_weight))
                    elif um == want_energy_um:
                        fascia = child_text(iv, "FASCIA_COMPONENTE")
                        if fascia in ("06", "07"):
                            fascia = "05"
                        w_tot = tier_weight * time_weight
                        if fascia in ("02", "03", "04", "05"):
                            comp_bands.setdefault(fascia, []).append((p, w_tot))
                        else:
                            comp_flat.append((p, w_tot))

                if comp_fixed:
                    w_sum = sum(w for _, w in comp_fixed)
                    if len(comp_fixed) > 1 and w_sum <= 1.05:
                        fixed_annual += sum(val for val, _ in comp_fixed)
                    else:
                        fixed_annual += sum(val for val, _ in comp_fixed) / len(comp_fixed)
                if comp_bands:
                    for f_k, pairs in comp_bands.items():
                        w_s = sum(w for _, w in pairs)
                        val_f = (sum(p_v * w for p_v, w in pairs) / w_s) if w_s > 0 else (sum(p_v for p_v, _ in pairs) / len(pairs))
                        energy_bands.setdefault(f_k, []).append(val_f)
                elif comp_flat:
                    w_s = sum(w for _, w in comp_flat)
                    val_fl = (sum(p_v * w for p_v, w in comp_flat) / w_s) if w_s > 0 else (sum(p_v for p_v, _ in comp_flat) / len(comp_flat))
                    energy_flat.append(val_fl)

            flat_sum = sum(energy_flat)
            unit_sum = flat_sum
            price_bands_raw = {}
            if energy_bands:
                f1 = sum(energy_bands["02"]) if "02" in energy_bands else None
                f2 = sum(energy_bands["03"]) if "03" in energy_bands else None
                f3 = sum(energy_bands["04"]) if "04" in energy_bands else None
                f23 = sum(energy_bands["05"]) if "05" in energy_bands else None
                if f1 is not None and f2 is not None and f3 is not None:
                    unit_sum += 0.395 * f1 + 0.270 * f2 + 0.335 * f3
                    price_bands_raw = {"F1": flat_sum + f1, "F2": flat_sum + f2, "F3": flat_sum + f3}
                elif f1 is not None and f23 is not None:
                    unit_sum += 0.395 * f1 + 0.605 * f23
                    price_bands_raw = {"F1": flat_sum + f1, "F23": flat_sum + f23}
                else:
                    band_means = [sum(v) for v in energy_bands.values()]
                    unit_sum += sum(band_means) / len(band_means)

            include_disp = False
            extra_disp = 0.0
            if not is_gas:
                disp_nodes = find_descendants(elem, "Dispacciamento")
                disp_codes = {child_text(dn, "TIPO_DISPACCIAMENTO") for dn in disp_nodes if child_text(dn, "TIPO_DISPACCIAMENTO")}
                if disp_codes and disp_codes == {"13"}:
                    ed = sum(parse_float(child_text(dn, "VALORE_DISP")) or 0.0 for dn in disp_nodes)
                    if 0.0 <= ed <= 0.08:
                        extra_disp = ed
                        include_disp = True

            max_fix = 600 if is_biz else 360
            if fixed_annual < -100 or fixed_annual > max_fix:
                continue

            if is_var:
                spread = unit_sum
                if is_gas:
                    if spread < -0.05 or spread > 0.60:
                        continue
                    final_unit = round(fwd_base + spread, 6)
                else:
                    if spread < -0.02 or spread > 0.25:
                        continue
                    final_unit = round((fwd_base + spread) * 1.10 + extra_disp, 6)
                price_bands = {
                    k: round((fwd_base + v) * 1.10 + extra_disp, 6)
                    for k, v in price_bands_raw.items()
                } if (not is_gas and price_bands_raw) else {}
            else:
                spread = None
                if is_gas:
                    if unit_sum <= 0.25 or unit_sum > 2.50:
                        continue
                    final_unit = round(unit_sum, 6)
                else:
                    if unit_sum <= 0.06 or unit_sum > 0.80:
                        continue
                    final_unit = round(unit_sum + extra_disp, 6)
                price_bands = {
                    k: round(v + extra_disp, 6)
                    for k, v in price_bands_raw.items()
                } if (not is_gas and price_bands_raw) else {}

            # Sconti nel formato Energia Chiara
            discounts = []
            bonus_rank = 0.0
            for sc in find_descendants(elem, "Sconto"):
                ps = next((c for c in sc if local_name(c.tag) == "PrezziSconto"), None)
                if ps is None:
                    continue
                val_sc = parse_float(child_text(ps, "PREZZO"))
                if not val_sc or val_sc <= 0:
                    continue
                cond_node = next((c for c in sc if local_name(c.tag) == "Condizione"), None)
                pv_sc = next((c for c in sc if local_name(c.tag) == "PeriodoValidita"), None)
                cond_code = child_text(cond_node, "CONDIZIONE_APPLICAZIONE") if cond_node is not None else "99"
                dur_sc = parse_float(child_text(pv_sc, "DURATA")) if pv_sc is not None else 0
                um_sc = child_text(ps, "UNITA_MISURA")
                tip_sc = child_text(ps, "TIPOLOGIA")
                val_code = child_text(sc, "VALIDITA")
                discounts.append({
                    "name": child_text(sc, "NOME"),
                    "description": child_text(sc, "DESCRIZIONE"),
                    "validity": val_code,
                    "iva": child_text(sc, "IVA_SCONTO"),
                    "condition": cond_code or "99",
                    "conditionDescription": child_text(cond_node, "DESCRIZIONE_CONDIZIONE") if cond_node is not None else "",
                    "type": tip_sc,
                    "unit": um_sc,
                    "value": round(val_sc, 4),
                    "duration": dur_sc or 0,
                })
                if cond_code == "00" and val_code in ("01", "02") and tip_sc == "01" and um_sc in ("01", "05"):
                    first_yr = val_sc * (12.0 / dur_sc) if (um_sc == "01" and dur_sc and dur_sc > 12) else val_sc
                    bonus_rank += min(180.0, first_yr)

            contatti = next((c for c in det if local_name(c.tag) == "Contatti"), None)
            raw_url_off = child_text(contatti, "URL_OFFERTA") if contatti is not None else ""
            raw_url_site = child_text(contatti, "URL_SITO_VENDITORE") if contatti is not None else ""
            offer_url = raw_url_off or raw_url_site
            if offer_url and not re.match(r"^https?://", offer_url, re.I):
                offer_url = "https://" + offer_url.lstrip("/")

            renew_norm = unicodedata.normalize("NFD", f"{nome_offerta} {descr_offerta}").encode("ascii", "ignore").decode("ascii").lower()
            renewable = bool(re.search(r"100\s*%[^.!?]{0,100}(?:fonti\s+rinnov|rinnovabil|green)|fonti\s+rinnovabili|energia\s+verde|energia\s+green|garanzie?.{0,24}origine|energia\s+pulita", renew_norm))

            disp_rank = 0.0 if (is_gas or include_disp) else 0.016776
            rank_cost = ref_cons * (final_unit + disp_rank) + fixed_annual - bonus_rank

            price_mode = "fasce" if (not is_gas and price_bands) else "mono"
            if is_var:
                if is_gas:
                    note = f"Variabile (Forward 4T {fwd_base:.4f} + spread {spread:.4f} €/Smc) · Indice ARERA {idx_code or 'PSV'}"
                else:
                    note = f"Variabile ((Forward 4T {fwd_base:.4f} + spread {spread:.4f}) × 1,10 perdite) · Indice ARERA {idx_code or 'PUN'}"
            else:
                note = f"Prezzo fisso {final_unit:.4f} {'€/Smc' if is_gas else '€/kWh'}"
            if include_disp:
                note += " · Dispacciamento incluso"

            has_penalty, penalty_desc = extract_withdrawal_penalty(elem)

            rec = {
                "id": f"arera-{commodity}-{tipo_cliente}-{re.sub(r'[^A-Za-z0-9_-]', '_', cod_offerta or 'offerta')}",
                "source": "ARERA",
                "supplier": f"{fornitore} · P.IVA {piva}",
                "vat": piva,
                "offerName": nome_offerta,
                "commodity": commodity,
                "clientType": tipo_cliente,
                "priceMode": price_mode,
                "priceBands": price_bands,
                "renewable": renewable,
                "offerType": "Variabile" if is_var else "Fisso",
                "unitPrice": final_unit,
                "discountableUnitPrice": round(final_unit - extra_disp, 6),
                "fixedAnnual": round(fixed_annual, 2),
                "includeDisp": include_disp,
                "includePerdite": not is_gas,
                "spread": round(spread, 5) if spread is not None else None,
                "idxCode": idx_code if is_var else "",
                "discounts": discounts,
                "penaleRecesso": has_penalty,
                "penaleRecessoDesc": penalty_desc,
                "validUntil": d_end.isoformat() if d_end else "",
                "code": cod_offerta,
                "url": offer_url,
                "duration": parse_float(child_text(det, "DURATA")) or "",
                "description": descr_offerta[:400],
                "note": note,
                "zones": zones,
                "hasZoneDeclaration": zone_node is not None,
                "_rank": round(rank_cost, 2),
            }
            buckets[(tipo_cliente, is_var)].append(rec)
        finally:
            elem.clear()

    def top_bucket(lst):
        lst.sort(key=lambda x: x["_rank"])
        seen = set()
        uniq = []
        for it in lst:
            k = (it["vat"], it["unitPrice"], it["fixedAnnual"], it["priceMode"], it["offerType"])
            if k in seen:
                continue
            seen.add(k)
            uniq.append(it)
        selected = list(uniq[: max(1, limit - 8)])
        sel_ids = {x["code"] for x in selected}
        by_fix = sorted(uniq, key=lambda x: (x["fixedAnnual"], x["_rank"]))
        by_unit = sorted(uniq, key=lambda x: (x["unitPrice"], x["_rank"]))
        for pool in (by_fix[:4], by_unit[:4], uniq):
            for c in pool:
                if len(selected) >= limit:
                    break
                if c["code"] not in sel_ids:
                    selected.append(c)
                    sel_ids.add(c["code"])
        selected.sort(key=lambda x: x["_rank"])
        return [{kk: vv for kk, vv in x.items() if kk != "_rank"} for x in selected[:limit]]

    out = []
    for key in (("01", False), ("01", True), ("02", False), ("02", True)):
        out.extend(top_bucket(buckets[key]))
    print(f"[EC-{commodity.upper()}] Selezionate {len(out)} offerte Top {limit}/cat per Energia Chiara.")
    return out


def main():
    vendors_map = {}
    if VENDORS_PATH.exists():
        vendors_map = json.loads(VENDORS_PATH.read_text(encoding="utf-8"))
        print(f"[OK] Caricati {len(vendors_map)} fornitori da vendors.json")

    indices, indices_history = fetch_latest_indices()
    forwards = fetch_latest_forwards()
    print(f"[INFO] Indici attivi ({indices['meseRif']}): PUN={indices['punNetto']} €/kWh, PSV/CMEM={indices['psvCmem']} €/Smc")

    e_bytes, e_date, e_file = download_arera_xml("E")
    g_bytes, g_date, g_file = download_arera_xml("G")

    luce_fix, luce_var, luce_fix_biz, luce_var_biz = parse_xml_offers(e_bytes, "luce", vendors_map, indices)
    gas_fix, gas_var, gas_fix_biz, gas_var_biz = parse_xml_offers(g_bytes, "gas", vendors_map, indices)

    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    payload = {
        "schemaVersion": 5,
        "updatedAt": now_utc,
        "sourceDate": max(e_date, g_date),
        "sources": {
            "luceXml": e_file,
            "gasXml": g_file,
            "portalUrl": "https://www.ilportaleofferte.it",
        },
        "indices": indices,
        "forwards": forwards,
        "luceFix": luce_fix,
        "luceVar": luce_var,
        "gasFix": gas_fix,
        "gasVar": gas_var,
        "luceFixBiz": luce_fix_biz,
        "luceVarBiz": luce_var_biz,
        "gasFixBiz": gas_fix_biz,
        "gasVarBiz": gas_var_biz,
    }

    # Evita modifiche fittizie solo per updatedAt se il contenuto reale (offerte + sourceDate + indici + forward) è identico
    if OUT_JSON.exists():
        try:
            prev = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            prev_cmp = {k: v for k, v in prev.items() if k != "updatedAt"}
            curr_cmp = {k: v for k, v in payload.items() if k != "updatedAt"}
            if prev_cmp == curr_cmp and prev.get("updatedAt"):
                payload["updatedAt"] = prev["updatedAt"]
        except Exception:
            pass

    json_str = json.dumps(payload, ensure_ascii=False, indent=2)
    OUT_JSON.write_text(json_str, encoding="utf-8")
    OUT_JS.write_text("window.ARERA_OPEN_DATA = " + json_str + ";\n", encoding="utf-8")
    print(f"[DONE] Salvati {OUT_JSON.name} ({len(json_str):,} byte) e {OUT_JS.name}")

    # Genera anche il dataset Top 50 per Energia Chiara (offertelucegas) dagli stessi XML già scaricati
    ec_luce = build_energia_chiara_offers(e_bytes, "luce", vendors_map, indices, forwards, limit=50)
    ec_gas = build_energia_chiara_offers(g_bytes, "gas", vendors_map, indices, forwards, limit=50)
    ec_payload = {
        "schemaVersion": 1,
        "updatedAt": now_utc,
        "sourceDate": max(e_date, g_date),
        "sources": {
            "luceXml": e_file,
            "gasXml": g_file,
            "portalUrl": "https://www.ilportaleofferte.it",
        },
        "indices": indices,
        "indicesHistory": indices_history,
        "forwards": forwards,
        "luce": ec_luce,
        "gas": ec_gas,
    }
    if EC_OUT_JSON.exists():
        try:
            prev_ec = json.loads(EC_OUT_JSON.read_text(encoding="utf-8"))
            if {k: v for k, v in prev_ec.items() if k != "updatedAt"} == {k: v for k, v in ec_payload.items() if k != "updatedAt"} and prev_ec.get("updatedAt"):
                ec_payload["updatedAt"] = prev_ec["updatedAt"]
        except Exception:
            pass

    ec_json_str = json.dumps(ec_payload, ensure_ascii=False, separators=(",", ":"))
    EC_OUT_JSON.write_text(ec_json_str, encoding="utf-8")
    EC_OUT_JS.write_text("window.EC_ARERA_DATA = " + ec_json_str + ";\n", encoding="utf-8")
    print(f"[DONE] Salvati {EC_OUT_JSON.name} ({len(ec_json_str):,} byte) e {EC_OUT_JS.name}")

    if EC_LOCAL_DIR.exists():
        (EC_LOCAL_DIR / "arera_data.json").write_text(ec_json_str, encoding="utf-8")
        (EC_LOCAL_DIR / "arera_data.js").write_text("window.EC_ARERA_DATA = " + ec_json_str + ";\n", encoding="utf-8")
        print(f"[DONE] Copiati arera_data.json e arera_data.js in {EC_LOCAL_DIR}")


if __name__ == "__main__":
    main()
