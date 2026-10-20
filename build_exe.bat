@echo off
rem Crea StudyCode.exe (cartella dist\StudyCode), lo zip portabile e, se Inno Setup
rem e' installato, l'installer per l'utente corrente. Non servono diritti di amministratore.
rem Internet serve solo la prima volta, per scaricare PyInstaller.
setlocal
cd /d "%~dp0"

if not exist ".venv-build\Scripts\python.exe" (
    echo Creo l'ambiente di build .venv-build ...
    py -3.12 -m venv .venv-build 2>nul || py -3 -m venv .venv-build || python -m venv .venv-build
    if errorlevel 1 ( echo Python non trovato. & pause & exit /b 1 )
)
set "PY=.venv-build\Scripts\python.exe"
"%PY%" -m pip install --upgrade pip >nul
"%PY%" -m pip install -r requirements.txt -r packaging\requirements-build.txt
if errorlevel 1 ( echo Installazione degli strumenti non riuscita. & pause & exit /b 1 )

for /f "delims=" %%v in ('call "%PY%" -c "import studycode; print(studycode.__version__)"') do set "VER=%%v"
echo.
echo === StudyCode %VER% ===

echo Controllo i test ...
"%PY%" -m pip install pytest >nul
"%PY%" -m pytest -q
if errorlevel 1 ( echo I test non passano: build interrotto. & pause & exit /b 1 )

echo Creo l'eseguibile ...
"%PY%" -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\studycode.spec
if errorlevel 1 ( echo PyInstaller non riuscito. & pause & exit /b 1 )

echo Verifico l'eseguibile ...
if exist dist\check.txt del dist\check.txt
start "" /wait dist\StudyCode\StudyCode.exe --check dist\check.txt
set "RC=%errorlevel%"
type dist\check.txt
if not "%RC%"=="0" ( echo L'eseguibile non supera il controllo. & pause & exit /b 1 )

echo Creo lo zip portabile ...
if exist "dist\StudyCode-%VER%-portable.zip" del "dist\StudyCode-%VER%-portable.zip"
powershell -NoProfile -Command "Compress-Archive -Path 'dist\StudyCode' -DestinationPath 'dist\StudyCode-%VER%-portable.zip'"

set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if defined ISCC (
    echo Creo l'installer ...
    "%ISCC%" /Q /DAppVersion=%VER% packaging\installer.iss
    if errorlevel 1 ( echo Inno Setup non riuscito. & pause & exit /b 1 )
) else (
    echo.
    echo Inno Setup non trovato: niente installer, ma l'eseguibile e lo zip sono pronti.
    echo Per l'installer: scarica Inno Setup 6 da https://jrsoftware.org/isdl.php,
    echo scegli "Install for me only" ^(niente amministratore^) e rilancia questo file.
)

echo.
echo Fatto. In dist\ trovi:
echo   StudyCode\StudyCode.exe            programma pronto ^(cartella da tenere intera^)
echo   StudyCode-%VER%-portable.zip       da estrarre dove vuoi, senza installazione
if defined ISCC echo   StudyCode-%VER%-setup.exe          installer per l'utente corrente
pause
