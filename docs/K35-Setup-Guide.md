# K35 Setup Guide

This guide covers installing K35, running it the first time, and setting up AI models and API keys.

## 1. Install K35

1. Copy `K35-Setup-1.0.0.exe` to the PC and double-click it.
2. If Windows shows **Windows protected your PC** (the build is not code-signed), click **More info**, then **Run anyway**.
3. Keep the default folder `C:\Users\<you>\AppData\Local\Programs\K35`. No administrator rights are needed.
4. Click **Install**, wait a few seconds, then click **Finish** with **Launch K35** ticked.

The Start Menu now has a **K35** group with **K35**, **K35 Setup Guide** and **Uninstall K35**.

## 2. Start K35

1. Open **K35** from the Start Menu. A small **K35 control window** opens and your browser opens the app.
2. The address is usually `http://127.0.0.1:8135`. If that port is busy, K35 picks the next free one and shows it in the control window.
3. Keep the control window open while you work. Closing it, or clicking **Stop K35**, shuts K35 down.
4. Starting K35 again while it is running just opens the browser to the running copy.

| Control window button | What it does |
|---|---|
| Open K35 | Opens the app in your browser again |
| Open data folder | Opens the folder with your conversations, settings and encrypted keys |
| Stop K35 | Stops K35 and closes the window |

> K35 listens on this PC only (`127.0.0.1`). Other computers cannot reach it and no firewall change is needed.

## 3. First run (no keys needed)

1. The chat opens with the flagship 15-step task and **K35 Simulation Engine** selected.
2. Type an objective, for example `Plan the launch of our hydration product`, and press **Enter**.
3. Watch the agents work in the chat. Outputs marked **SIMULATION** come from the built-in simulator and are not real AI calls.
4. When a run needs your decision, open **Approvals** (or the card in the chat) and choose **Approve and resume run**, **Request changes** or **Reject**.
5. Every run is saved under **Conversations** in the left sidebar. The `...` button on a conversation offers Open, Rename, Run again, Archive, Unarchive and Delete.

## 4. Set up a real AI model

Open **Settings** in the left sidebar. Everything about models is under **Configured providers**.

### 4.1 Try a model without any key

1. Find **Free Nemotron (No Key)**. It is already enabled and has three keyless models.
2. Go to **Chat** and pick a model from the **AI model** dropdown in the composer.
3. Use it for short tasks such as **Quick Research Brief**. The keyless gateway allows about one request every 45 seconds, so a long live run will be slow or fail with `402 FREE_LIMIT`.

### 4.2 Add a key to an existing provider

Use this for **Free Models (Pollinations)**, **OpenAI**, **Anthropic** or any provider already in the list.

1. In **Settings**, find the provider under **Configured providers** and click **Edit**.
2. Paste your API key into the **API key** field. If a key is already stored, leave the field empty to keep it.
3. Check the **Base URL** and change the **Default model** if you want a different model ID.
4. Tick **Provider enabled (used for runs and model routing)**.
5. Click **Save changes**.
6. Click **Test** on the provider row. The popup shows the status and latency.
7. Go to **Chat** and pick the model in the **AI model** dropdown. If it is not listed yet, reload the page with **Ctrl+F5**.

For the **Free Models (Pollinations)** provider, a free key from `enter.pollinations.ai` unlocks the eight free-tier models with higher limits than the anonymous gateway.

### 4.3 Add your own provider (OpenRouter, Groq, Together, and others)

1. In **Settings**, fill in the **Add model provider** card.
2. **Name**: for example `OpenRouter`.
3. **Kind**: `OpenAI-compatible` for most services, `Anthropic` for Claude, `Gemini` for Google, `Ollama (local)` for a local Ollama.
4. **Base URL** and **Default model**: replace the preset with your provider's values, for example `https://openrouter.ai/api/v1` and `openai/gpt-4o-mini`. The Default model you enter appears in the chat dropdown.
5. **API key**: paste your key. It is optional for local servers.
6. Click **Add provider**, click **Test**, and make sure the provider is enabled.
7. Go to **Chat** and choose the model under **Your connected providers**.

### 4.4 Use a local model with Ollama (no key)

1. Install Ollama from `ollama.com` and run `ollama pull qwen2.5:7b` in a terminal.
2. Keep Ollama running. Its address is `http://127.0.0.1:11434`.
3. In **Settings**, click **Edit** on **Local Ollama**, set the Default model to the model you pulled, tick **Provider enabled** and save.
4. Click **Test**, then pick the model in the chat dropdown.

### 4.5 About your keys

- Keys are encrypted before they are saved and are never shown in the browser. The table only says "stored (encrypted)".
- Keys live in your data folder together with `.secret.key`. Treat that folder as private.
- To remove a key, click **Edit**, tick **Remove the stored key**, then **Save changes**.
- Prompts go only to the model provider you selected. K35 has no telemetry.

## 5. Chat basics

- **Task workflow** (left dropdown in the composer): the flagship 15-step plan, **Quick Research Brief**, or **Approval-Gated Outreach**.
- **AI model** (right dropdown): **K35 Simulation Engine**, **Free models**, or **Your connected providers**.
- The tag next to the dropdowns shows **SIMULATED** or **LIVE**. A live run never silently falls back to the simulator; if the provider fails, the step shows the error.
- Use the button at the top left to collapse the sidebar to icons, and click it again to expand.

## 6. Data, backup and uninstall

| Item | Location |
|---|---|
| Data folder | `C:\Users\<you>\AppData\Local\K35\data` |
| Database | `K35.db` and `.secret.key` inside the data folder |
| Logs | `C:\Users\<you>\AppData\Local\K35\logs\k35.log` |

- **Back up:** click **Stop K35**, copy the whole data folder, then start K35 again.
- **Reset:** stop K35, rename the data folder, start K35. A fresh workspace is created.
- **Update:** run the newer `K35-Setup-x.y.z.exe`. Your data folder is kept.
- **Uninstall:** use **Settings > Apps > K35**, or the **Uninstall K35** shortcut. Answer **Yes** to also delete your local data, or **No** to keep it for a reinstall.

## 7. Command line (for IT)

| Option | Effect |
|---|---|
| `K35.exe --port 9000` | Listen on a specific port |
| `K35.exe --data-dir "D:\K35Data"` | Use a custom data folder |
| `K35.exe --no-browser` | Do not open the browser |
| `K35.exe --headless` | Run without the control window |

- Silent install: `K35-Setup-1.0.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`
- Silent uninstall that keeps data: `"%LOCALAPPDATA%\Programs\K35\unins000.exe" /VERYSILENT`
- Silent uninstall that also deletes data and keys: add `/DELETEDATA=1`

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| "Windows protected your PC" | Click **More info**, then **Run anyway** (the build is not code-signed) |
| Browser cannot reach the page | Start K35 from the Start Menu and use **Open K35** in the control window |
| Port 8135 already in use | Nothing to do; K35 picks the next free port and shows it in the control window |
| Live run fails with `402 FREE_LIMIT` | The keyless gateway is rate limited; use Simulation, the short Quick Research Brief task, or add your own key |
| Provider **Test** fails | Check Base URL, Default model and key; check internet, VPN or proxy; for Ollama make sure it is running |
| A model is missing from the dropdown | Enable the provider in **Settings**, then reload the page with **Ctrl+F5** |
| K35 does not start | Read the log at `%LOCALAPPDATA%\K35\logs\k35.log` |

---

Source code and issues: https://github.com/ZAPISM/K35-pro
