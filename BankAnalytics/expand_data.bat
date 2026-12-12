@echo off
rem Expands test data to ~1300 clients (sql\06_expand_data.sql) and retrains the models.
rem Needs the password of the PostgreSQL superuser "postgres" (asked twice: backup and script).
cd /d "%~dp0"
chcp 65001 >nul
set PGCLIENTENCODING=UTF8
set PGBIN=C:\Program Files\PostgreSQL\17\bin
if not exist "%PGBIN%\psql.exe" (
  for /d %%D in ("C:\Program Files\PostgreSQL\*") do if exist "%%D\bin\psql.exe" set PGBIN=%%D\bin
)
if not exist backup mkdir backup

echo === 1. Backup of bank_ais to backup\bank_ais_before_expand.dump (enter postgres password) ===
"%PGBIN%\pg_dump.exe" -h localhost -U postgres -Fc -f backup\bank_ais_before_expand.dump bank_ais
if errorlevel 1 (
  echo Backup failed, nothing was changed.
  pause
  exit /b 1
)

echo === 2. Adding clients, accounts, operations and loans (enter postgres password again) ===
"%PGBIN%\psql.exe" -h localhost -U postgres -d bank_ais -v ON_ERROR_STOP=1 -f sql\06_expand_data.sql
if errorlevel 1 (
  echo Script failed and was rolled back, the database is unchanged.
  pause
  exit /b 1
)

echo === 3. Retraining the churn and credit risk models ===
call venv\Scripts\activate.bat
python manage.py train_churn_model
python manage.py train_credit_model

echo.
echo === Done. To roll back: ===
echo "%PGBIN%\pg_restore.exe" -h localhost -U postgres -d bank_ais --clean --if-exists backup\bank_ais_before_expand.dump
pause
