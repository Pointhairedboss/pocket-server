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
import textwrap
import urllib.error
import urllib.request
import threading
import select
import pty
import fcntl
import termios
import struct
import signal
import uuid
import re
import hashlib
from datetime import datetime, timedelta
from pathlib import Path

import psutil
import qrcode
from PIL import Image, ImageDraw, ImageFont
from flask import (Flask, Response, jsonify, render_template, request,
                   send_from_directory, stream_with_context)
from flask_sock import Sock

from doris import Doris

app = Flask(__name__)
sock = Sock(app)
START_TIME = time.time()
doris = Doris(boss_name="Mr. Knight")


def iso_now():
    return datetime.now().isoformat()


class TerminalSession:
    """A single persistent PTY-backed shell session for the browser terminal."""

    def __init__(self, shell="/bin/bash", cwd="/root"):
        self.id = str(uuid.uuid4())
        self.shell = shell
        self.cwd = cwd
        self.master_fd = None
        self.child_pid = None
        self.buffer = ""
        self.base_offset = 0
        self.closed = False
        self.last_activity = time.time()
        self.lock = threading.Lock()
        self.max_buffer = 250_000
        self.clients = set()
        self._start()

    def _start(self):
        pid, master_fd = pty.fork()
        if pid == 0:
            os.chdir(self.cwd)
            env = os.environ.copy()
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"
            os.execvpe(self.shell, [self.shell, "-l"], env)

        self.child_pid = pid
        self.master_fd = master_fd
        flags = fcntl.fcntl(self.master_fd, fcntl.F_GETFL)
        fcntl.fcntl(self.master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
        self.resize(120, 32)
        threading.Thread(target=self._reader_loop, daemon=True).start()

    def _append(self, text: str):
        with self.lock:
            self.buffer += text
            overflow = len(self.buffer) - self.max_buffer
            if overflow > 0:
                self.buffer = self.buffer[overflow:]
                self.base_offset += overflow
            self.last_activity = time.time()
            clients = list(self.clients)
        for client in clients:
            try:
                client.send(json.dumps({"type": "output", "data": text}))
            except Exception:
                with self.lock:
                    self.clients.discard(client)

    def _reader_loop(self):
        while not self.closed:
            try:
                ready, _, _ = select.select([self.master_fd], [], [], 0.2)
                if self.master_fd in ready:
                    chunk = os.read(self.master_fd, 4096)
                    if not chunk:
                        self.closed = True
                        break
                    self._append(chunk.decode("utf-8", errors="replace"))
            except OSError:
                self.closed = True
                break

    def write(self, data: str):
        if self.closed:
            return
        os.write(self.master_fd, data.encode("utf-8", errors="replace"))
        self.last_activity = time.time()

    def read_since(self, offset: int):
        with self.lock:
            if offset < self.base_offset:
                offset = self.base_offset
            rel = offset - self.base_offset
            chunk = self.buffer[rel:]
            next_offset = self.base_offset + len(self.buffer)
            return chunk, next_offset, self.closed

    def resize(self, cols: int, rows: int):
        if self.closed or self.master_fd is None:
            return
        winsz = struct.pack("HHHH", rows, cols, 0, 0)
        fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsz)

    def send_signal(self, sig):
        if self.closed or not self.child_pid:
            return
        try:
            os.kill(self.child_pid, sig)
        except ProcessLookupError:
            self.closed = True

    def register_client(self, ws):
        with self.lock:
            self.clients.add(ws)

    def unregister_client(self, ws):
        with self.lock:
            self.clients.discard(ws)


class TerminalManager:
    """Keeps one persistent terminal session alive for the web UI."""

    def __init__(self):
        self._session = None
        self._lock = threading.Lock()

    def get_or_create(self):
        with self._lock:
            if self._session is None or self._session.closed:
                self._session = TerminalSession()
            return self._session

    def reset(self):
        with self._lock:
            if self._session and not self._session.closed:
                self._session.send_signal(signal.SIGHUP)
                self._session.closed = True
            self._session = TerminalSession()
            return self._session

    def get(self, session_id: str):
        with self._lock:
            if self._session and self._session.id == session_id:
                return self._session
            return None


terminal_manager = TerminalManager()
preview_store_lock = threading.Lock()
PREVIEW_STORE_DIR = Path("/root/pocket-server/preview-library")
PREVIEW_STORE_DIR.mkdir(parents=True, exist_ok=True)
CODEX_TASK_DIR = PREVIEW_STORE_DIR / "jobs"
CODEX_TASK_DIR.mkdir(parents=True, exist_ok=True)
CODEX_FAILURE_LOG = CODEX_TASK_DIR / "failures.log"
capture_log_lock = threading.Lock()
CAPTURE_LOG_PATH = Path("/root/pocket-server/terminal-capture.log")
CAPTURE_LOG_MAX_BYTES = 500_000


