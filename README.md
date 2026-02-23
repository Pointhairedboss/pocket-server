# Pocket Server

**A full-featured web application server running on a Google Pixel 9 Pro.**

Your phone isn't just a client — it's a server. Pocket Server turns an Android phone into a legitimate development machine and application host, serving a real-time dashboard, GPU-accelerated graphics, compiled native code, and a Python sandbox — all from hardware that fits in your pocket.

This project was built live on a Pixel 9 Pro during a VS Code tunnel session, proving that a modern smartphone has more than enough power to host, build, and serve real applications.

---

## What It Does

Pocket Server is a Flask web application that showcases everything a phone-as-server can do:

| Feature | Description |
|---|---|
| **Real-Time System Monitor** | Live CPU, RAM, disk, and network stats with per-core utilization for all 8 Tensor G4 cores (Cortex-X4 + A720 + A520), updating every 2 seconds with sparkline history charts |
| **GPU Fractal Explorer** | Full-screen WebGL 2 shader program rendering 5 fractal types (Mandelbrot, Julia, Burning Ship, Tricorn, Phoenix) with 5 color palettes, up to 2048 iterations, smooth coloring, interactive pan/zoom, touch gestures, and animation — all at 60fps on the Immortalis-G715 GPU |
| **C Raytracer** | A native ARM64 binary compiled on the phone itself — renders an 800×600 scene with reflective spheres, shadows, checkered floor, Blinn-Phong shading, and 2×2 supersampling anti-aliasing in under 1 second |
| **Python Sandbox** | Execute arbitrary Python code from the browser with live output, error tracing, and execution timing — includes preloaded examples (Fibonacci, matrix math, Mandelbrot ASCII) |
| **CPU Benchmark** | Prime sieve benchmark (500K range) to measure raw compute on the Tensor G4 |
| **File Browser** | Navigate the phone's filesystem from the browser |
| **QR Code Generator** | Generates a QR code linking to the server for quick access from other devices |

---

## How It Works

The stack runs entirely on the phone, no cloud involved:

```
┌─────────────────────────────────────────────────┐
│                  Android (Pixel 9 Pro)          │
│                                                 │
│  ┌──────────────────────────────────────────┐   │
│  │  Termux (terminal emulator, no root)     │   │
│  │                                          │   │
│  │  ┌──────────────────────────────────┐    │   │
│  │  │  PRoot-Distro → Ubuntu 25.10    │    │   │
│  │  │                                  │    │   │
│  │  │  ┌──────────────────────────┐    │    │   │
│  │  │  │  Flask (Python 3.13)     │    │    │   │
│  │  │  │  ├── Dashboard UI       │    │    │   │
│  │  │  │  ├── WebGL 2 Fractals   │    │    │   │
│  │  │  │  ├── System APIs        │    │    │   │
│  │  │  │  └── Native C binaries  │    │    │   │
│  │  │  └──────────────────────────┘    │    │   │
│  │  │                                  │    │   │
│  │  │  VS Code Tunnel (remote IDE)     │    │   │
│  │  └──────────────────────────────────┘    │   │
│  │                                          │   │
│  │  Termux:API (battery, sensors, etc.)     │   │
│  └──────────────────────────────────────────┘   │
└─────────────────────────────────────────────────┘
```

- **Termux** provides a Linux terminal environment on Android without root
- **PRoot-Distro** installs a full Ubuntu userland inside Termux via `proot` (syscall translation, no containers, no root)
- **Flask** serves the web dashboard on port 8080
- **VS Code Tunnel** lets you develop on the phone from any browser or desktop VS Code instance — identical to a remote SSH session
- **Termux:API** bridges into Android hardware (battery status, sensors, notifications) from the Linux environment

---

## Install from Scratch

### Prerequisites

