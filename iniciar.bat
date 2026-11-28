@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>nul
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3.12 -m venv .venv
    )
    if errorlevel 1 goto error
)
if not exist ".venv\.kaauto-installed" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto error
    type nul > ".venv\.kaauto-installed"
)
".venv\Scripts\python.exe" -m kaauto
if errorlevel 1 goto error
exit /b 0
:error
echo Falha ao iniciar KaAuto. Confira a mensagem acima.
pause
exit /b 1