class CodexTask:
    """Tracks one background Codex task and persists its status to disk."""

    def __init__(self, kind: str, request_text: str, app_id: str | None = None,
                 task_id: str | None = None, created_at: str | None = None):
        self.id = task_id or str(uuid.uuid4())
        self.kind = kind
        self.request_text = request_text
        self.app_id = app_id
        self.status = "queued"
        self.created_at = created_at or iso_now()
        self.updated_at = self.created_at
        self.error = None
        self.output_tail = ""
        self.result = None
        self.app = None
        self.artifacts = []
        self.lock = threading.Lock()

    @classmethod
    def from_dict(cls, data: dict):
        task = cls(
            data.get("kind", "generic"),
            data.get("request_text", ""),
            app_id=data.get("app_id"),
            task_id=data.get("id"),
            created_at=data.get("created_at"),
        )
        task.status = data.get("status", "queued")
        task.updated_at = data.get("updated_at", task.created_at)
        task.error = data.get("error")
        task.output_tail = data.get("output_tail", "")
        task.result = data.get("result")
        task.app = data.get("app")
        task.artifacts = data.get("artifacts", [])
        return task

    @property
    def path(self):
        return CODEX_TASK_DIR / f"{self.id}.json"

    def update(self, **fields):
        with self.lock:
            for key, value in fields.items():
                setattr(self, key, value)
            self.updated_at = iso_now()
            snapshot = self._snapshot_unlocked()
        self._persist(snapshot)

    def snapshot(self):
        with self.lock:
            return self._snapshot_unlocked()

    def _snapshot_unlocked(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "request_text": self.request_text,
            "app_id": self.app_id,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "error": self.error,
            "output_tail": self.output_tail,
            "result": self.result,
            "app": self.app,
            "artifacts": self.artifacts,
        }

    def persist(self):
        self._persist(self.snapshot())

    def _persist(self, snapshot: dict):
        self.path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")


class CodexTaskManager:
    """Runs background Codex tasks for app generation and related workflows."""

    def __init__(self):
        self.jobs = {}
        self.lock = threading.Lock()
        self._load_existing()

    def _load_existing(self):
        for path in CODEX_TASK_DIR.glob("*.json"):
            try:
                task = CodexTask.from_dict(json.loads(path.read_text(encoding="utf-8")))
                if task.status in {"queued", "running"}:
                    task.update(
                        status="failed",
                        error="Server restarted before this Codex task completed.",
                    )
                self.jobs[task.id] = task
            except Exception:
                continue

    def start(self, kind: str, request_text: str, app_id: str | None = None):
        job = CodexTask(kind, request_text, app_id=app_id)
        job.persist()
        with self.lock:
            self.jobs[job.id] = job
        threading.Thread(target=self._run_job, args=(job,), daemon=True).start()
        return job

    def get(self, job_id: str):
        with self.lock:
            return self.jobs.get(job_id)

    def list(self):
        with self.lock:
            tasks = [job.snapshot() for job in self.jobs.values()]
        tasks.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
        return tasks

    def _run_job(self, job: CodexTask):
        job.update(status="running", error=None, output_tail="")
        output_path = Path("/tmp") / f"pocket-codex-task-{job.id}.txt"
        try:
            output_path.unlink(missing_ok=True)
            prompt = build_codex_task_prompt(job)
            proc = subprocess.run(
                [
                    "codex",
                    "exec",
                    "--skip-git-repo-check",
                    "-C",
                    "/root",
                    "--output-last-message",
                    str(output_path),
                    prompt,
                ],
                cwd="/root",
                text=True,
                capture_output=True,
                timeout=420,
            )

            message = ""
            if output_path.exists():
                message = output_path.read_text(encoding="utf-8", errors="replace")
            combined = message or proc.stdout or ""
            tail = (combined or proc.stderr or "")[-6000:]
            job.update(output_tail=tail)

            if proc.returncode != 0:
                detail = (proc.stderr or combined or "Codex exited with a non-zero status.")[-2000:]
                raise RuntimeError(detail.strip() or "Codex exited with a non-zero status.")

            if job.kind in {"app_generation", "app_remix"}:
                title, html = extract_preview_payload(combined)
                saved = save_preview_app(title, html)
                app_data = load_preview_app(saved["id"])
                job.update(
                    status="completed",
                    app=app_data,
                    result={"type": "preview_app", "app_id": saved["id"]},
                    artifacts=[{"type": "preview_app", "id": saved["id"], "title": saved["title"]}],
                )
            else:
                job.update(status="completed", result={"type": "text", "text": combined})
        except subprocess.TimeoutExpired:
            self._fail_job(job, "Codex task timed out.")
        except Exception as exc:
            self._fail_job(job, str(exc))
        finally:
            try:
                output_path.unlink(missing_ok=True)
            except Exception:
                pass

    def _fail_job(self, job: CodexTask, error: str):
        job.update(status="failed", error=error)
        with CODEX_FAILURE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "id": job.id,
                "kind": job.kind,
                "request_text": job.request_text,
                "app_id": job.app_id,
                "error": error,
                "output_tail": job.output_tail,
                "failed_at": iso_now(),
            }) + "\n")


