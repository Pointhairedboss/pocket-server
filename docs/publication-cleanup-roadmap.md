# Publication Cleanup Roadmap

Pocket Server has grown organically as a live experiment. That is part of the
appeal: it shows a modern Android phone acting as a personal cloud, development
workstation, phone-native assistant, and app factory.

This roadmap is intentionally conservative. The goal is to make the project
easy to explain and safer to maintain without breaking the working demos.

## Publication Concept

Pocket Server is a phone-sized self-hosted platform:

- **Observe** the device: system dashboard, CPU/RAM/disk/network stats, files,
  benchmarks.
- **Control** the device: browser terminal, Python execution, QR sharing, file
  browsing.
- **Communicate** through the device: Doris intercom, contacts, SMS, calls, TTS,
  Android share flow.
- **Create** on the device: Codex task runner, app generator, app remix, saved
  preview app library.
- **Show off compute**: WebGL fractals, native ARM64 raytracer, CPU benchmark.

The publication angle is not "this is a polished SaaS dashboard." It is:

> A phone can be a real server, development box, assistant, and app factory.

## Safety Rule

Do not do a large structural refactor until the current behavior is documented
and covered by basic smoke tests.

For now, prefer:

1. Documentation.
2. Small wrappers.
3. Compatibility aliases.
4. Feature flags or badges.
5. Smoke tests.

Avoid:

1. Moving many routes at once.
2. Renaming URLs without redirects or aliases.
3. Changing Termux/Android API calls while also changing UI.
4. Reworking `app.py` and templates in the same commit unless necessary.

## Product Shape

Present the app as five areas:

```text
Pocket Server
├── Dashboard       - live phone/server status
├── Pocket Terminal - browser shell into the proot environment
├── Codex Studio    - background app generation and remix
├── Doris Intercom  - phone-native assistant and communications
└── Compute Demos   - fractals, raytracer, benchmark
```

This structure can be expressed in README, navigation, page titles, and docs
before the code is physically split into modules.

## Stability Badges

Add status badges to README and eventually the dashboard:

- **Stable**: expected to work on a fresh setup.
- **Experimental**: works in current environment, subject to change.
- **Phone API Required**: depends on Termux:API or Android permissions.
- **OpenAI Key Required**: depends on `OPENAI_API_KEY`.
- **Codex Required**: depends on the `codex` CLI being installed and logged in.

Suggested current status:

| Area | Status | Notes |
|---|---|---|
| Dashboard stats | Stable | Core Flask + psutil path |
| Fractals | Stable | Browser/GPU dependent |
| Raytracer | Stable | Depends on compiled binary |
| Python sandbox | Experimental | Security-sensitive |
| File browser | Experimental | Security-sensitive |
| Pocket Terminal | Experimental, Codex optional | PTY/WebSocket path |
| Codex Studio | Experimental, Codex required | Background task runner |
| Pocket Operator | Experimental, OpenAI key required | Responses API chat |
| Doris Intercom | Experimental, Phone API required | Termux:API dependent |
| QR share | Experimental, Phone API required | Android share flow |

## Demo Script

Add a `/demo` page or README section that walks through a publication-friendly
sequence:

1. Open the dashboard and show live stats served from the phone.
2. Run the CPU benchmark.
3. Open the WebGL fractal explorer and pinch/zoom.
4. Run the native raytracer.
5. Open Pocket Terminal and show a shell prompt.
6. Use Codex Studio to generate a tiny counter app.
7. Save/open the generated app from the App Library.
8. Open Doris Intercom and show the phone-native integrations that are available
   on the current device.
9. Share the QR code to another device.

This lets viewers understand the project without needing every experimental
piece to be perfect.

## Cleanup Sequence

### Phase 1: Document and Guard

- Keep the current URLs stable.
- Add this roadmap and keep `docs/terminal-app-generation.md` current.
- Add a short "What is stable?" section to README.
- Add setup notes for required optional capabilities:
  - `OPENAI_API_KEY`
  - Codex CLI
  - Termux:API permissions
  - GitHub SSH setup
- Add `.gitignore` rules for runtime files.
- Add a smoke-test script that checks:
  - Python syntax
  - `/` returns 200
  - `/terminal` returns 200
  - `/api/preview-apps` returns JSON
  - preview parser accepts raw HTML and `html_base64`

### Phase 2: Thin Service Wrappers

Do not move all routes yet. First isolate logic into small helpers:

- Preview parser and validator.
- Preview app store.
- Codex task manager.
- Terminal session manager.
- Operator/OpenAI client.
- Doris Android bridge helpers.

Keep imports local and URLs unchanged.

### Phase 3: Module Split

Once the wrappers are stable, split files:

```text
pocket_server/
  __init__.py
  routes/
    dashboard.py
    terminal.py
    codex.py
    preview_apps.py
    doris.py
    demos.py
    system.py
  services/
    terminal_session.py
    codex_tasks.py
    preview_store.py
    preview_parser.py
    operator_chat.py
```

Use Flask blueprints, but preserve existing URLs.

### Phase 4: Presentation Pass

- Make the dashboard a launchpad for the five product areas.
- Add feature status badges.
- Add a demo page.
- Add screenshots or generated images.
- Add a short architecture diagram.
- Add a "Known rough edges" section instead of pretending everything is polished.

### Phase 5: Hardening

- Add authentication or LAN-only warnings for dangerous endpoints.
- Restrict Python execution and file browsing.
- Add task cancellation for Codex jobs.
- Store task logs with rotation.
- Add generated app size limits and validation.
- Add browser-side smoke checks for generated apps.

## High-Risk Areas

These should be changed carefully and separately:

- `/api/execute`: arbitrary code execution is powerful but dangerous.
- File browser: can expose sensitive filesystem paths.
- Browser terminal: remote shell access needs clear security warnings.
- Doris phone calls/SMS: depends on Android permissions and real-world side
  effects.
- Codex task runner: runs local CLI tasks and writes generated artifacts.

## Suggested README Positioning

Use language like:

> Pocket Server is an experimental self-hosted platform running on an Android
> phone. It combines a live system dashboard, browser terminal, Codex-powered app
> generator, phone-native assistant, and compute demos to show what modern mobile
> hardware can do without root or cloud infrastructure.

Be explicit that parts are experimental. That makes the project more credible,
not less.
