
@echo off
cd /d "%~dp0"
set PY=python
where python >nul 2>nul || set PY=py

echo === 1. Creating virtual environment venv ===
%PY% -m venv venv
if errorlevel 1 (
  echo Python not found. Install Python 3.12 and tick "Add python.exe to PATH".
  pause
  exit /b 1
)
call venv\Scripts\activate.bat

echo === 2. Installing libraries ===
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
  echo Library install failed. Check internet connection and run setup.bat again.
  pause
  exit /b 1
)

if not exist .env copy .env.example .env >nul
echo.
echo === 3. Open file .env in Notepad and write your PostgreSQL password in DB_PASSWORD ===
start notepad .env
echo Save .env, close Notepad and press any key...
pause >nul

echo === 4. Creating tables, roles, demo users, training model ===
python manage.py migrate
if errorlevel 1 (
  echo Database connection failed. Check password in .env and that bank_ais exists.
  pause
  exit /b 1
)
python manage.py init_roles
python manage.py train_churn_model
python manage.py train_credit_model
python fin_forecast.py all

echo.
echo === Done. Start the site with run_server.bat, address http://127.0.0.1:8000 ===
echo Logins: director / risk / manager / analyst, password Bank2026!
pause
