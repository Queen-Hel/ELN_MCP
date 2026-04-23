#!/bin/bash
# ELN MCP Server - Quick Setup Script for Linux/WSL2

set -e

echo "===================================================================="
echo "ELN MCP Server - Setup Assistant (Linux/WSL2)"
echo "===================================================================="
echo

# Check if Python is installed
if ! command -v python3 &> /dev/null; then
    echo "ERROR: Python 3 is not installed"
    echo "Please install Python 3.9+ using:"
    echo "  Ubuntu/Debian: sudo apt-get install python3 python3-pip python3-venv"
    echo "  Fedora/RHEL:   sudo dnf install python3 python3-pip"
    echo "  macOS:         brew install python3"
    exit 1
fi

echo "[OK] Python is installed"
python3 --version
echo

# Check if venv exists
if [ -d "venv" ]; then
    echo "[OK] Virtual environment already exists"
else
    echo "[*] Creating virtual environment..."
    python3 -m venv venv
    echo "[OK] Virtual environment created"
fi

# Activate venv
echo "[*] Activating virtual environment..."
source venv/bin/activate
echo "[OK] Virtual environment activated"
echo

# Install dependencies
if [ -f "setup/requirements.txt" ]; then
    echo "[*] Installing dependencies..."
    pip install --quiet -r setup/requirements.txt
    echo "[OK] Dependencies installed"
else
    echo "ERROR: requirements.txt not found"
    exit 1
fi
echo

# Check if .env exists
if [ -f "setup/.env" ]; then
    echo "[OK] .env file exists"
    echo
    echo "CONFIGURATION REQUIRED:"
    echo "Please edit setup/.env for your deployment:"
    echo
    echo "  1. Open: setup/.env"
    echo "  2. Set: ELN_BASE_URL (your ELN API URL)"
    echo "  3. Set: MCP_AUTH_MODE=user_token_passthrough for hosted multi-user use"
    echo "  4. Optionally set: MCP_PUBLIC_BASE_URL (future hosted URL)"
    echo "  5. Leave ELN_API_TOKEN unset in multi-user mode"
    echo
else
    echo "[*] Creating .env file from template..."
    if [ -f "setup/.env.example" ]; then
        cp setup/.env.example setup/.env
        echo "[OK] .env file created"
        echo
        echo "CONFIGURATION REQUIRED:"
        echo "Please edit setup/.env for your deployment:"
        echo
        echo "  1. Open: setup/.env"
        echo "  2. Set: ELN_BASE_URL (your ELN API URL)"
        echo "  3. Set: MCP_AUTH_MODE=user_token_passthrough for hosted multi-user use"
        echo "  4. Optionally set: MCP_PUBLIC_BASE_URL (future hosted URL)"
        echo "  5. Leave ELN_API_TOKEN unset in multi-user mode"
        echo
    else
        echo "ERROR: .env.example not found"
        exit 1
    fi
fi

# Ask to open .env
read -p "Do you want to edit .env now? (y/n): " -n 1 -r
echo
if [[ $REPLY =~ ^[Yy]$ ]]; then
    ${EDITOR:-nano} setup/.env
    echo "[*] Edit complete"
else
    echo "[OK] Skipping .env editing"
fi

echo
echo "===================================================================="
echo "Setup Complete!"
echo "===================================================================="
echo
echo "Next steps:"
echo
echo "1. Make sure you edited setup/.env with your deployment settings"
echo "2. Run the server with:"
echo
echo "    python -m server.main"
echo
echo "3. In a new terminal, test the server:"
echo
echo "    python tests/test_client.py"
echo
echo "4. On each Codex user's machine, set:"
echo
echo "    ELN_MCP_SERVER_URL   = your hosted MCP URL"
echo "    ELN_MCP_BEARER_TOKEN = that user's ELN API token"
echo
echo "5. Configure Codex in VS Code with config/config.toml"
echo
echo "For more information, see:"
echo "  - README.md"
echo "  - USER_GUIDE.md"
echo
