# K35

K35 is a local-first, human-supervised AI agent orchestration platform. You chat with a team of AI agents, they work through a workflow step by step, and nothing important happens without your approval. It runs entirely on your own PC.

## Install (Windows 10/11, 64-bit)

1. Get `K35-Setup-1.0.0.exe` or `K35-Setup-1.0.0.msi` from `dist-installer\`
   (attach them to a GitHub Release, or build them with the steps below).
2. Double-click it. If Windows SmartScreen warns (the build is unsigned), click **More info**, then **Run anyway**.
3. Keep the default folder and click **Install**, then **Finish**.
4. With the **`.exe`** installer, K35 launches and opens in your browser automatically.
   With the **`.msi`** installer, open **K35** from the Start Menu after setup finishes.
   The Start Menu has **K35**, **K35 Setup Guide** and **Uninstall K35**.

No Python, Node.js, database or admin rights are needed. It works offline in Simulation mode.

## Quick start

1. Open **K35**. The chat starts on **K35 Simulation Engine**, so you can run a workflow immediately without any key.
2. Type what you want and press **Enter**. Approvals pause the run until you approve, request changes or reject.
3. To use a real AI model, open **Settings**, add a key or enable a provider, then pick the model in the chat composer. **Free Nemotron (No Key)** works with no key at all (about one request every 45 seconds, best for short tasks).

Full instructions: [docs/K35-Setup-Guide.md](docs/K35-Setup-Guide.md) (also installed with the app).

## What is inside

- Chat-first workspace with conversations, approvals, deliverables and run history
- Agents, teams, visual workflow builder, knowledge, tools, evaluations, observability, deployments
- Keyless, free-tier and bring-your-own-key model providers, with clear SIMULATED / LIVE labels
- Everything stored locally in `%LOCALAPPDATA%\K35\data` (database and encrypted keys)

## Run from source

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
cd frontend; npm install; npm run build; cd ..
.venv\Scripts\python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8135
```

Open http://127.0.0.1:8135. Development data lives in `data\K35.db`.

## Build the Windows installers

Needs the `.venv311` with `packaging\requirements-build.txt`, Node.js and Inno Setup 6.
Python 3.11 is required because `cryptography` on Python 3.15 needs `python3t.dll`
which no longer exists.

```powershell
# Python 3.11 venv (one-time setup)
C:\Path\To\Python311\python.exe -m venv .venv311
.venv311\Scripts\python -m pip install -r packaging\requirements-build.txt

# Build K35.exe + Inno Setup installer (.exe)
winget install JRSoftware.InnoSetup -e --scope user
powershell -ExecutionPolicy Bypass -File packaging\build_installer.ps1

# Build MSI installer (WiX Toolset 3.x required)
powershell -ExecutionPolicy Bypass -File packaging\build_msi.ps1
```

Output: `dist-installer\K35-Setup-1.0.0.exe` and `dist-installer\K35-Setup-1.0.0.msi`.
`build\` and `dist-installer\` are not committed.

## Notes

- Simulation output is always labelled and never presented as a real model response.
- The keyless free gateway is rate limited; use the short task or add a key for long workflows.
- There is no login. It is a single-user local app; do not expose it to a network.

Repo: https://github.com/ZAPISM/K35-pro
