@echo off
title Job Agent Launcher

echo ============================================
echo   Starting Job Application Agent
echo ============================================
echo.

echo [1/2] Starting FastAPI server...
start "FastAPI - Job Agent" cmd /k "cd /d C:\dev\job-agent && venv\Scripts\activate && uvicorn extract:app --reload"

timeout /t 4 /nobreak >nul

echo [2/2] Starting n8n...
start "n8n" cmd /k "n8n start"

echo.
echo Waiting for services to come up...
timeout /t 12 /nobreak >nul

echo.
echo Opening review page and n8n editor...
start http://127.0.0.1:8000
start http://localhost:5678

echo.
echo ============================================
echo   Running.
echo.
echo   Review page : http://127.0.0.1:8000
echo   n8n editor  : http://localhost:5678
echo.
echo   Check the workflow's Active toggle is ON.
echo   Closing the two service windows stops it.
echo ============================================
echo.
pause
