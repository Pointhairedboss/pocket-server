#!/bin/bash
# Pocket Server — Launch Script
# Run this on your Pixel 9 Pro to start the web application server

set -e
cd "$(dirname "$0")"

echo ""
echo "  ╔══════════════════════════════════════════════════════╗"
echo "  ║           📱 POCKET SERVER — Pixel 9 Pro            ║"
echo "  ║                                                      ║"
echo "  ║  A full web application running on your phone.       ║"
echo "  ║  Google Tensor G4 · 16GB RAM · Ubuntu 25.10         ║"
echo "  ╚══════════════════════════════════════════════════════╝"
echo ""

# Ensure raytracer is compiled
if [ ! -f demos/raytracer ]; then
    echo "🔨 Compiling C raytracer..."
    gcc -O2 -o demos/raytracer demos/raytracer.c -lm
    echo "✅ Compiled!"
fi

echo "🚀 Starting Pocket Server on port 8080..."
echo "   Open http://localhost:8080 in your browser"
echo ""
python3 app.py
