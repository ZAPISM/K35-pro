# K35 Setup Guide

K35 is a local-first, human-supervised multi-agent orchestration platform. This guide takes you from the installer to a working first run, then explains how to configure models, API keys and the other settings.

## 1. What you need

- Windows 10 or Windows 11, 64-bit.
- About 100 MB of free disk space (the app is about 45 MB plus your local data).
- A current browser (Edge, Chrome or Firefox).
- No Python, Node.js, database or administrator rights are needed for the default install.
- Internet access is optional. The built-in K35 Simulation Engine works fully offline; live AI models and the web fonts need a connection.

## 2. Install K35

1. Copy `K35-Setup-1.0.0.exe` to the PC and double-click it.
2. If Windows shows **Windows protected your PC** (the build is not code-signed yet), click **More info**, then **Run anyway**.
3. On the install location page keep the default, `C:\Users\<you>\AppData\Local\Programs\K35`. This is a per-user install, so no administrator prompt appears. You can pick another folder if you prefer.
4. Leave **Create a desktop icon** ticked if you want a shortcut on the desktop.
5. Click **Install** and wait a few seconds.
6. On the last page leave **Launch K35** ticked and click **Finish**.

You now have a **K35** group in the Start Menu with three shortcuts: **K35**, **K35 Setup Guide** and **Uninstall K35**.

## 3. Start K35 and find your way around

1. Open **K35** from the Start Menu. After a few seconds the **K35 control window** appears and your browser opens the app.
2. The control window shows the address K35 is using. The default is `http://127.0.0.1:8135`. If that port is already taken by another program, K35 automatically picks the next free port (for example 8136) and shows it here.

| Control window button | What it does |
|---|---|
| Open K35 | Opens the K35 app in your default browser again |
| Open data folder | Opens the folder that holds your conversations, settings and encrypted keys |
| Stop K35 | Shuts the local server down and closes the window |

3. Keep the control window open while you work. Closing the window stops K35 too, so use **Stop K35** or close the window after a run has finished.
4. Only one copy runs at a time. Starting K35 again while it is running simply opens the browser to the running copy.
5. K35 listens on `127.0.0.1` only. Other PCs on your network cannot reach it and you do not need to open a firewall port.

## 4. Your first run (no keys, no setup)

1. The first start opens on **Chat**, with the task selector set to the flagship 15-step workflow and the model selector set to **K35 Simulation Engine**.
2. Type what you want in the message box, for example `Plan the launch of our hydration product`, and press **Enter** (or click the send button).
3. Watch the agents work through the steps in the chat thread. Outputs marked **SIMULATION** are produced by the built-in simulator. They are clearly labelled and are not real AI calls.
4. When a step needs your decision, the run pauses at an approval. Open **Approvals** in the sidebar (or the approval card in the thread) and choose **Approve and resume run**, **Request changes** or **Reject**.
5. Every run is saved under **Conversations** in the left sidebar. Use the `...` button on a conversation to open it, rename it, run it again, archive or unarchive it, or delete it. Archived conversations move to the collapsible **Archived** group.
6. Use the sidebar toggle at the top left to collapse the sidebar to a narrow icon rail, and click it again to expand.

## 5. Choose a task and a model in the composer

The two dropdowns under the message box control what will run.

**Task workflow**

| Task | Size | Good for |
|---|---|---|
| Market Research to Launch Plan | 15 steps, flagship | The full demo: research, strategy, review and launch plan with approvals |
| Quick Research Brief | Short | Fast answers; the best fit for the keyless free models |
| Approval-Gated Outreach | Short | Drafting outreach that stops for human approval before anything is sent |

**AI model**

- **K35 Simulation Engine** is the default. Everything is simulated, nothing leaves your PC, and no key is needed.
- **Free models** are providers of kind "Free models (OpenAI-compatible)" that you have enabled.
- **Your connected providers** are your own OpenAI-compatible, Anthropic, Gemini or Ollama providers.

The small tag next to the selectors shows **SIMULATED** or **LIVE**. LIVE means real requests are sent to the provider you selected. A live run never silently falls back to the simulator: if the provider fails, the step is marked failed with the provider's error message.

> Note: the keyless free gateway allows roughly one request every 45 seconds per network. A 15-step run makes many requests in a row, so use the Simulation Engine or a provider with your own key for the flagship workflow, and use the keyless models for the short Quick Research Brief task.

## 6. Configure models and API keys (Settings, Providers)

Open **Settings** in the sidebar. The **Configured providers** card lists every model provider.

### 6.1 What is preconfigured on a fresh install

| Provider | Kind | Key | Default state |
|---|---|---|---|
| Free Nemotron (No Key) | Free models (OpenAI-compatible) | Not required | Enabled. Three keyless models: Nemotron 3.5 Lightning (openai-fast), OVH Reasoning, GPT-OSS |
| Free Models (Pollinations) | Free models (OpenAI-compatible) | Free Pollinations key recommended | Enabled. Eight free-tier models (Nemotron 3.5 Lightning and Ultra, GLM 5.3 and Flash, Llama 3.3 70B, Kimi K3 and K2.6, Laguna XS) |
| Pollinations Metered Models (key) | OpenAI-compatible | Paid Pollinations key with credits | Disabled. Only use these if you have pollen credits; they are metered, not free |
| OpenAI (configure) | OpenAI-compatible | Your OpenAI key | Disabled |
| Anthropic (configure) | Anthropic | Your Anthropic key | Disabled |
| Local Ollama | Ollama | Not required (runs on your PC) | Disabled until Ollama is running |
| K35 Simulation Engine | Simulator | Not required | Enabled |