class AppGeneratorManager:
    """Compatibility facade for the older app-generator routes."""

    def __init__(self, task_manager: CodexTaskManager):
        self.task_manager = task_manager

    def start(self, request_text: str):
        return self.task_manager.start("app_generation", request_text)

    def get(self, job_id: str):
        return self.task_manager.get(job_id)


codex_task_manager = CodexTaskManager()
app_generator_manager = AppGeneratorManager(codex_task_manager)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def build_codex_preview_prompt(request_text: str) -> str:
    return textwrap.dedent(f"""
    Use the pocket-app-preview skill.

    Create this app: {request_text}

    Return exactly one Pocket Terminal app preview block.

    Rules:
    - Start with the line <<<POCKET_APP_BEGIN>>>.
    - The first line after the begin marker must be a single-line JSON object containing at least title.
    - After that, emit the complete self-contained HTML document with inline CSS and inline JavaScript.
    - The HTML must start with <!doctype html> or <html.
    - End with the line <<<POCKET_APP_END>>>.
    - Do not emit any explanation before or after the preview block.
    - Do not use tools or shell commands; build a browser-only single-file app.
    - Do not emit placeholder titles or placeholder HTML.
    """).strip()


def build_codex_remix_prompt(app_id: str, request_text: str) -> str:
    app_data = load_preview_app(app_id)
    if not app_data:
        raise RuntimeError("Preview app not found.")
    return textwrap.dedent(f"""
    Use the pocket-app-preview skill.

    Update this saved Pocket Terminal app.

    Current title: {app_data["title"]}
    Requested change: {request_text}

    Current HTML:
    ```html
    {app_data["html"]}
    ```

    Return exactly one updated Pocket Terminal app preview block.

    Rules:
    - Start with the line <<<POCKET_APP_BEGIN>>>.
    - The first line after the begin marker must be a single-line JSON object containing at least title.
    - After that, emit the complete self-contained HTML document with inline CSS and inline JavaScript.
    - The HTML must start with <!doctype html> or <html.
    - End with the line <<<POCKET_APP_END>>>.
    - Do not emit any explanation before or after the preview block.
    - Do not use tools or shell commands; build a browser-only single-file app.
    - Do not emit placeholder titles or placeholder HTML.
    """).strip()


def build_codex_task_prompt(task: CodexTask) -> str:
    if task.kind == "app_generation":
        return build_codex_preview_prompt(task.request_text)
    if task.kind == "app_remix":
        if not task.app_id:
            raise RuntimeError("app_id is required for app remix tasks.")
        return build_codex_remix_prompt(task.app_id, task.request_text)
    return task.request_text


def extract_preview_block(text: str) -> str:
    begin = "<<<POCKET_APP_BEGIN>>>"
    end = "<<<POCKET_APP_END>>>"
    begin_index = text.find(begin)
    end_index = text.find(end, begin_index + len(begin)) if begin_index != -1 else -1
    if begin_index == -1 or end_index == -1:
        raise RuntimeError("Codex did not emit a complete Pocket Terminal preview block.")
    return text[begin_index + len(begin):end_index].strip()


def parse_preview_payload(payload: str):
    payload = payload.strip()
    if not payload:
        raise RuntimeError("Preview block was empty.")

    if payload.startswith("{"):
        json_end = payload.find("\n")
        json_text = payload if json_end == -1 else payload[:json_end].strip()
        try:
            meta = json.loads(json_text)
        except json.JSONDecodeError:
            meta = None
        if isinstance(meta, dict) and ("html_base64" in meta or "html" in meta):
            title = str(meta.get("title") or "").strip()
            if "html_base64" in meta:
                encoded = str(meta.get("html_base64") or "")
                html = base64.b64decode(encoded.encode("ascii"), validate=False).decode("utf-8", errors="replace")
            else:
                html = str(meta.get("html") or "")
            return validate_preview_package(title, html)

    first_newline = payload.find("\n")
    if first_newline == -1:
        raise RuntimeError("Preview block did not include HTML after the metadata line.")

    meta_line = payload[:first_newline].strip()
    html = payload[first_newline + 1:].strip()
    meta = json.loads(meta_line)
    title = str(meta.get("title") or "").strip()
    return validate_preview_package(title, html)


