@echo off
setlocal

rem Try to close windows by window title (used by run.cmd/run_detached.cmd)
taskkill /F /FI "WINDOWTITLE eq workspace-backend" /T >nul 2>&1
taskkill /F /FI "WINDOWTITLE eq workspace-frontend" /T >nul 2>&1

rem Kill by known ports if still running (backend:8000, frontend:5173)
for /F "tokens=5" %%a in ('netstat -ano ^| find ":8000"') do taskkill /PID %%a /F >nul 2>&1
for /F "tokens=5" %%a in ('netstat -ano ^| find ":5173"') do taskkill /PID %%a /F >nul 2>&1

echo Stopped workspace backend and frontend (if they were running).
exit /b 0
