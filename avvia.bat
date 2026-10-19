@echo off
rem Avvia CodeMap. La prima volta crea l'ambiente virtuale; quando requirements.txt
rem cambia (nuova milestone) installa le dipendenze nuove.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Prima installazione: creo l'ambiente .venv ...
    py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv || python -m venv .venv
    if errorlevel 1 (
        echo Python non trovato. Installa Python 3.12 da python.org e riprova.
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
)

fc /b requirements.txt ".venv\requirements.installed" >nul 2>&1
if errorlevel 1 (
    echo Installo o aggiorno le dipendenze ...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Installazione delle dipendenze non riuscita. Serve internet solo per questo passaggio.
        pause
        exit /b 1
    )
    copy /y requirements.txt ".venv\requirements.installed" >nul
)

start "" ".venv\Scripts\pythonw.exe" -m codemap %*
