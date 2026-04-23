@echo off
REM ELN MCP Server - Quick Setup Script for Windows
REM This script automates the initial setup process

setlocal enabledelayedexpansion

echo.
echo ====================================================================
echo ELN MCP Server - Setup Assistant
echo ====================================================================
echo.

REM Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo Please install Python 3.9+ from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation
    pause
    exit /b 1
)

echo [OK] Python is installed
python --version
echo.

REM Check if venv exists
if exist "venv\" (
    echo [OK] Virtual environment already exists
) else (
    echo [*] Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo ERROR: Failed to create virtual environment
        pause
        exit /b 1
    )
    echo [OK] Virtual environment created
)

REM Activate venv
echo [*] Activating virtual environment...
call venv\Scripts\activate.bat
if errorlevel 1 (
    echo ERROR: Failed to activate virtual environment
    pause
    exit /b 1
)
echo [OK] Virtual environment activated
echo.

REM Install dependencies
if exist "setup\requirements.txt" (
    echo [*] Installing dependencies...
    pip install --quiet -r setup\requirements.txt
    if errorlevel 1 (
        echo ERROR: Failed to install dependencies
        pause
        exit /b 1
    )
    echo [OK] Dependencies installed
) else (
    echo ERROR: requirements.txt not found
    pause
    exit /b 1
)
echo.

REM Check if .env exists
if exist "setup\.env" (
    echo [OK] .env file exists
    echo.
    echo CONFIGURATION REQUIRED:
    echo Please edit setup\.env for your deployment:
    echo.
    echo   1. Open: setup\.env
    echo   2. Set: ELN_BASE_URL (your ELN API URL)
    echo   3. Set: MCP_AUTH_MODE=user_token_passthrough for hosted multi-user use
    echo   4. Optionally set: MCP_PUBLIC_BASE_URL (future hosted URL)
    echo   5. Leave ELN_API_TOKEN unset in multi-user mode
    echo.
) else (
    echo [*] Creating .env file from template...
    if exist "setup\.env.example" (
        copy setup\.env.example setup\.env >nul
        echo [OK] .env file created
        echo.
        echo CONFIGURATION REQUIRED:
        echo Please edit setup\.env for your deployment:
        echo.
        echo   1. Open: setup\.env
        echo   2. Set: ELN_BASE_URL (your ELN API URL)
        echo   3. Set: MCP_AUTH_MODE=user_token_passthrough for hosted multi-user use
        echo   4. Optionally set: MCP_PUBLIC_BASE_URL (future hosted URL)
        echo   5. Leave ELN_API_TOKEN unset in multi-user mode
        echo.
    ) else (
        echo ERROR: .env.example not found
        pause
        exit /b 1
    )
)

REM Ask to open .env
setlocal
:env_prompt
set /p "edit_env=Do you want to edit .env now? (y/n): "
if /i "!edit_env!"=="y" (
    start notepad setup\.env
    echo [*] Edit the file and then run the server...
    pause
) else if /i "!edit_env!"=="n" (
    echo [OK] Skipping .env editing
) else (
    echo Invalid input. Please enter 'y' or 'n'
    goto env_prompt
)
endlocal

echo.
echo ====================================================================
echo Setup Complete!
echo ====================================================================
echo.
echo Next steps:
echo.
echo 1. Make sure you edited setup\.env with your deployment settings
echo 2. Run the server with:
echo.
echo    python -m server.main
echo.
echo 3. In a new terminal, test the server:
echo.
echo    python tests\test_client.py
echo.
echo 4. On each Codex user's machine, set:
echo.
echo    ELN_MCP_SERVER_URL   = your hosted MCP URL
echo    ELN_MCP_BEARER_TOKEN = that user's ELN API token
echo.
echo 5. Configure Codex in VS Code with config\config.toml
echo.
echo For more information, see:
echo   - README.md
echo   - USER_GUIDE.md
echo.
pause