### 6.2 Add a key to a provider you already have

1. Go to **Settings** and find the provider in **Configured providers**.
2. Click **Edit** on that row.
3. Paste your key into the **API key** field. The field is a password field. When a key is already stored it shows "Key stored encrypted - leave blank to keep it", so leaving it empty keeps the existing key.
4. Check the **Base URL** and **Default model**. Change the default model to any model ID your account can use.
5. Tick **Provider enabled (used for runs and model routing)** and click **Save changes**.
6. Click **Test** on the row. A popup shows the status and latency. A working provider reports a connected or ok status.
7. Go back to **Chat** and pick the provider's model from the **AI model** dropdown at the bottom of the composer. If the dropdown does not show it yet, reload the page.

### 6.3 Add your own provider (OpenAI, OpenRouter, Groq, Together, LM Studio and others)

1. In **Settings**, use the **Add model provider** card.
2. **Name**: anything you recognise, for example `OpenRouter`.
3. **Kind**: choose the protocol your provider speaks. The Base URL and Default model auto-fill from a sensible preset.
   - `OpenAI-compatible` for OpenAI, OpenRouter, Groq, Together, LM Studio, vLLM and most others.
   - `Anthropic` for Claude.
   - `Gemini` for Google Gemini.
   - `Ollama (local)` for a local Ollama server. The default Base URL is `http://127.0.0.1:11434`.
   - `Free models (OpenAI-compatible)` for free-tier OpenAI-compatible endpoints.
4. **Base URL** and **Default model**: replace the preset with your provider's values. For example OpenRouter uses `https://openrouter.ai/api/v1` and a model ID such as `openai/gpt-4o-mini`. The Default model you enter is the one that appears in the composer's AI model dropdown.
5. **API key**: paste it here. It is optional for local servers such as Ollama or LM Studio that do not check a key.
6. Click **Add provider**.
7. Click **Test**, then enable the provider with **Enable** if it is not already enabled.
8. Open **Chat** and select the new model under **Your connected providers**.

### 6.4 Free and local options

- **No key at all:** keep **Free Nemotron (No Key)** enabled and choose one of its three models. It is genuinely keyless but slow (about one request per 45 seconds). Short tasks only.
- **Free Pollinations key:** create a free key at `enter.pollinations.ai` and paste it into **Free Models (Pollinations)** (click **Edit**). This unlocks the eight free-tier models with a higher limit than the anonymous gateway.
- **Fully local with Ollama:** install Ollama from `ollama.com`, then run `ollama pull qwen2.5:7b` (or any model you like) in a terminal. Keep Ollama running. In K35 open **Settings**, click **Edit** on **Local Ollama**, make sure the Base URL is `http://127.0.0.1:11434`, set the Default model to the model you pulled, tick **Provider enabled** and save. Click **Test**, then pick the model in the composer. No key and no cloud calls.
- **Metered models:** the **Pollinations Metered Models (key)** provider lists paid models. They need a Pollinations key with pollen credits and are disabled by default. They are metered, not free.

### 6.5 Where keys are stored and how to remove one

- Keys are encrypted before they are written to your local database and are never returned to the browser. The Settings table only shows "stored (encrypted)".
- The encryption key lives next to the database in your data folder (`.secret.key`). Treat the whole data folder as sensitive.
- K35 sends a key only to the Base URL configured for that provider. Your prompts are sent only to the model provider you selected.
- To remove a key, click **Edit**, tick **Remove the stored key**, then **Save changes**.
- Keys are stored per workspace in the local database. Deleting the data folder removes them all.

## 7. Settings and sidebar pages

| Page | What it is for |
|---|---|
| Chat (logo / New conversation) | Start runs, follow agent steps, approve or reject, read deliverables |
| Overview | Workspace snapshot: runs, agent health and recent activity |
| Agent Teams | Create and edit teams of agents |
| Workflow Builder | Build and edit the node graph, steps and approval gates |
| Runs and Tasks | History of every run, step status, checkpoints, retries and cancellation |
| Approvals | The approval queue. Runs waiting for a human appear here |
| Knowledge and Memory | Index documents, search them and manage memory entries |
| Tools and Integrations | Registered tools, their permissions and execution history |
| Evaluations | Test suites and scores for agent output quality |
| Observability | Events, logs and audit trail |
| Deployments | Workflow deployments and rollback |
| Settings | Identity context, model providers, API keys and runtime info |

On **Settings** you will also find:

- **Session / role (local demo)**: switch the acting user to preview what an admin, operator or viewer can do. There are no passwords; this is a local single-user context.
- **Runtime** box: K35 version, operating system, Python version and logical CPU count.

