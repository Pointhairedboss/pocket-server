#!/data/data/com.termux/files/usr/bin/bash
#
# Pocket Server — Full Setup Script for Pixel 9 Pro
# ===================================================
#
# Run this in Termux (NOT proot) after a fresh install.
# It will set up everything: proot-distro, Ubuntu, the code tunnel,
# all packages, and the Pocket Server project.
#
# PREREQUISITES:
#   1. Install Termux from F-Droid (NOT Play Store)
#   2. Install Termux:API from F-Droid (same source!)
#   3. Run this script: bash ~/setup-pocket-server.sh
#
# Author: Built during a VS Code tunnel session, Feb 2026
# ===================================================

set -e

echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║      📱 Pocket Server — Pixel 9 Pro Setup Script       ║"
echo "║                                                        ║"
echo "║  This will install everything needed to run the         ║"
echo "║  Pocket Server from your phone.                        ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""

# -----------------------------------------
# Step 1: Update Termux and install basics
# -----------------------------------------
echo "🔧 [1/6] Updating Termux packages..."
pkg update -y
pkg upgrade -y

echo "🔧 [1/6] Installing Termux packages..."
pkg install -y \
    proot-distro \
    termux-api \
    openssh \
    curl \
    git \
    net-tools

# -----------------------------------------
# Step 2: Install Ubuntu in proot-distro
# -----------------------------------------
echo ""
echo "🐧 [2/6] Installing Ubuntu in proot-distro..."
if proot-distro list | grep -q "ubuntu.*installed"; then
    echo "   Ubuntu already installed, skipping."
else
    proot-distro install ubuntu
fi

# -----------------------------------------
# Step 3: Set up Ubuntu environment
# -----------------------------------------
echo ""
echo "📦 [3/6] Setting up Ubuntu environment..."
proot-distro login ubuntu -- bash -c '
set -e
echo "   Updating apt..."
apt update -qq
apt install -y -qq \
    build-essential \
    git \
    curl \
    ca-certificates \
    unzip \
    pkg-config \
    python3 \
    python3-venv \
    python3-pip

echo "   Installing Python packages..."
pip3 install --break-system-packages \
    flask \
    psutil \
    qrcode \
    pillow

echo "   Creating project directory..."
mkdir -p ~/projects/pocket-server/templates
mkdir -p ~/projects/pocket-server/static
mkdir -p ~/projects/pocket-server/demos
'

# -----------------------------------------
# Step 4: Download VS Code CLI for tunnel
# -----------------------------------------
echo ""
echo "🚇 [4/6] Setting up VS Code tunnel..."
if [ ! -f "$HOME/.vscode-server/bin/code" ] && [ ! -f "$HOME/code" ]; then
    echo "   Downloading VS Code CLI..."
    curl -Lk 'https://code.visualstudio.com/sha/download?build=stable&os=cli-alpine-arm64' -o /tmp/vscode_cli.tar.gz
    mkdir -p "$HOME/.local/bin"
    tar -xzf /tmp/vscode_cli.tar.gz -C "$HOME/.local/bin/"
    rm /tmp/vscode_cli.tar.gz
    echo "   VS Code CLI installed to ~/.local/bin/code"
    export PATH="$HOME/.local/bin:$PATH"
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
else
    echo "   VS Code CLI already present."
fi

# -----------------------------------------
# Step 5: Compile the C raytracer
# -----------------------------------------
echo ""
echo "🎨 [5/6] Compiling raytracer demo..."
proot-distro login ubuntu -- bash -c '
if [ -f ~/projects/pocket-server/demos/raytracer.c ]; then
    cd ~/projects/pocket-server/demos
    gcc -O2 -o raytracer raytracer.c -lm
    echo "   Raytracer compiled!"
else
    echo "   raytracer.c not found — copy project files first (see below)"
fi
'

# -----------------------------------------
# Step 6: Grant Termux:API permissions
# -----------------------------------------
echo ""
echo "🔑 [6/6] Testing Termux:API..."
if command -v termux-battery-status &>/dev/null; then
    echo "   Battery status:"
    termux-battery-status | head -5
    echo "   ✅ Termux:API is working!"
else
    echo "   ⚠️  termux-api not found. Run: pkg install termux-api"
fi

# -----------------------------------------
# Done!
# -----------------------------------------
echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║                    ✅ Setup Complete!                   ║"
echo "╠══════════════════════════════════════════════════════════╣"
echo "║                                                        ║"
echo "║  To start the VS Code tunnel:                          ║"
echo "║    proot-distro login ubuntu                           ║"
echo "║    (then from another Termux session, or use:)         ║"
echo "║    code tunnel --accept-server-license-terms           ║"
echo "║                                                        ║"
echo "║  To start the Pocket Server:                           ║"
echo "║    proot-distro login ubuntu                           ║"
echo "║    cd ~/projects/pocket-server                         ║"
echo "║    python3 app.py                                      ║"
echo "║                                                        ║"
echo "║  To start the tunnel inside Ubuntu:                    ║"
echo "║    proot-distro login ubuntu                           ║"
echo "║    ~/.vscode-server/bin/code tunnel                    ║"
echo "║                                                        ║"
echo "║  Android permissions (run once):                       ║"
echo "║    Grant Termux:API all permissions in Android          ║"
echo "║    Settings → Apps → Termux:API → Permissions          ║"
echo "║                                                        ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""
echo "📝 NOTE: If you reinstalled from F-Droid, copy the"
echo "   Pocket Server project files from your backup, or"
echo "   re-run the VS Code Copilot session to regenerate them."
echo ""
