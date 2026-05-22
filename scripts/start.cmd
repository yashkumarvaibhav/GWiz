@echo off
setlocal enabledelayedexpansion

set ROOT_DIR=%~dp0..
set BACKEND_HOST=%BACKEND_HOST%
if "%BACKEND_HOST%"=="" set BACKEND_HOST=0.0.0.0
set BACKEND_PORT=%BACKEND_PORT%
if "%BACKEND_PORT%"=="" set BACKEND_PORT=8000
set FRONTEND_HOST=%FRONTEND_HOST%
if "%FRONTEND_HOST%"=="" set FRONTEND_HOST=0.0.0.0
set FRONTEND_PORT=%FRONTEND_PORT%
if "%FRONTEND_PORT%"=="" set FRONTEND_PORT=5173

set BACKEND_ORIGIN=http://localhost:%BACKEND_PORT%
set FRONTEND_ORIGIN=http://localhost:%FRONTEND_PORT%

if not exist "%ROOT_DIR%\.venv311\Scripts\python.exe" (
  echo Backend virtual environment missing at %ROOT_DIR%\.venv311. Create it with Python 3.11 first.
  exit /b 1
)

where node >nul 2>nul
if errorlevel 1 (
  echo node/npm not found. Install Node.js or add it to PATH first.
  exit /b 1
)

rem Ensure logs directory exists
if not exist "%ROOT_DIR%\logs" mkdir "%ROOT_DIR%\logs"
rem Launch backend and frontend in the same console (background) and redirect output to logs
start "" /b cmd /c "cd /d "%ROOT_DIR%" && "%ROOT_DIR%\.venv311\Scripts\python.exe" -m uvicorn backend.main:app --reload --host %BACKEND_HOST% --port %BACKEND_PORT% > "%ROOT_DIR%\logs\backend.log" 2>&1"
start "" /b cmd /c "cd /d "%ROOT_DIR%\frontend" && npm run dev -- --host %FRONTEND_HOST% --port %FRONTEND_PORT% > "%ROOT_DIR%\logs\frontend.log" 2>&1"
rem Determine a display host for URLs (use localhost when bound to 0.0.0.0)
set DISPLAY_BACKEND_HOST=%BACKEND_HOST%
if "%DISPLAY_BACKEND_HOST%"=="0.0.0.0" set DISPLAY_BACKEND_HOST=127.0.0.1
set DISPLAY_FRONTEND_HOST=%FRONTEND_HOST%
if "%DISPLAY_FRONTEND_HOST%"=="0.0.0.0" set DISPLAY_FRONTEND_HOST=localhost

echo Backend and frontend started (logs: %ROOT_DIR%\logs)
echo.
echo Backend URL: http://%DISPLAY_BACKEND_HOST%:%BACKEND_PORT%  (API origin: %BACKEND_ORIGIN%)
echo Frontend URL: http://%DISPLAY_FRONTEND_HOST%:%FRONTEND_PORT%  (Dev server)
echo.
exit /b 0