## 8. Data folder, backup, reset and uninstall

| Item | Location |
|---|---|
| Data folder (default) | `C:\Users\<you>\AppData\Local\K35\data` |
| Database | `K35.db` inside the data folder (SQLite; conversations, runs, approvals, settings, encrypted keys) |
| Encryption key | `.secret.key` inside the data folder. Keep it with the database |
| Logs | `C:\Users\<you>\AppData\Local\K35\logs\k35.log` |

- **Back up:** click **Stop K35**, copy the whole data folder somewhere safe, then start K35 again. Back up `.secret.key` together with `K35.db`, otherwise stored provider keys cannot be decrypted.
- **Restore or move to a new PC:** stop K35, replace the data folder with your backup, start K35.
- **Store data elsewhere:** create a shortcut to `K35.exe` and add `--data-dir "D:\K35Data"` to the shortcut Target, or launch `K35.exe --data-dir "D:\K35Data"` from a command line.
- **Reset to a fresh workspace:** stop K35, rename the data folder (for example to `data-old`), then start K35. A new seeded workspace is created. Delete `data-old` when you are sure you no longer need it.
- **Update to a newer version:** run the newer `K35-Setup-x.y.z.exe`. It replaces the program files and leaves your data folder untouched.
- **Uninstall:** use **Settings > Apps > K35 > Uninstall**, or the **Uninstall K35** shortcut in the Start Menu. The uninstaller asks whether to delete your local K35 data. Answer **No** to keep conversations and keys for a later reinstall, or **Yes** to remove everything.
- **Unattended uninstall that also wipes data (IT):** run `"C:\Users\<you>\AppData\Local\Programs\K35\unins000.exe" /VERYSILENT /DELETEDATA=1`. Without `/DELETEDATA=1`, a silent uninstall keeps the data folder. This permanently deletes conversations and saved API keys.

## 9. Command line options (for IT and scripted installs)

The installer accepts the standard Inno Setup switches, for example a silent per-user install:

```
K35-Setup-1.0.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
```

`K35.exe` accepts:

| Option | Effect |
|---|---|
| `--port 9000` | Listen on a specific port instead of the first free port from 8135 |
| `--data-dir "D:\K35Data"` | Use a custom data folder instead of `%LOCALAPPDATA%\K35\data` |
| `--no-browser` | Do not open the browser automatically |
| `--headless` | Run without the control window. Stop it with Task Manager or `taskkill /IM K35.exe` |
| `--version` | Show the version in a small dialog |
| `--help` | Show the options in a small dialog |

If K35 is already running, starting `K35.exe` again just opens the browser to the running copy. The current port, process ID and data folder are recorded in `%LOCALAPPDATA%\K35\runtime.json` while K35 is running.

## 10. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| "Windows protected your PC" when starting the installer or K35 | The build is not code-signed | Click **More info**, then **Run anyway**. For wide distribution, sign the installer with a code-signing certificate |
| Browser shows "can't reach this page" | K35 was stopped, or an old tab points at a previous port | Start K35 from the Start Menu and use **Open K35** in the control window. Check the address shown there |
| The browser did not open | Default browser is missing or blocked | Click **Open K35** in the control window, or copy the address into a browser manually |
| Port 8135 is in use | Another program (or a development server) owns the port | Nothing to do: K35 picks the next free port and shows it in the control window |
| A live run fails with `HTTP 402 FREE_LIMIT` or `1 reply every 45 seconds` | The keyless anonymous gateway is rate limited | Use **K35 Simulation Engine**, use the short **Quick Research Brief** task, or add your own key (free Pollinations key, OpenRouter, OpenAI and so on) |
| **Test** on a provider fails | Wrong Base URL, model ID or key, no internet, or a corporate proxy/VPN blocks the provider | Check the Base URL and Default model against the provider's documentation, paste the key again, and retry. Local Ollama needs the Ollama app running |
| A model does not appear in the composer dropdown | The provider is disabled, or the page was open before the change | Enable the provider in **Settings**, then reload the page |
| Blank page or stale interface after an update | Browser cache | Press **Ctrl+F5** to hard refresh |
| Antivirus flags `K35.exe` | Unsigned PyInstaller executables are sometimes flagged heuristically | Allow it in your antivirus, or use a code-signed build. The source code is in the repository for inspection |
| K35 does not start at all | Check the log | Open `%LOCALAPPDATA%\K35\logs\k35.log`; the last lines describe the failure |

## 11. Privacy and security notes

- K35 runs entirely on your PC and stores everything in the local data folder. It does not create accounts and sends no telemetry.
- Network requests happen only when you choose a live model (prompts go to that provider), when you use a tool that fetches a URL, and when the interface loads its web fonts from Google Fonts. Offline, the interface falls back to system fonts.
- All agent runs are labelled in the interface. Simulated output is always marked SIMULATION and is never presented as a real model response, deployment or metric.
- The installer and executable are currently unsigned. Until they are code-signed, Windows SmartScreen shows a warning on first run.

---

Repository, source code and issue tracker: `https://github.com/ZAPISM/K35-pro`
