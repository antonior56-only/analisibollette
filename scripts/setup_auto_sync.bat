@echo off
setlocal EnableDelayedExpansion
title Bollette Pro - Configurazione Aggiornamento Automatico ARERA

set "SCRIPT_DIR=%~dp0"
set "TOKEN_FILE=%SCRIPT_DIR%.github_token"
set "SYNC_PY=%SCRIPT_DIR%sync_arera_to_github.py"

echo ============================================================
echo   BOLLETTE PRO - Sincronizzazione Automatica ARERA -^> GitHub
echo ============================================================
echo.
echo Incolla il tuo GitHub Personal Access Token e premi INVIO:
echo.
set "GH_TOKEN="
set /p "GH_TOKEN=Token GitHub: "

if "!GH_TOKEN!"=="" (
  echo.
  echo [ERRORE] Nessun token inserito. Operazione annullata.
  pause
  exit /b 1
)

(echo(!GH_TOKEN!)>"%TOKEN_FILE%"
echo.
echo [OK] Token salvato in locale (solo sul tuo PC).
echo.
echo Eseguo subito un test di sincronizzazione verso GitHub...
echo.
py "%SYNC_PY%" --force
if errorlevel 1 (
  echo.
  echo [ERRORE] Il test non e' riuscito. Controlla il token e riprova.
  pause
  exit /b 1
)

echo.
echo Configuro l'avvio automatico silenzioso su Windows...
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "VBS_FILE=%STARTUP_DIR%\BollettePro_SyncArera.vbs"
(
  echo WScript.Sleep 60000
  echo CreateObject^("WScript.Shell"^).Run "pyw """"%SYNC_PY%""""", 0, False
)>"%VBS_FILE%"

if exist "%VBS_FILE%" (
  echo [OK] Avvio automatico silenzioso attivo in Esecuzione automatica!
  echo      Ogni giorno, 1 minuto dopo l'accesso a Windows, aggiornera' in silenzio
  echo      arera_offers.json e arera_offers.js su GitHub ^(massimo 1 volta al giorno^).
) else (
  echo [AVVISO] Impossibile scrivere il launcher in Esecuzione automatica.
)

echo.
echo ============================================================
echo   TUTTO PRONTO! Puoi chiudere questa finestra.
echo ============================================================
pause
