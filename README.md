# ⚡ Bollette Pro — Analisi Bollette Luce & Gas + Open Data ARERA

Web app gratuita per analizzare le bollette di **Energia Elettrica** e **Gas Naturale**, verificare la congruità dei prezzi e confrontare la spesa annua reale con **solo le offerte realmente attive oggi sul Portale Offerte ARERA** (aggiornate automaticamente ogni mattina via GitHub Actions).

---

## 🚀 Come pubblicarla su GitHub Pages (gratis, 5 minuti)

1. **Crea un nuovo repository su GitHub** (es. `bollette-pro`, pubblico) e carica tutti i file di questa cartella:
   - `index.html`
   - `arera_offers.json` e `arera_offers.js`
   - `scripts/fetch_arera_opendata.py` e `scripts/vendors.json`
   - `.github/workflows/update-arera.yml`
2. **Attiva GitHub Pages:**
   - Vai in **Settings → Pages**
   - In *Build and deployment → Source* scegli **Deploy from a branch**
   - Seleziona il branch **`main`** e la cartella **`/ (root)`**, poi clicca **Save**.
   - Dopo ~1 minuto il tuo sito sarà attivo su `https://<tuo-username>.github.io/bollette-pro/`.
3. **Verifica i permessi di aggiornamento automatico:**
   - Vai in **Settings → Actions → General → Workflow permissions**
   - Seleziona **Read and write permissions** e clicca **Save**.
   - Da quel momento, ogni mattina alle **07:30**, GitHub scaricherà in automatico gli Open Data XML ufficiali di ARERA (`PO_Offerte_E_MLIBERO` e `PO_Offerte_G_MLIBERO`) aggiornando `arera_offers.json` e `arera_offers.js`. Puoi anche avviarlo manualmente dalla scheda **Actions → Aggiorna Offerte ARERA → Run workflow**.

---

## 👥 Cosa devono fare i tuoi amici per usarla

1. **Aprire il link** (`https://<tuo-username>.github.io/bollette-pro/`) da PC, Mac, Android o iPhone — **zero installazioni, zero file `.bat`**.
2. Cliccare su **⚙️ Impostazioni** e inserire la propria **API Key gratuita di Google Gemini** (ottenibile in 1 minuto su [Google AI Studio](https://aistudio.google.com/apikey)) — resta salvata solo nel browser dell'utente.
3. Caricare il PDF o la foto della propria bolletta Luce o Gas: i dati sensibili vengono oscurati in locale prima dell'invio e le offerte proposte sono **esclusivamente quelle reali di ARERA** con **codice offerta ufficiale** e **data di scadenza**.
