@echo off
setlocal
cd /d %~dp0

if exist "%~dp0.env" (
    for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%~dp0.env") do (
        if not "%%A"=="" set "%%A=%%B"
    )
) else (
    echo Missing .env file. Copy .env.example to .env and fill in your values.
    pause
    exit /b 1
)

if "%OPENAI_API_KEY%"=="" (
    echo Missing OPENAI_API_KEY in .env.
    pause
    exit /b 1
)

echo Starting Safety Agent...
start "Safety Agent" cmd /k "cd /d %~dp0 && set PYTHONPATH=. && python safety-agent\agent.py"

echo Starting Translator Agent...
start "Translator Agent" cmd /k "cd /d %~dp0 && set PYTHONPATH=. && python translator-agent\agent.py"

timeout /t 2 > nul

echo Starting Orchestrator...
start "Orchestrator" cmd /k "cd /d %~dp0 && set PYTHONPATH=. && python orchestrator\agent.py"

echo All agents started.
