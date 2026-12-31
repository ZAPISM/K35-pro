# K35

K35 is a local-first, human-supervised multi-agent orchestration platform. It is a chat-first workspace where teams of AI agents run workflows step by step, with approval gates, shared context, tools, knowledge, evaluation and full run history. It runs entirely on one PC: FastAPI + SQLite for the backend, React + Vite for the interface, served at `http://127.0.0.1:8135`.

## Install on a client PC (Windows 10/11, 64-bit)

1. Get `K35-Setup-1.0.0.exe` (built to `dist-installer\` by the script below, or attached to a GitHub release).
2. Double-click it. If SmartScreen warns about an unknown publisher (the build is not code-signed), choose **More info > Run anyway**.
3. Keep the default per-user location (`%LOCALAPPDATA%\Programs\K35`); no administrator rights are needed. Click **Install**, then **Finish** with **Launch K35** ticked.
4. K35 opens a small control window and your browser. Start Menu shortcuts: **K35**, **K35 Setup Guide**, **Uninstall K35**.

The full step-by-step guide, including provider and API key setup, data locations, command line options and troubleshooting, is in [docs/K35-Setup-Guide.md](docs/K35-Setup-Guide.md) (a styled offline copy, [docs/K35-Setup-Guide.html](docs/K35-Setup-Guide.html), is installed with the app and opened from the Start Menu).

Client data lives in `%LOCALAPPDATA%\K35\data` (`K35.db` and `.secret.key`); logs in `%LOCALAPPDATA%\K35\logs\k35.log`. The installed app never writes inside Program Files.

## What is included

- **Chat-first workspace**: conversation thread with live agent steps, inline approval gates, deliverables, execution rail.
- **Sidebar**: conversations with a `...` menu (Open, Rename, Run again, Archive/Unarchive, Delete), an Archived group, collapsible sections, and a manual collapse toggle that turns the sidebar into a 72 px icon rail.
- **Agents and teams**: role-based agents, manual or proposed teams, per-agent provider/model settings.
- **Workflows**: visual node builder with versions, starter tasks (a 15-step flagship, Quick Research Brief, Approval-Gated Outreach) and a replayable demo.
- **Execution engine**: background runs persisted in SQLite, checkpoints, retries, cancel, pause/resume, server-enforced approvals with revalidation, audit log.
- **Providers**: keyless free models (classic Pollinations gateway: Nemotron 3.5 Lightning, OVH Reasoning, GPT-OSS), free-tier Pollinations catalog, OpenAI-compatible / Anthropic / Gemini / local Ollama providers, encrypted key storage, connection tests.
- **Knowledge, memory, tools, evaluations, observability, deployments**: supporting admin pages, all backed by real APIs.
- **Honest labelling**: `K35 Simulation Engine` output is always marked SIMULATION and never presented as a real model response, deployment or metric. A live model choice never silently falls back to the simulator.

## Run from source (development)

Requirements: Python 3.11+, Node.js 20+.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# Build the interface once (or use `npm run dev` on port 5174 with the API on 8787)
cd frontend
npm install
npm run build
cd ..

# Start K35 on http://127.0.0.1:8135
.venv\Scripts\python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8135
```

Data defaults to `data\K35.db` inside the repository in development (override with `K35_AGENTS_DATA`). The database is seeded on first start with a demo workspace (`Northstar Labs`, `Aurora Hydration Launch`), agents, tools, knowledge, provider presets and starter workflows.

## Build the Windows installer

Prerequisites (build machine only): the `.venv` with build dependencies, Node.js, and Inno Setup 6.

```powershell
.venv\Scripts\python -m pip install -r packaging\requirements-build.txt
winget install JRSoftware.InnoSetup -e --scope user

powershell -ExecutionPolicy Bypass -File packaging\build_installer.ps1
```

The script runs five steps: icon check/generation (`packaging\make_icon.py`), guide conversion (`packaging\make_guide.py`), frontend build (`npm run build`), PyInstaller (`packaging\k35.spec`), and the Inno Setup compile (`packaging\k35_installer.iss`).

Outputs:

- `build\pyinstaller\dist\K35\K35.exe` plus `_internal\` (the app bundle, about 45 MB)
- `dist-installer\K35-Setup-1.0.0.exe` (the installer to hand to clients)

Options: `-SkipFrontend` reuses the existing `frontend\dist`; `-SkipPyInstaller` reuses the existing app bundle. Both are build artifacts and are git-ignored.

### What K35.exe is

`packaging\launcher.py` is the desktop entry point. It starts the bundled uvicorn/FastAPI app on `127.0.0.1`, opens the default browser and shows a small control window (Open K35, Open data folder, Stop K35). It is single-instance (a second launch just opens the browser), picks the next free port from 8135 if the default is taken, writes logs to `%LOCALAPPDATA%\K35\logs\k35.log`, and exits cleanly when the window closes.

| Option | Effect |
|---|---|
| `--port 9000` | Listen on a specific port |
| `--data-dir "D:\K35Data"` | Custom data folder instead of `%LOCALAPPDATA%\K35\data` |
| `--no-browser` | Do not open the browser |
| `--headless` | No control window (stop with Task Manager) |
| `--version`, `--help` | Show version / options in a small dialog |

### Installer behaviour

- Per-user install (`PrivilegesRequired=lowest`, default `%LOCALAPPDATA%\Programs\K35`), no UAC prompt.
- Start Menu group `K35` (K35, K35 Setup Guide, Uninstall K35); optional desktop icon.
- Uninstall asks whether to delete `%LOCALAPPDATA%\K35` (data and keys); the default is to keep it. Silent uninstall keeps it; `unins000.exe /VERYSILENT /DELETEDATA=1` removes it unattended.
- A running K35 is asked to close gracefully before files are replaced or removed.
- The installer and exe are unsigned; Windows SmartScreen shows "Windows protected your PC" until the binaries are signed with a code-signing certificate.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `K35_AGENTS_DATA` | dev: `data\`; packaged: `%LOCALAPPDATA%\K35\data` | Data folder (SQLite database, `.secret.key`, WAL files) |
| `K35_AGENTS_DB` | `<data>\K35.db` | SQLite file path |
| `K35_AGENTS_SECRET_FILE` | `<data>\.secret.key` | Fernet key file used to encrypt provider API keys |
| `K35_AGENTS_SECRET_KEY` | none | Alternative encryption key (Fernet key or passphrase) |
| `K35_AGENTS_FRONTEND_DIST` | repo `frontend\dist` or bundle | Built SPA folder to serve |

Model providers and keys are configured in the app under **Settings**. Keys are encrypted at rest with Fernet and never returned by the API; backup and restore must include both `K35.db` and `.secret.key`. No keys or data are committed to this repository.

## Project layout

```
backend/app/        FastAPI app: main.py (routes), engine.py (runs), providers.py,
                    simulator.py, roles.py, workflows.py, knowledge.py, tools.py,
                    evaluations.py, seed.py, db.py, security.py, config.py
frontend/src/       React + TypeScript interface (App.tsx, ChatPage.tsx, api.ts, icons.tsx, styles.css)
frontend/dist/      built interface (git-ignored; rebuilt by npm run build)
docs/               K35-Setup-Guide.md and the generated K35-Setup-Guide.html
packaging/          launcher.py, k35.spec, k35_installer.iss, version_info.txt, k35.ico,
                    make_icon.py, make_guide.py, build_installer.ps1, requirements-build.txt
tests/              reserved
data/               local development database (git-ignored)
```

## Known limitations

- The keyless Pollinations classic gateway is rate limited (about one request per 45 seconds per network). It suits short tasks; long multi-step live runs need a provider key or the Simulation Engine.
- Pollinations metered models are labelled metered, disabled by default, and their cost estimator records $0 because pollen credits have no verified USD rate.
- The installer is unsigned (SmartScreen warning on first run).
- The interface loads Manrope and IBM Plex Mono from Google Fonts; offline it falls back to system fonts.
- Single-user local context: there is no login. The Settings "Session / role" selector switches the local demo identity for RBAC preview and is not an authentication boundary.

## Repository

`https://github.com/ZAPISM/K35-pro` (branch `main`)