def validate_preview_package(title: str, html: str):
    title = str(title or "").strip()
    html = str(html or "").strip()
    if not title:
        raise RuntimeError("Preview block metadata is missing title.")
    if title.lower() in {"short app title", "app title", "real app title"}:
        raise RuntimeError("Codex emitted a placeholder title.")
    if not html:
        raise RuntimeError("Preview block HTML was empty.")
    if "<html>...</html>" in html or "complete self-contained HTML document" in html:
        raise RuntimeError("Codex emitted placeholder HTML.")
    if len(html.encode("utf-8")) > 2_000_000:
        raise RuntimeError("Preview HTML is too large.")
    if not re.match(r"(?is)^\s*(<!doctype\s+html\b|<html[\s>])", html):
        raise RuntimeError("Preview HTML must start with <!doctype html> or <html.")
    return title, html


def extract_preview_payload(text: str):
    return parse_preview_payload(extract_preview_block(text))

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


def get_server_url():
    """Build the current server URL from the incoming request."""
    return f"http://{request.host}"


def make_qr_png(url: str) -> Image.Image:
    """Build a plain QR image for the provided URL."""
    qr = qrcode.QRCode(border=2, box_size=10)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")


def make_qr_share_image(url: str) -> Image.Image:
    """Build a share-ready image containing both the QR code and the raw URL."""
    qr_img = make_qr_png(url)
    font = ImageFont.load_default()
    draw_probe = ImageDraw.Draw(Image.new("RGB", (1, 1), "white"))
    wrapped = textwrap.wrap(url, width=38) or [url]

    padding = 32
    line_gap = 8
    text_heights = []
    text_width = 0
    for line in wrapped:
        bbox = draw_probe.textbbox((0, 0), line, font=font)
        text_width = max(text_width, bbox[2] - bbox[0])
        text_heights.append(bbox[3] - bbox[1])

    total_text_height = sum(text_heights) + line_gap * (len(wrapped) - 1)
    width = max(qr_img.width, text_width) + padding * 2
    height = padding + qr_img.height + 24 + total_text_height + padding

    canvas = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(canvas)

    qr_x = (width - qr_img.width) // 2
    canvas.paste(qr_img, (qr_x, padding))

    y = padding + qr_img.height + 24
    for idx, line in enumerate(wrapped):
        bbox = draw.textbbox((0, 0), line, font=font)
        line_width = bbox[2] - bbox[0]
        draw.text(((width - line_width) // 2, y), line, fill="black", font=font)
        y += text_heights[idx] + line_gap

    return canvas


def openai_chat_enabled():
    return bool(os.environ.get("OPENAI_API_KEY"))


def extract_openai_text(response_json: dict) -> str:
    """Best-effort extraction of assistant text from a Responses API payload."""
    output_text = response_json.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text.strip()

    parts = []
    for item in response_json.get("output", []):
        if item.get("type") != "message":
            continue
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"}:
                text = content.get("text", "")
                if text:
                    parts.append(text)

    return "\n".join(parts).strip()


def call_openai_chat(message: str, previous_response_id: str | None = None) -> dict:
    """Call the OpenAI Responses API with server-side credentials."""
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not configured on the server")

    payload = {
        "model": os.environ.get("POCKET_CHAT_MODEL", "gpt-5"),
        "instructions": (
            "You are Pocket Operator, a concise assistant embedded in Pocket Server. "
            "Help with coding, server operations, Android/Termux tasks, and general questions. "
            "Be direct and practical. If the user asks for an action you cannot actually perform "
            "from this web chat, say so clearly and explain the next step."
        ),
        "input": [
            {
                "role": "user",
                "content": [{"type": "input_text", "text": message}],
            }
        ],
        "max_output_tokens": 1200,
        "reasoning": {"effort": os.environ.get("POCKET_CHAT_REASONING", "low")},
    }
    if previous_response_id:
        payload["previous_response_id"] = previous_response_id

    req = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OpenAI API HTTP {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"OpenAI API connection failed: {e.reason}") from e

    data = json.loads(raw)
    text = extract_openai_text(data)
    return {
        "response_id": data.get("id"),
        "text": text or "No text returned.",
        "raw": data,
    }


def slugify_name(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:60] or "app"


ANSI_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
ANSI_OSC_RE = re.compile(r"\x1b\][^\x07]*(?:\x07|\x1b\\)")
ANSI_MISC_RE = re.compile(r"\x1b[@-_]")
ANSI_DCS_RE = re.compile(r"\x1b[P^_].*?(?:\x1b\\)", re.DOTALL)


def strip_ansi(text: str) -> str:
    text = ANSI_CSI_RE.sub("", text)
    text = ANSI_OSC_RE.sub("", text)
    text = ANSI_DCS_RE.sub("", text)
    text = ANSI_MISC_RE.sub("", text)
    return text.replace("\r", "")


def append_terminal_capture(text: str):
    """Append a cleaned PTY stream fragment to a rolling log file."""
    clean = strip_ansi(text)
    if not clean.strip():
        return

    with capture_log_lock:
        with CAPTURE_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(clean)
        try:
            size = CAPTURE_LOG_PATH.stat().st_size
        except FileNotFoundError:
            return
        if size <= CAPTURE_LOG_MAX_BYTES:
            return
        with CAPTURE_LOG_PATH.open("r", encoding="utf-8", errors="replace") as f:
            data = f.read()
        data = data[-CAPTURE_LOG_MAX_BYTES:]
        with CAPTURE_LOG_PATH.open("w", encoding="utf-8") as f:
            f.write(data)


def read_terminal_capture_tail(max_chars: int = 12000):
    if not CAPTURE_LOG_PATH.exists():
        return ""
    with capture_log_lock:
        return CAPTURE_LOG_PATH.read_text(encoding="utf-8", errors="replace")[-max_chars:]


def list_saved_previews():
    items = []
    with preview_store_lock:
        for path in sorted(PREVIEW_STORE_DIR.glob("*.json"), reverse=True):
            try:
                data = json.loads(path.read_text())
                items.append({
                    "id": path.stem,
                    "title": data.get("title", path.stem),
                    "created_at": data.get("created_at"),
                    "updated_at": data.get("updated_at"),
                    "hash": data.get("hash"),
                })
            except Exception:
                continue
    items.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return items


def save_preview_app(title: str, html: str):
    digest = hashlib.sha1(html.encode("utf-8")).hexdigest()
    slug = slugify_name(title)
    app_id = f"{slug}-{digest[:8]}"
    path = PREVIEW_STORE_DIR / f"{app_id}.json"
    now = datetime.now().isoformat()

    with preview_store_lock:
        if path.exists():
            data = json.loads(path.read_text())
            data["updated_at"] = now
        else:
            data = {
                "title": title,
                "html": html,
                "hash": digest,
                "created_at": now,
                "updated_at": now,
            }
        path.write_text(json.dumps(data, indent=2))

    return {
        "id": app_id,
        "title": title,
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
        "hash": digest,
    }


def load_preview_app(app_id: str):
    path = PREVIEW_STORE_DIR / f"{app_id}.json"
    if not path.exists():
        return None
    with preview_store_lock:
        data = json.loads(path.read_text())
    return {
        "id": app_id,
        "title": data.get("title", app_id),
        "html": data.get("html", ""),
        "created_at": data.get("created_at"),
        "updated_at": data.get("updated_at"),
        "hash": data.get("hash"),
    }


def update_preview_app(app_id: str, title: str):
    path = PREVIEW_STORE_DIR / f"{app_id}.json"
    if not path.exists():
        return None
    with preview_store_lock:
        data = json.loads(path.read_text())
        data["title"] = title
        data["updated_at"] = datetime.now().isoformat()
        path.write_text(json.dumps(data, indent=2))
    return {
        "id": app_id,
        "title": data["title"],
        "created_at": data.get("created_at"),
        "updated_at": data.get("updated_at"),
        "hash": data.get("hash"),
    }


def delete_preview_app(app_id: str):
    path = PREVIEW_STORE_DIR / f"{app_id}.json"
    if not path.exists():
        return False
    with preview_store_lock:
        path.unlink(missing_ok=True)
    return True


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


@app.route("/operator")
def operator():
    """Web chat interface backed by the OpenAI Responses API."""
    return render_template("operator.html", api_ready=openai_chat_enabled())


@app.route("/terminal")
def terminal():
    """Browser terminal attached to a persistent PTY inside the proot shell."""
    return render_template("terminal.html")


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
    qr = make_qr_png(get_server_url())
    buf = io.BytesIO()
    qr.save(buf, format="PNG")
    buf.seek(0)
    return Response(buf.getvalue(), mimetype="image/png")


@app.route("/api/qr/share", methods=["POST"])
def share_qr():
    """
    Create a QR image with the server URL rendered into the image and hand it
    off to Android's share flow so it can be sent via Messages/MMS.
    """
    url = get_server_url()
    out_dir = Path("/tmp/pocket-server")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "pocket-server-qr-share.png"

    share_img = make_qr_share_image(url)
    share_img.save(out_path, format="PNG")

    share_result = doris.share_qr_image(str(out_path))

    number = request.json.get("number", "").strip() if request.is_json else ""
    sms_result = None
    if number:
        sms_result = doris.send_sms(number, f"Pocket Server: {url}")

    return jsonify({
        "success": share_result.get("success", False),
        "share": share_result,
        "sms": sms_result,
        "url": url,
        "image_path": str(out_path),
        "notes": [
            "The QR image includes the raw URL inside the image for MMS-style sharing.",
            "Android will open the system share flow so you can hand the image to your messaging app.",
            "If a number was provided, the URL was also sent separately by SMS when available.",
        ],
    })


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


@app.route("/api/operator/chat", methods=["POST"])
def operator_chat():
    """Chat endpoint for the web operator console."""
    if not openai_chat_enabled():
        return jsonify({
            "success": False,
            "error": "OPENAI_API_KEY is not configured on the server.",
        }), 503

    body = request.get_json(silent=True) or {}
    message = (body.get("message") or "").strip()
    previous_response_id = (body.get("previous_response_id") or "").strip() or None
    if not message:
        return jsonify({"success": False, "error": "Message is required."}), 400

    try:
        result = call_openai_chat(message, previous_response_id=previous_response_id)
        return jsonify({
            "success": True,
            "message": result["text"],
            "response_id": result["response_id"],
            "model": os.environ.get("POCKET_CHAT_MODEL", "gpt-5"),
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/terminal/session", methods=["POST"])
def terminal_session():
    """Create or return the active browser terminal session."""
    body = request.get_json(silent=True) or {}
    reset = bool(body.get("reset"))
    session = terminal_manager.reset() if reset else terminal_manager.get_or_create()
    return jsonify({
        "success": True,
        "session_id": session.id,
        "closed": session.closed,
        "cwd": session.cwd,
        "shell": session.shell,
    })


@app.route("/api/terminal/output")
def terminal_output():
    """Poll terminal output from the PTY since the supplied character offset."""
    session_id = request.args.get("session_id", "")
    offset = request.args.get("offset", 0, type=int)
    session = terminal_manager.get(session_id)
    if not session:
        return jsonify({"success": False, "error": "Terminal session not found."}), 404

    chunk, next_offset, closed = session.read_since(offset)
    return jsonify({
        "success": True,
        "output": chunk,
        "offset": next_offset,
        "closed": closed,
    })


@app.route("/api/terminal/input", methods=["POST"])
def terminal_input():
    """Write raw text or control sequences to the PTY."""
    body = request.get_json(silent=True) or {}
    session_id = body.get("session_id", "")
    data = body.get("data", "")
    session = terminal_manager.get(session_id)
    if not session:
        return jsonify({"success": False, "error": "Terminal session not found."}), 404

    if data:
        session.write(data)
    return jsonify({"success": True})


@app.route("/api/terminal/resize", methods=["POST"])
def terminal_resize():
    """Resize the PTY to match the browser viewport."""
    body = request.get_json(silent=True) or {}
    session_id = body.get("session_id", "")
    cols = max(20, int(body.get("cols", 120)))
    rows = max(8, int(body.get("rows", 32)))
    session = terminal_manager.get(session_id)
    if not session:
        return jsonify({"success": False, "error": "Terminal session not found."}), 404

    session.resize(cols, rows)
    return jsonify({"success": True})


@app.route("/api/terminal/control", methods=["POST"])
def terminal_control():
    """Send simple control actions to the PTY session."""
    body = request.get_json(silent=True) or {}
    session_id = body.get("session_id", "")
    action = body.get("action", "")
    session = terminal_manager.get(session_id)
    if not session:
        return jsonify({"success": False, "error": "Terminal session not found."}), 404

    if action == "interrupt":
        session.send_signal(signal.SIGINT)
    elif action == "codex":
        session.write("codex\n")
    elif action == "clear":
        session.write("clear\n")
    else:
        return jsonify({"success": False, "error": "Unknown control action."}), 400

    return jsonify({"success": True})


@app.route("/api/preview-apps", methods=["GET"])
def preview_apps_list():
    """List saved terminal preview apps."""
    return jsonify({"success": True, "apps": list_saved_previews()})


@app.route("/api/codex/tasks", methods=["GET", "POST"])
def codex_task_start():
    """List or start background Codex tasks."""
    if request.method == "GET":
        return jsonify({"success": True, "tasks": codex_task_manager.list()})

    body = request.get_json(silent=True) or {}
    kind = (body.get("kind") or "generic").strip()
    request_text = (body.get("request") or "").strip()
    if not request_text:
        return jsonify({"success": False, "error": "Request is required."}), 400
    if kind not in {"generic", "app_generation", "app_remix"}:
        return jsonify({"success": False, "error": "Unsupported Codex task kind."}), 400
    app_id = (body.get("app_id") or "").strip() or None
    if kind == "app_remix" and not app_id:
        return jsonify({"success": False, "error": "app_id is required for app remix tasks."}), 400

    if app_id and not load_preview_app(app_id):
        return jsonify({"success": False, "error": "Preview app not found."}), 404

    job = codex_task_manager.start(kind, request_text, app_id=app_id)
    return jsonify({"success": True, "task": job.snapshot(), "job": job.snapshot()})


@app.route("/api/codex/tasks/<task_id>")
def codex_task_status(task_id):
    """Fetch persisted status for a background Codex task."""
    job = codex_task_manager.get(task_id)
    if not job:
        return jsonify({"success": False, "error": "Codex task not found."}), 404
    return jsonify({"success": True, "task": job.snapshot(), "job": job.snapshot()})


@app.route("/api/codex/app-generator", methods=["POST"])
def codex_app_generator_start():
    """Start a background Codex task that emits one preview app block."""
    body = request.get_json(silent=True) or {}
    request_text = (body.get("request") or "").strip()
    if not request_text:
        return jsonify({"success": False, "error": "Request is required."}), 400
    job = codex_task_manager.start("app_generation", request_text)
    return jsonify({"success": True, "task": job.snapshot(), "job": job.snapshot()})


@app.route("/api/codex/app-remix", methods=["POST"])
def codex_app_remix_start():
    """Start a background Codex task that updates a saved preview app."""
    body = request.get_json(silent=True) or {}
    request_text = (body.get("request") or "").strip()
    app_id = (body.get("app_id") or "").strip()
    if not app_id:
        return jsonify({"success": False, "error": "app_id is required."}), 400
    if not request_text:
        return jsonify({"success": False, "error": "Request is required."}), 400
    if not load_preview_app(app_id):
        return jsonify({"success": False, "error": "Preview app not found."}), 404
    job = codex_task_manager.start("app_remix", request_text, app_id=app_id)
    return jsonify({"success": True, "task": job.snapshot(), "job": job.snapshot()})


@app.route("/api/app-generator", methods=["POST"])
def app_generator_start():
    """Compatibility alias for the Codex app generator route."""
    body = request.get_json(silent=True) or {}
    request_text = (body.get("request") or "").strip()
    if not request_text:
        return jsonify({"success": False, "error": "Request is required."}), 400

    job = codex_task_manager.start("app_generation", request_text)
    return jsonify({"success": True, "task": job.snapshot(), "job": job.snapshot()})


@app.route("/api/app-generator/<job_id>")
def app_generator_status(job_id):
    """Compatibility alias for fetching a Codex task."""
    job = codex_task_manager.get(job_id)
    if not job:
        return jsonify({"success": False, "error": "Generation job not found."}), 404
    return jsonify({"success": True, "task": job.snapshot(), "job": job.snapshot()})


@app.route("/api/preview-apps", methods=["POST"])
def preview_apps_save():
    """Persist a rendered terminal preview app into the local library."""
    body = request.get_json(silent=True) or {}
    title = (body.get("title") or "").strip()
    html = body.get("html") or ""
    if not title or not html.strip():
        return jsonify({"success": False, "error": "Title and html are required."}), 400

    saved = save_preview_app(title, html)
    return jsonify({"success": True, "app": saved})


@app.route("/api/preview-apps/<app_id>")
def preview_app_get(app_id):
    """Fetch a saved terminal preview app."""
    app_data = load_preview_app(app_id)
    if not app_data:
        return jsonify({"success": False, "error": "Preview app not found."}), 404
    return jsonify({"success": True, "app": app_data})


@app.route("/api/preview-apps/<app_id>", methods=["PATCH"])
def preview_app_update(app_id):
    """Rename a saved terminal preview app."""
    body = request.get_json(silent=True) or {}
    title = (body.get("title") or "").strip()
    if not title:
        return jsonify({"success": False, "error": "Title is required."}), 400

    app_data = update_preview_app(app_id, title)
    if not app_data:
        return jsonify({"success": False, "error": "Preview app not found."}), 404
    return jsonify({"success": True, "app": app_data})


@app.route("/api/preview-apps/<app_id>", methods=["DELETE"])
def preview_app_delete(app_id):
    """Delete a saved terminal preview app."""
    deleted = delete_preview_app(app_id)
    if not deleted:
        return jsonify({"success": False, "error": "Preview app not found."}), 404
    return jsonify({"success": True})


@app.route("/preview-apps/<app_id>")
def preview_app_render(app_id):
    """Serve a saved preview app as a stable HTML page."""
    app_data = load_preview_app(app_id)
    if not app_data:
        return Response("Preview app not found.", status=404, mimetype="text/plain")
    return Response(app_data["html"], mimetype="text/html")


@app.route("/preview-apps/<app_id>/download")
def preview_app_download(app_id):
    """Download a saved preview app as an HTML file."""
    app_data = load_preview_app(app_id)
    if not app_data:
        return Response("Preview app not found.", status=404, mimetype="text/plain")
    filename = f"{slugify_name(app_data['title']) or app_id}.html"
    return Response(
        app_data["html"],
        mimetype="text/html",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@sock.route("/ws/terminal")
def terminal_ws(ws):
    """WebSocket transport for the PTY-backed browser terminal."""
    session_id = request.args.get("session_id", "")
    session = terminal_manager.get(session_id)
    if not session:
        ws.send(json.dumps({"type": "error", "error": "Terminal session not found."}))
        return

    session.register_client(ws)
    try:
        chunk, _, closed = session.read_since(0)
        if chunk:
            ws.send(json.dumps({"type": "output", "data": chunk}))
        if closed:
            ws.send(json.dumps({"type": "status", "status": "closed"}))
            return

        while True:
            raw = ws.receive()
            if raw is None:
                break
            try:
                msg = json.loads(raw)
            except Exception:
                continue

            msg_type = msg.get("type")
            if msg_type == "input":
                session.write(msg.get("data", ""))
            elif msg_type == "resize":
                cols = max(20, int(msg.get("cols", 120)))
                rows = max(8, int(msg.get("rows", 32)))
                session.resize(cols, rows)
            elif msg_type == "control":
                action = msg.get("action", "")
                if action == "interrupt":
                    session.send_signal(signal.SIGINT)
                elif action == "codex":
                    session.write("codex\r")
                elif action == "clear":
                    session.write("clear\r")
            elif msg_type == "ping":
                ws.send(json.dumps({"type": "pong"}))
    finally:
        session.unregister_client(ws)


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


@app.route("/api/intercom/inbound", methods=["POST"])
def intercom_inbound():
    """Register an incoming call. Press when the phone rings."""
    caller_name = request.json.get("name", "").strip()
    caller_number = request.json.get("number", "").strip()
    if not caller_name and not caller_number:
        return jsonify({"success": False, "error": "Provide a caller name or number"})
    result = doris.handle_inbound(caller_number, caller_name)
    # Announce on the phone speaker
    call_data = result.get("data", {}).get("call", {})
    contact_name = call_data.get("contact", {}).get("name", caller_name or caller_number)
    doris.speak(f"Incoming call from {contact_name}, sir.")
    return jsonify(result)


@app.route("/api/intercom/call-log/poll")
def intercom_call_poll():
    """Poll for new incoming/missed calls. Called by UI every few seconds."""
    new_events = doris.check_call_log()
    pending = doris.get_pending_events()
    return jsonify({"events": pending})


@app.route("/api/intercom/call-log/latest")
def intercom_call_latest():
    """Get the most recent call log entry."""
    latest = doris.get_latest_call()
    return jsonify({"call": latest})


@app.route("/api/intercom/message", methods=["POST"])
def intercom_message():
    """Take a message for a call."""
    call_id = request.json.get("call_id", "")
    message = request.json.get("message", "")
    result = doris.take_message(call_id, message)
    return jsonify(result)


@app.route("/api/intercom/sms", methods=["POST"])
def intercom_sms():
    """Send an SMS directly via API."""
    number = request.json.get("number", "")
    message = request.json.get("message", "")
    if not number or not message:
        return jsonify({"success": False, "error": "Number and message required"})
    result = doris.send_sms(number, message)
    return jsonify(result)


@app.route("/api/intercom/sms/inbox")
def intercom_sms_inbox():
    """Read SMS inbox."""
    count = request.args.get("count", 10, type=int)
    messages = doris.read_sms(count=count, sms_type="inbox")
    return jsonify({"messages": messages})


@app.route("/api/intercom/contacts/reload", methods=["POST"])
def intercom_contacts_reload():
    """Reload contacts from Android."""
    success = doris.contacts.reload()
    return jsonify({
        "success": success,
        "count": len(doris.contacts.contacts),
        "source": "android" if doris.contacts._android_loaded else "demo",
    })


@app.route("/api/intercom/speak", methods=["POST"])
def intercom_speak():
    """Speak text via TTS on the phone."""
    text = request.json.get("text", "")
    if not text:
        return jsonify({"success": False, "error": "No text provided"})
    result = doris.speak(text)
    return jsonify({"success": result, "engine": doris._tts_engine})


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
