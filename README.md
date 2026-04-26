# Pocket Server

**An experimental attempt to turn an Android phone into a local AI-native productivity environment.**

Your phone isn't just a client — it's a computer you mostly rent back through
carrier, cloud, and app-store layers. Pocket Server explores a different shape:
hollow out as much of that telco/Google wedge as possible and expose the phone
as a local, user-controlled productivity environment with embedded AI.

The ambition is a low-friction "Linux for Android" experience behind an AI
frontend: a browser-based workspace where an assistant understands the local
context, has tools to operate the phone and Linux environment, and can make
small applications to meet user needs on demand.

Today, Pocket Server turns an Android phone into a pocket-sized personal cloud,
development workstation, phone-native assistant, and app factory. It serves a
real-time dashboard, browser terminal, Codex-powered app generation,
Android/Termux integrations, GPU graphics, native ARM64 code, and Python
experiments from hardware that fits in your pocket.

This project was built live on a Pixel 9 Pro during a VS Code tunnel session, proving that a modern smartphone has more than enough power to host, build, and serve real applications.

The project is intentionally experimental. Some features are stable demos, some
are phone-API dependent, and some are active prototypes. See
[Publication Cleanup Roadmap](docs/publication-cleanup-roadmap.md) for the plan
to tidy it up without breaking the fun parts.

---

## Long-Term Goal

Pocket Server is trying to become a local-first AI operating layer for Android:

- **Local productivity first**: use the phone's own CPU, GPU, storage, battery,
  network, sensors, and Android APIs before reaching for cloud services.
- **Linux without ceremony**: hide the rough edges of Termux/proot bootstrapping
  behind a web UI that feels like an appliance once started.
- **AI with operational context**: give the assistant access to the local repo,
  shell, preview apps, phone APIs, and task history so it can do useful work,
  not just answer questions.
- **Application generation as a normal action**: let the user describe a need,
  generate a small app, run it locally, remix it, and keep it in a personal app
  library.
- **Phone-native agency**: bridge into contacts, calls, SMS, TTS, sharing,
  clipboard, camera, sensors, and notifications where Android permissions allow.
- **A common phone-services bus**: expose SMS/MMS, dialer, contacts, clipboard,
  notifications, files, scheduled jobs, and generated apps through local APIs so
  small portable interfaces can cooperate without depending on carrier or vendor
  app silos.
- **Persistent appliance mode**: eventually solve startup, boot persistence,
  permissions, and packaging so the environment survives reboots and feels like
  a real local service.

If those pieces come together, the phone stops being only a locked-down app
launcher and becomes a personal AI workstation that happens to fit in a pocket.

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
| **QR MMS Share** | Builds a share-ready QR image with the raw URL rendered into the image and opens Android's share flow so it can be sent through Messages/MMS |
| **Pocket Operator Chat** | A website chat page backed by the OpenAI Responses API so you can ask for coding and server help without opening Termux |
| **Pocket Terminal** | Forwards a real persistent shell session from the proot environment into the website so you can drive the phone from the browser |
| **Codex Studio** | Runs Codex as a persisted background task runner to generate and remix single-file web apps into a local preview library |

---

## Product Shape

Pocket Server is easiest to understand as five connected layers:

| Layer | Purpose |
|---|---|
| **Dashboard** | Observe the phone as a local server: live system stats, files, QR, benchmark |
| **Pocket Terminal** | Operate the proot Linux environment from the browser |
| **Codex Studio** | Use embedded AI to generate and remix local apps through background tasks |
| **Doris Intercom** | Explore phone-native assistant workflows: contacts, calls, SMS, TTS |
| **Compute Demos** | Prove the hardware is real with fractals, raytracing, and benchmarks |

The publication angle is not that this is a polished SaaS dashboard. It is that
a phone can host a local AI productivity layer: server, development box,
assistant, and app factory, all under the user's control.

## Current Status

| Area | Status | Notes |
|---|---|---|
| Dashboard stats | Stable | Core Flask + psutil path |
| Fractals/raytracer/benchmark | Stable demo | Browser/GPU and compiled binary dependent |
| Python sandbox/file browser | Experimental | Useful, but security-sensitive |
| Pocket Terminal | Experimental | PTY + WebSocket browser shell |
| Codex Studio | Experimental | Requires the `codex` CLI |
| Pocket Operator | Experimental | Requires `OPENAI_API_KEY` |
| Doris Intercom | Experimental | Depends on Termux:API and Android permissions |
| QR share | Experimental | Depends on Android share flow |

Docs:

- [Terminal App Generation](docs/terminal-app-generation.md)
- [Publication Cleanup Roadmap](docs/publication-cleanup-roadmap.md)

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
| `/api/qr/share` | POST | Build a QR+URL share image and open Android's share flow for MMS-style sending |
| `/operator` | GET | Open the browser chat UI backed by the OpenAI API |
| `/terminal` | GET | Open the browser terminal UI backed by a PTY shell session |
| `/api/operator/chat` | POST | Send a chat message to the OpenAI Responses API |
| `/api/terminal/session` | POST | Create or attach to the persistent terminal session |
| `/api/terminal/output` | GET | Poll terminal output from the PTY session |
| `/api/terminal/input` | POST | Send keyboard input to the PTY session |
| `/api/terminal/resize` | POST | Resize the PTY from browser dimensions |
| `/api/terminal/control` | POST | Send control actions like interrupt, clear, or launch Codex |
| `/api/codex/tasks` | GET/POST | List or start persisted background Codex tasks |
| `/api/codex/tasks/<task_id>` | GET | Poll Codex task status, output tail, errors, and artifacts |
| `/api/codex/app-generator` | POST | Generate a saved single-file preview app from a plain-language request |
| `/api/codex/app-remix` | POST | Remix a selected saved preview app through a background Codex task |
| `/api/preview-apps` | GET/POST | List or save Pocket Terminal preview apps |
| `/api/preview-apps/<app_id>` | GET/PATCH/DELETE | Load, rename, or delete a saved preview app |
| `/preview-apps/<app_id>` | GET | Serve a saved preview app as HTML |
| `/api/benchmark` | POST | Run CPU prime sieve benchmark |

### Pocket Operator Setup

Set an OpenAI API key in the server environment before starting Flask:

```bash
export OPENAI_API_KEY="your_api_key_here"
export POCKET_CHAT_MODEL="gpt-5"   # optional
python3 app.py
```

Without `OPENAI_API_KEY`, the `/operator` page loads but chat requests are disabled.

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
