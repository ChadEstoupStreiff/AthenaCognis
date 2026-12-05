@echo off
setlocal
:: Password recovery for AthenaCognis (Windows).
:: Replaces the app password with a random one and prints it. The app must be running.

echo === AthenaCognis password recovery ===
echo.

docker info >nul 2>nul
if errorlevel 1 (
  echo Docker is not installed or not running. Start AthenaCognis first.
  pause
  exit /b 1
)

docker exec -it back python /app/reset_password.py
if errorlevel 1 (
  echo.
  echo Password not reset. Is AthenaCognis running ^(start.bat^)?
  pause
  exit /b 1
)
echo.
pause
