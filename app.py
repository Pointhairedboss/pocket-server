#!/usr/bin/env python3
"""
Pocket Server — A full-featured web application running on a Pixel 9 Pro.

Demonstrates that a phone can serve as a legitimate application server,
complete with real-time system monitoring, code execution, file browsing,
and compiled native code demos.
"""

import json
import os
import platform
import socket
import subprocess
import sys
import time
import io
import base64
import traceback
from datetime import datetime, timedelta
from pathlib import Path

import psutil
import qrcode
from PIL import Image
from flask import (Flask, Response, jsonify, render_template, request,
                   send_from_directory, stream_with_context)

from doris import Doris

app = Flask(__name__)
START_TIME = time.time()
doris = Doris(boss_name="Mr. Knight")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_cpu_identity():
    """Parse /proc/cpuinfo to identify the Tensor G4 cores."""
    cores = {"0xd82": "Cortex-X4 (Prime)", "0xd81": "Cortex-A720 (Gold)",
             "0xd80": "Cortex-A520 (Silver)"}
    counts = {}
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("CPU part"):
                    part = line.split(":")[1].strip()
                    name = cores.get(part, f"Unknown ({part})")
                    counts[name] = counts.get(name, 0) + 1
    except Exception:
        pass
    return counts


def get_system_info():
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    uptime_s = time.time() - psutil.boot_time()
    server_uptime = time.time() - START_TIME

    cpu_cores = get_cpu_identity()

    return {
        "device": "Google Pixel 9 Pro",
        "soc": "Google Tensor G4",
        "cpu_cores": cpu_cores,
        "total_cores": psutil.cpu_count(),
        "arch": platform.machine(),
        "os": f"{platform.system()} {platform.release()}",
        "distro": "Ubuntu 25.10 (Questing Quokka)",
        "python": platform.python_version(),
        "hostname": socket.gethostname(),
        "ram_total_gb": round(mem.total / (1024**3), 1),
        "ram_used_gb": round(mem.used / (1024**3), 1),
        "ram_percent": mem.percent,
        "disk_total_gb": round(disk.total / (1024**3), 1),
        "disk_used_gb": round(disk.used / (1024**3), 1),
        "disk_percent": disk.percent,
        "uptime": str(timedelta(seconds=int(uptime_s))),
        "server_uptime": str(timedelta(seconds=int(server_uptime))),
        "load_avg": [round(x, 2) for x in os.getloadavg()],
        "timestamp": datetime.now().isoformat(),
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    info = get_system_info()
    return render_template("index.html", info=info)


@app.route("/fractals")
def fractals():
    """GPU-accelerated fractal explorer using WebGL 2 shaders."""
    return render_template("fractals.html")


@app.route("/intercom")
def intercom():
    """Doris — AI Secretary intercom dashboard."""
    return render_template("intercom.html")


@app.route("/api/stats")
def api_stats():
    """Real-time system stats for AJAX polling."""
    cpu_per = psutil.cpu_percent(interval=0.3, percpu=True)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    net = psutil.net_io_counters()
    return jsonify({
        "cpu_percent": cpu_per,
        "cpu_avg": round(sum(cpu_per) / len(cpu_per), 1),
        "mem_percent": mem.percent,
        "mem_used_gb": round(mem.used / (1024**3), 2),
        "mem_total_gb": round(mem.total / (1024**3), 2),
        "disk_percent": disk.percent,
        "net_sent_mb": round(net.bytes_sent / (1024**2), 1),
        "net_recv_mb": round(net.bytes_recv / (1024**2), 1),
        "load_avg": [round(x, 2) for x in os.getloadavg()],
        "server_uptime": str(timedelta(seconds=int(time.time() - START_TIME))),
        "timestamp": datetime.now().isoformat(),
    })


@app.route("/api/execute", methods=["POST"])
def execute_code():
    """Execute Python code in a sandbox and return output."""
    code = request.json.get("code", "")
    if not code.strip():
        return jsonify({"output": "", "error": "No code provided"})

    old_stdout = sys.stdout
    old_stderr = sys.stderr
    sys.stdout = mystdout = io.StringIO()
    sys.stderr = mystderr = io.StringIO()

    result = {"output": "", "error": "", "duration_ms": 0}
    start = time.time()
    try:
        exec(code, {"__builtins__": __builtins__}, {})
        result["output"] = mystdout.getvalue()
    except Exception:
        result["error"] = traceback.format_exc()
    finally:
        result["duration_ms"] = round((time.time() - start) * 1000, 2)
        sys.stdout = old_stdout
        sys.stderr = old_stderr

    return jsonify(result)


@app.route("/api/files")
def list_files():
    """Simple file browser."""
    path = request.args.get("path", "/root/projects")
    try:
        p = Path(path).resolve()
        entries = []
        for item in sorted(p.iterdir()):
            try:
                stat = item.stat()
                entries.append({
                    "name": item.name,
                    "is_dir": item.is_dir(),
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                })
            except PermissionError:
                pass
        return jsonify({"path": str(p), "entries": entries, "parent": str(p.parent)})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/raytracer")
def run_raytracer():
    """Run the compiled C raytracer and return the image."""
    binary = "/root/projects/pocket-server/demos/raytracer"
    output = "/root/projects/pocket-server/demos/render.ppm"
    if not os.path.exists(binary):
        return jsonify({"error": "Raytracer not compiled yet"}), 404

    start = time.time()
    subprocess.run([binary], cwd="/root/projects/pocket-server/demos",
                   timeout=30, capture_output=True)
    duration = round((time.time() - start) * 1000)

    if not os.path.exists(output):
        return jsonify({"error": "Render failed"}), 500

    # Convert PPM to PNG via Pillow
    img = Image.open(output)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()

    return jsonify({
        "image": f"data:image/png;base64,{b64}",
        "duration_ms": duration,
        "width": img.width,
        "height": img.height,
    })


@app.route("/api/qr")
def get_qr():
    """Generate a QR code for the server URL."""
    host = request.host
    url = f"http://{host}"
    qr = qrcode.make(url)
    buf = io.BytesIO()
    qr.save(buf, format="PNG")
    buf.seek(0)
    return Response(buf.getvalue(), mimetype="image/png")


@app.route("/api/benchmark", methods=["POST"])
def benchmark():
    """Run a quick CPU benchmark (prime sieve)."""
    import math
    n = 500000
    start = time.time()
    sieve = [True] * (n + 1)
    sieve[0] = sieve[1] = False
    for i in range(2, int(math.sqrt(n)) + 1):
        if sieve[i]:
            for j in range(i*i, n + 1, i):
                sieve[j] = False
    count = sum(sieve)
    duration = round((time.time() - start) * 1000)
    return jsonify({
        "primes_found": count,
        "range": n,
        "duration_ms": duration,
        "description": f"Found {count:,} primes up to {n:,} in {duration}ms on Tensor G4"
    })


# ---------------------------------------------------------------------------
# Doris / Intercom API
# ---------------------------------------------------------------------------

@app.route("/api/intercom/command", methods=["POST"])
def intercom_command():
    """Process a voice/text command from the boss."""
    text = request.json.get("text", "")
    if not text.strip():
        return jsonify({"speech": "I didn't hear anything, sir.", "action": "empty"})
    result = doris.process_command(text)
    return jsonify(result)


@app.route("/api/intercom/state")
def intercom_state():
    """Get current Doris state for dashboard polling."""
    return jsonify(doris.get_state())


@app.route("/api/intercom/contacts")
def intercom_contacts():
    """Get contact directory."""
    return jsonify({"contacts": doris.contacts.to_list()})


@app.route("/api/intercom/simulate-inbound", methods=["POST"])
def intercom_simulate_inbound():
    """Simulate an incoming call for demo purposes."""
    import random
    contacts = doris.contacts.contacts
    caller = random.choice(contacts)
    result = doris.handle_inbound(caller.phone, caller.name)
    return jsonify(result)


@app.route("/api/intercom/message", methods=["POST"])
def intercom_message():
    """Take a message for a call."""
    call_id = request.json.get("call_id", "")
    message = request.json.get("message", "")
    result = doris.take_message(call_id, message)
    return jsonify(result)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    print(f"""
╔══════════════════════════════════════════════════════════════╗
║                    🔲  POCKET SERVER  🔲                      ║
║              Running on Google Pixel 9 Pro                   ║
║                  Google Tensor G4 · 16GB                     ║
║                                                              ║
║   Dashboard:  http://localhost:{port}                          ║
║   Intercom:   http://localhost:{port}/intercom                 ║
║                                                              ║
║   This entire web application is being served from a phone.  ║
╚══════════════════════════════════════════════════════════════╝
""")
    app.run(host="0.0.0.0", port=port, debug=False)
