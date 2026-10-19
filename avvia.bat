@echo off
rem Avvia StudyCode. La prima volta crea l'ambiente virtuale; quando requirements.txt
rem cambia (nuova milestone) installa le dipendenze nuove.
setlocal
cd /d "%~dp0"

if not exist "studycode\__main__.py" (
    echo Struttura non valida: manca la cartella "studycode" accanto a questo file.
    echo Estrai lo zip mantenendo le cartelle: qui devono esserci avvia.bat,
    echo requirements.txt, tests\ e la cartella studycode\ con dentro app.py e ui\.
    pause
    exit /b 1
)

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

rem Controllo rapido: se il programma non si importa, mostra l'errore invece di chiudersi in silenzio.
".venv\Scripts\python.exe" -c "import studycode.app, webview"
if errorlevel 1 (
    echo.
    echo StudyCode non riesce ad avviarsi: l'errore e' qui sopra.
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" -m studycode %*
