# Pocket Terminal App Generation

This document captures the experimental Codex task pipeline currently wired
through Pocket Terminal. Codex is now treated as a reusable backend task runner,
not only as something visible inside the terminal.

## Current Pieces

- `templates/terminal.html` is the browser UI.
- `app.py` owns the PTY terminal session, WebSocket transport, Codex task
  manager, background app generator/remix jobs, and preview-library routes.
- `preview-library/*.json` stores generated apps as JSON records.
- `preview-library/jobs/*.json` stores persisted Codex task records.
- `preview-library/jobs/failures.log` stores failed task details.
- Saved apps are served back as HTML from `/preview-apps/<app_id>`.

## Preview Protocol

Generated apps are expected to arrive as one complete block. The first line
after the begin marker is JSON metadata; the rest is the full HTML document:

```text
<<<POCKET_APP_BEGIN>>>
{"title":"Real app title"}
<!doctype html>
<html>...</html>
<<<POCKET_APP_END>>>
```

The first line after `<<<POCKET_APP_BEGIN>>>` must be a single-line JSON object
with at least `title`. Everything after that line, until
`<<<POCKET_APP_END>>>`, is treated as the full self-contained HTML document.

The parser also supports the earlier JSON-only form:

```text
<<<POCKET_APP_BEGIN>>>
{"title":"Real app title","html_base64":"PGh0bWw+Li4uPC9odG1sPg=="}
<<<POCKET_APP_END>>>
```

Both backend and frontend parsing reject empty titles, empty HTML, common
placeholder titles, placeholder HTML, oversized HTML, and documents that do not
start with `<!doctype html>` or `<html`.

## Path 1: Interactive Terminal Capture

The terminal page opens a real PTY-backed shell:

1. Browser calls `POST /api/terminal/session`.
2. Backend creates a `TerminalSession` with `pty.fork()` and `/bin/bash -l`.
3. Browser connects to `/ws/terminal?session_id=...`.
4. xterm.js sends keyboard input over the WebSocket.
5. PTY output is streamed back as `{type: "output", data: "..."}` messages.

When the UI sees `<<<POCKET_APP_BEGIN>>>` in the PTY stream, it stops writing
that block to xterm and starts buffering it. When it sees
`<<<POCKET_APP_END>>>`, it parses the payload, renders the HTML into the iframe
with `srcdoc`, and saves it with `POST /api/preview-apps`.

Relevant controls:

- `Launch Codex` sends the `codex` control action into the PTY.
- `Ask For Preview` injects a prompt into the terminal asking Codex to emit the
  preview protocol.
- `Cancel Stream` drops a partially received preview block.
- `Remix Selected` uses the background remix endpoint for the selected saved app.

This path depends on the interactive Codex process behaving well in a terminal
and emitting one uninterrupted preview block.

## Path 2: Codex Task Runner

The `Generate App` and `Remix Selected` buttons do not use the visible terminal.
They run persisted background Codex tasks:

1. Browser calls `POST /api/codex/app-generator` or
   `POST /api/codex/app-remix`.
2. `CodexTaskManager` creates a persisted task record in
   `preview-library/jobs/`.
3. A daemon thread runs:

   ```text
   codex exec --skip-git-repo-check -C /root --output-last-message /tmp/pocket-codex-task-<task>.txt <prompt>
   ```

4. The prompt is produced by `build_codex_task_prompt()`, which dispatches to
   app generation or app remix prompt builders.
5. The backend reads the output file, falls back to stdout if needed, and calls
   `extract_preview_payload()`.
6. If parsing succeeds, `save_preview_app()` stores the app and the job becomes
   `completed`.
7. Browser polls `GET /api/codex/tasks/<task_id>` until the task completes or
   fails, then renders the saved app into the iframe.

This path is the better direction for “type what I want and make an app” because
it avoids trying to automate an interactive terminal session.

Task routes:

- `GET /api/codex/tasks` lists persisted task records.
- `POST /api/codex/tasks` starts a generic task with `{kind, request, app_id}`.
- `GET /api/codex/tasks/<task_id>` returns persisted task status.
- `POST /api/codex/app-generator` starts an app-generation task.
- `POST /api/codex/app-remix` starts a task that loads a saved app and emits an
  updated preview app.
- `POST /api/app-generator` and `GET /api/app-generator/<job_id>` remain
  compatibility aliases for older UI/API calls.

## Preview Library

Saved app files live in `preview-library/` and are named:

```text
<slugified-title>-<sha1-html-prefix>.json
```

Each JSON file contains:

```json
{
  "title": "App title",
  "html": "<!doctype html>...",
  "hash": "sha1 of html",
  "created_at": "ISO timestamp",
  "updated_at": "ISO timestamp"
}
```

Routes:

- `GET /api/preview-apps` lists saved apps.
- `POST /api/preview-apps` saves `{title, html}`.
- `GET /api/preview-apps/<app_id>` returns one saved app.
- `PATCH /api/preview-apps/<app_id>` renames an app.
- `DELETE /api/preview-apps/<app_id>` deletes an app.
- `GET /preview-apps/<app_id>` serves the app as HTML.
- `GET /preview-apps/<app_id>/download` downloads the app HTML.

## Known Issues

- There is no server-side validation that generated HTML is safe or small. Apps
  are sandboxed in the iframe, but `/preview-apps/<id>` serves the HTML directly.
- `save_preview_app()` uses the HTML hash in the ID. Editing an app creates a new
  ID unless the HTML is identical.
- The UI parser and backend parser are similar but separate. They can drift.
- `PREVIEW_STORE_DIR` is hard-coded to `/root/pocket-server/preview-library`.
- Long-running generated games can be saved successfully while still being
  functionally poor. The pipeline only validates packaging, not app quality.

## Minimal Verification

From `/root/pocket-server`:

```bash
python3 -m py_compile app.py doris.py
git diff --check
```

With the server running:

```bash
curl -s http://127.0.0.1:8080/api/preview-apps
curl -s -X POST http://127.0.0.1:8080/api/codex/app-generator \
  -H 'Content-Type: application/json' \
  -d '{"request":"a tiny counter app with plus, minus, and reset buttons"}'
```

Then poll the returned job ID:

```bash
curl -s http://127.0.0.1:8080/api/codex/tasks/<task_id>
```

## Recommended Next Changes

1. Move the duplicated frontend parser into a server endpoint so there is only
   one preview parser and validator.
2. Add task cancellation and process-group cleanup for long-running Codex jobs.
3. Add a task detail drawer in the UI for `output_tail`, error text, artifacts,
   and failure-log entries.
4. Add automated smoke checks for generated apps: iframe loads, canvas nonblank
   when present, no console errors, mobile viewport fits.
5. Add a repo-aware Codex task type for code review and implementation work,
   using the same persisted task records and artifact model.
