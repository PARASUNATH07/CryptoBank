@echo off
setlocal
cd /d "%~dp0"

python -c "import flask, dotenv, pyotp, cryptography" >nul 2>&1
if errorlevel 1 (
    echo Installing required packages...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo Installation failed. Ensure Python 3.11+ is installed and available on PATH.
        pause
        exit /b 1
    )
)

start "CryptoBank" http://127.0.0.1:5000/
python run.py
pause