- An Android phone (tested on Pixel 9 Pro, should work on any modern ARM64 device)
- **Termux** installed from [F-Droid](https://f-droid.org/packages/com.termux/) *(not the Play Store — the Play Store version is outdated)*
- **Termux:API** installed from [F-Droid](https://f-droid.org/packages/com.termux.api/) *(must be from the same source as Termux)*

### Quick Start (Automated)

Download and run the setup script in Termux:

```bash
# In Termux (not proot):
curl -fsSL https://raw.githubusercontent.com/Pointhairedboss/pocket-server/master/setup-pocket-server.sh -o ~/setup-pocket-server.sh
bash ~/setup-pocket-server.sh
```

This handles everything: Termux packages, Ubuntu installation, Python dependencies, VS Code CLI, and raytracer compilation.

### Manual Step-by-Step

If you prefer to do it yourself:

```bash
# 1. Install proot-distro and tools in Termux
pkg update -y && pkg upgrade -y
pkg install -y proot-distro termux-api git curl

# 2. Install Ubuntu
proot-distro install ubuntu

# 3. Log into Ubuntu and install dependencies
proot-distro login ubuntu

# Inside Ubuntu:
apt update && apt install -y build-essential git curl python3 python3-pip
pip3 install --break-system-packages flask psutil qrcode pillow

# 4. Clone the project
cd ~/projects
git clone https://github.com/Pointhairedboss/pocket-server.git
cd pocket-server

# 5. Compile the raytracer
cd demos
gcc -O2 -o raytracer raytracer.c -lm
cd ..

# 6. Run it
python3 app.py
```

The server starts on **http://localhost:8080**.

### Setting Up VS Code Tunnel (Optional)

To develop remotely on the phone from any browser:

```bash
# Download VS Code CLI (inside Ubuntu proot)
curl -Lk 'https://code.visualstudio.com/sha/download?build=stable&os=cli-alpine-arm64' -o /tmp/vscode.tar.gz
mkdir -p ~/.local/bin && tar -xzf /tmp/vscode.tar.gz -C ~/.local/bin/
export PATH="$HOME/.local/bin:$PATH"

# Start the tunnel
code tunnel --accept-server-license-terms
```

Authenticate with your GitHub account and you get a full VS Code session running on your phone, accessible from `https://vscode.dev`.

---

## Capabilities Unlocked

Running a real Linux environment on your phone opens up more than you might expect:

### Development Machine in Your Pocket
- Full GCC 15 toolchain — compile C, C++, Fortran natively on ARM64
- Python 3.13 with pip — install anything from PyPI
- Git for version control, `gh` CLI for GitHub workflows
- VS Code tunnel turns any browser into a remote IDE connected to your phone

### Application Server
- Serve real web applications over HTTP to any device on the same network
- Flask, Django, FastAPI — any Python web framework works
- WebSocket support for real-time apps
- Static file serving and template rendering

### Native Computation
- Compile and run C/C++ at native speed — the Tensor G4's Cortex-X4 core is a modern ARM64 powerhouse
- The raytracer renders an 800×600 scene with reflections and anti-aliasing in ~840ms
- Prime sieve benchmarks show real server-class single-thread performance

### GPU Programming
- WebGL 2 shaders run on the Immortalis-G715 GPU — the same GPU that runs AAA mobile games
- Real-time fractal rendering at 60fps with mathematically deep zoom levels
- Potential for WebGPU compute shaders as browser support matures

### Android Hardware Access
- **Battery monitoring** — percentage, temperature, charging status via Termux:API
- **Sensors** — accelerometer, gyroscope, proximity (via Termux:API)
- **Notifications** — push Android notifications from scripts
- **Location** — GPS access via `termux-location`
- **Camera** — capture photos via `termux-camera-photo`
- **Clipboard, TTS, vibration** — all accessible from the command line

### What You Can't Do (PRoot Limitations)
- No Docker or containers (no kernel namespaces)
- No `systemd` or init system
- No raw sockets or packet capture
- No binding to ports below 1024
- No kernel modules or eBPF

---

## Project Structure

```
pocket-server/
├── app.py                    # Flask application (routes, APIs, system monitoring)
├── start.sh                  # Launch script (compiles raytracer if needed)
├── setup-pocket-server.sh    # Full bootstrap for fresh Termux install
├── templates/
│   ├── index.html            # Main dashboard (real-time stats, code sandbox, file browser)
│   └── fractals.html         # WebGL 2 GPU fractal explorer (5 fractals, 5 palettes)
├── demos/
│   ├── raytracer.c           # C ray tracer source (reflections, shadows, AA)
│   ├── raytracer             # Compiled ARM64 binary
│   └── render.ppm            # Last rendered output
└── static/                   # Static assets
```

## API Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/` | GET | Main dashboard |
| `/fractals` | GET | GPU fractal explorer |
| `/api/stats` | GET | Real-time system stats (CPU, RAM, disk, network) |
| `/api/execute` | POST | Execute Python code `{"code": "..."}` |
| `/api/files?path=` | GET | Browse filesystem |
| `/api/raytracer` | GET | Run raytracer, return PNG as base64 |
| `/api/qr` | GET | Generate QR code for server URL |
| `/api/benchmark` | POST | Run CPU prime sieve benchmark |

---

## Hardware Specs

| Component | Detail |
|---|---|
| Device | Google Pixel 9 Pro |
| SoC | Google Tensor G4 |
| CPU | 1× Cortex-X4 (Prime) + 3× Cortex-A720 (Gold) + 4× Cortex-A520 (Silver) |
| GPU | Arm Immortalis-G715 |
| RAM | 16 GB |
| Storage | 256 GB (UFS 4.0) |
| OS | Android → Termux → PRoot Ubuntu 25.10 |

---

## Why This Matters

A phone from 2024 has:
- More RAM than most cloud VMs (16 GB)
- A faster single-thread CPU core than many servers
- A GPU that can shade millions of fragments per frame
- 256 GB of fast storage
- Built-in battery backup (it *is* the UPS)
- Cellular + Wi-Fi networking
- Camera, GPS, accelerometer, and a dozen other sensors

All of this runs **without root, without unlocking the bootloader, without voiding your warranty.** Just install Termux and go.

The gap between "phone" and "server" is a software abstraction, not a hardware limitation.

---

## License

MIT
