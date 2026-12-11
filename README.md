# Workspace Chat Companion

[![CI](https://github.com/yashkumarvaibhav/GWiz/actions/workflows/ci.yml/badge.svg)](https://github.com/yashkumarvaibhav/GWiz/actions/workflows/ci.yml)

> A reviewable, human-in-the-loop assistant for Google Workspace. Reads natural-language requests, explains what it understood, prepares the next action — and only acts after you approve.

Built at [IIIT Delhi](https://www.iiitd.ac.in/) Research Platform. Combines a per-user OAuth chat companion (rich Gmail / Calendar / Drive panels, multi-session chat) with a planner-agent (intent extraction, scheduling, document summarisation, NASA-TLX research instrument, telemetry).

---

## Table of contents

1. [What you get](#what-you-get)
2. [Architecture at a glance](#architecture-at-a-glance)
3. [Prerequisites](#prerequisites)
4. [Quick start (TL;DR)](#quick-start-tldr)
5. [Detailed setup](#detailed-setup)
    - [Linux](#linux)
    - [macOS](#macos)
    - [Windows](#windows)
6. [Google Cloud Console setup](#google-cloud-console-setup)
7. [`.env` configuration](#env-configuration)
8. [Running the app](#running-the-app)
9. [Public-tunnel access (cloudflared / ngrok)](#public-tunnel-access-cloudflared--ngrok)
10. [Docker](#docker)
11. [Folder structure](#folder-structure)
12. [API surface](#api-surface)
13. [Development](#development)
14. [Troubleshooting](#troubleshooting)
15. [Contributing](#contributing)

---

## What you get

**Chat companion surface** (per-user OAuth, multi-session):
- 30+ panel routes covering Gmail threads, Calendar events, Drive files, plus generic panels for Docs, Sheets, Slides, People, Classroom, Chat, and Tasks
- Multi-session chat with confirmation flow for mutations (`approve` / `edit` / `cancel`)
- LLM-writable memory + structured preferences, scoped per user
- Voice dictation, markdown rendering, settings UI
- Demo-mode toggle (`WORKSPACE_DEMO_MODE`) that swaps live Workspace data for canned demo data with a loud banner

**Agent / planner surface** (research/study workflow):
- `POST /parse` — extract a structured intent from natural language (OpenAI → Gemini → regex fallback)
- `POST /plan` — turn an intent into a reviewable action plan
- `POST /agent/respond` — full agent loop: parse → plan → LangChain executor → draft reply / summary
- `POST /agent/execute` — execute an approved suggestion
- `POST /agent/transcribe` — Whisper audio transcription
- `POST /agent/review` — log a review decision (`approved` / `regenerate` / `rejected`)
- `POST /documents/summarize` — LLM document summary with first-sentences fallback
- `GET /agent/langchain` — capability/availability report

**Research & ops surface:**
- `POST /evaluation/feedback`, `/evaluation/summary`, `/evaluation/session-metrics`
- `POST /evaluation/nasa-tlx`, `/evaluation/nasa-tlx/summary` — NASA-TLX 6-axis workload ratings (0–100), aggregates including mean-of-six
- `GET /telemetry`, `/telemetry/summary`, `/telemetry/tasks` — event log + per-task aggregates
- `GET /system/status` — config flags, LangChain availability, `gws` CLI availability

**74 routes total.** See [API surface](#api-surface) below for the full inventory.

## Architecture at a glance

```
                ┌─────────────────────────────────────────┐
                │  React + Vite frontend (port 5173)      │
                │  - Multi-session chat                   │
                │  - Gmail/Calendar/Drive panels          │
                │  - Settings (preferences + memory)      │
                │  - Voice dictation                      │
                └──────────────┬──────────────────────────┘
                               │  Vite proxies /auth, /sessions, /panels,
                               │  /system, /telemetry, /evaluation, /agent,
                               │  /parse, /plan, /documents, /inbox, /memory,
                               │  /preferences, /confirmations
                               ▼
┌──────────────────────────────────────────────────────────────────┐
│  FastAPI backend  (uvicorn backend.main:app, port 8000)          │
│  ┌──────────┐  ┌────────────┐  ┌─────────────┐  ┌─────────────┐  │
│  │   api/   │  │  config/   │  │   core/     │  │   llm/      │  │
│  │ (routes) │  │ + env_loader│ │ chat_engine │  │ providers   │  │
│  │          │  │            │  │ agent_ctrl  │  │ openai_*    │  │
│  │          │  │            │  │ telemetry   │  │ gemini      │  │
│  │          │  │            │  │ evaluation  │  │             │  │
│  │          │  │            │  │ planner     │  │             │  │
│  │          │  │            │  │ scheduler   │  │             │  │
│  │          │  │            │  │ +adapters   │  │             │  │
│  │          │  │            │  └─────────────┘  └─────────────┘  │
│  │          │  │            │  ┌─────────────┐  ┌─────────────┐  │
│  │          │  │            │  │ services/   │  │ persistence/│  │
│  │          │  │            │  │ gws,gmail   │  │ db (SQLite) │  │
│  │          │  │            │  │ calendar,   │  │ crypto, ids │  │
│  │          │  │            │  │ whisper,    │  │             │  │
│  │          │  │            │  │ docs,oauth  │  │             │  │
│  │          │  │            │  └─────────────┘  └─────────────┘  │
│  │          │  │            │  ┌─────────────┐  ┌─────────────┐  │
│  │          │  │            │  │ langchain/  │  │ models/     │  │
│  │          │  │            │  │ agent+tools │  │ schemas     │  │
│  │          │  │            │  │ +executor   │  │ +dataclasses│  │
│  │          │  │            │  └─────────────┘  └─────────────┘  │
└──────────────────────────────────────────────────────────────────┘
                               │
                               │  shells out via subprocess
                               ▼
                       ┌──────────────┐
                       │  gws CLI     │  ← Google Workspace CLI
                       │  (external)  │     (gmail/calendar/drive/docs/…)
                       └──────────────┘
                               │
                               ▼
                       ┌──────────────┐
                       │ Google APIs  │
                       └──────────────┘
```

**Data store:** single SQLite file at `data/workspace-chat.db` (auto-created). Tables for users, sessions, messages, confirmations, tool_calls, memory, preferences, telemetry_events, evaluation_feedback, nasa_tlx_ratings.

---

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| **Python** | 3.11+ | Backend (FastAPI + pydantic-settings + uvicorn) |
| **Node.js** | 20+ | Frontend (Vite + React + TypeScript) |
| **npm** | 9+ (bundled with Node) | Frontend deps |
| **`gws` CLI** | latest | Google Workspace command-line interface used by the chat engine |
| **Git** | any recent | Cloning + branching |
| Docker (optional) | 24+ | Containerised run (single image) |
| `cloudflared` or `ngrok` (optional) | any | Mobile / external testing via public tunnel |

API keys you'll need:
- **Google OAuth client** (client ID + secret) — required for sign-in
- **Gemini API key** (free tier at [Google AI Studio](https://aistudio.google.com/apikey)) — used by chat engine
- **OpenAI API key** (optional) — better intent extraction, document summaries, Whisper transcription
- **LangSmith** (optional) — observability for LangChain agent traces

---

## Quick start (TL;DR)

For a developer who already has Python 3.11, Node 20, and `gws` on PATH:

```bash
git clone https://github.com/vvtrip/hai-workspace-assistant.git
cd hai-workspace-assistant

# Backend deps
python3.11 -m venv .venv && . .venv/bin/activate
pip install -e .[dev]

# Frontend deps
( cd frontend && npm install )

# Environment
cp .env.example .env
# → edit .env: paste GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, APP_TOKEN_KEY,
#   APP_SESSION_SECRET, GEMINI_API_KEY (see "Configuration" below)

# Run both servers
bash scripts/run.sh

# Open http://localhost:5173
```

For Windows use `scripts\start.cmd` instead of `run.sh` — see [Windows](#windows) below.

---

## Detailed setup

### Linux

Tested on Ubuntu 22.04 / Debian 12. Adapt as needed for other distros.

<details open><summary><b>1. System packages</b></summary>

```bash
sudo apt update
sudo apt install -y python3.11 python3.11-venv python3.11-dev \
                    build-essential git curl
```

Node.js 20 (via NodeSource):

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo bash -
sudo apt install -y nodejs
node --version  # → v20.x.x
npm --version
```

</details>

<details open><summary><b>2. Install <code>gws</code> CLI</b></summary>

The Google Workspace CLI. Install however your team distributes it (npm package, cargo build from source, prebuilt binary). On the project's host the canonical path was `~/.cargo/bin/gws` (cargo-installed Rust binary). After installation, confirm:

```bash
gws --help
which gws  # remember this path; you may set GWS_BIN_PATH if not on PATH
```

If `gws` isn't on `PATH` but is at a known location, set `GWS_BIN_PATH=/absolute/path/to/gws` in `.env`.

</details>

<details open><summary><b>3. Clone + install</b></summary>

```bash
git clone https://github.com/vvtrip/hai-workspace-assistant.git
cd hai-workspace-assistant

python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .[dev]

cd frontend && npm install && cd ..
```

</details>

<details open><summary><b>4. Configure <code>.env</code></b></summary>

```bash
cp .env.example .env
# Edit .env. See "Configuration" section below for what every variable means.
```

</details>

<details open><summary><b>5. Run</b></summary>

```bash
bash scripts/run.sh
```

The script starts both servers, exports the backend origin for Vite's proxy, and shuts both down on Ctrl-C.

Or run them separately in two terminals:

```bash
# terminal 1
. .venv/bin/activate
uvicorn backend.main:app --reload --port 8000

# terminal 2
cd frontend
npm run dev -- --port 5173
```

Open http://localhost:5173. Sign in with Google.

</details>

### macOS

Tested on macOS 14 / Apple Silicon. Adapt for Intel as needed.

<details open><summary><b>1. System packages via Homebrew</b></summary>

```bash
# Install Homebrew if needed: https://brew.sh
brew install python@3.11 node@20 git
```

If `python3.11` isn't on PATH after `brew install`, add it:

```bash
echo 'export PATH="/opt/homebrew/opt/python@3.11/bin:$PATH"' >> ~/.zshrc
echo 'export PATH="/opt/homebrew/opt/node@20/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
```

</details>

<details open><summary><b>2. Install <code>gws</code> CLI</b></summary>

```bash
# example: cargo route (requires Rust toolchain via `brew install rust`)
# Or however your team builds the CLI binary.
gws --help
```

</details>

<details open><summary><b>3. Clone + install</b></summary>

```bash
git clone https://github.com/vvtrip/hai-workspace-assistant.git
cd hai-workspace-assistant

python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .[dev]

cd frontend && npm install && cd ..
```

</details>

<details open><summary><b>4. Configure <code>.env</code></b></summary>

```bash
cp .env.example .env
# Edit .env — see "Configuration" below.
```

</details>

<details open><summary><b>5. Run</b></summary>

```bash
bash scripts/run.sh
```

Open http://localhost:5173.

</details>

### Windows

Tested on Windows 11 + PowerShell 7. Uses `cmd.exe` for the launcher scripts to keep parity with what's already shipped (`scripts\start.cmd`, `scripts\stop.cmd`).

> **WSL note:** if you have WSL2, the Linux instructions above work inside it and are honestly the smoother path. The native-Windows steps here are for teammates who can't use WSL.

<details open><summary><b>1. Prerequisites</b></summary>

Install in this order:

1. **Python 3.11** — from [python.org](https://www.python.org/downloads/) or `winget install Python.Python.3.11`. ✅ Tick "Add Python to PATH" during install.
2. **Node.js 20 LTS** — from [nodejs.org](https://nodejs.org/) or `winget install OpenJS.NodeJS.LTS`.
3. **Git for Windows** — `winget install Git.Git`.
4. **`gws` CLI** — install per your team's distribution. Confirm with:

```cmd
gws --help
```

If `gws` isn't on PATH, set `GWS_BIN_PATH` in `.env` to the full path including the `.exe`.

</details>

<details open><summary><b>2. Clone + install</b></summary>

Open PowerShell or `cmd` and run:

```cmd
git clone https://github.com/vvtrip/hai-workspace-assistant.git
cd hai-workspace-assistant

py -3.11 -m venv .venv311
.venv311\Scripts\activate
python -m pip install --upgrade pip
pip install -e .[dev]
```

> The Windows launcher (`scripts\start.cmd`) expects the venv at `.venv311\` exactly. Stick with that name.

Frontend:

```cmd
cd frontend
npm install
cd ..
```

</details>

<details open><summary><b>3. Configure <code>.env</code></b></summary>

```cmd
copy .env.example .env
notepad .env
```

Fill in the values per [Configuration](#env-configuration) below.

</details>

<details open><summary><b>4. Run</b></summary>

Start both servers in background (writes to `logs\backend.log` and `logs\frontend.log`):

```cmd
scripts\start.cmd
```

You'll see:

```
Backend and frontend started (logs: <repo>\logs)
Backend URL: http://127.0.0.1:8000
Frontend URL: http://localhost:5173
```

Stop:

```cmd
scripts\stop.cmd
```

Tail logs:

```cmd
type logs\backend.log
type logs\frontend.log
```

Open http://localhost:5173 in your browser.

</details>

<details><summary><b>Optional: hidden/persistent background mode</b></summary>

`start.cmd` uses `start /b` so processes stay attached to the launching console — closing that console kills both servers. For fully detached processes, run each command separately under PowerShell's `Start-Process -WindowStyle Hidden`:

```powershell
Start-Process -WindowStyle Hidden -FilePath ".venv311\Scripts\python.exe" `
              -ArgumentList "-m","uvicorn","backend.main:app","--reload","--port","8000" `
              -RedirectStandardOutput "logs\backend.log" `
              -RedirectStandardError  "logs\backend.err"

Start-Process -WindowStyle Hidden -WorkingDirectory "frontend" -FilePath "npm" `
              -ArgumentList "run","dev","--","--port","5173" `
              -RedirectStandardOutput "..\logs\frontend.log" `
              -RedirectStandardError  "..\logs\frontend.err"
```

Stop later by PID or port:

```cmd
netstat -ano | find ":8000"
taskkill /PID <pid> /F
```

</details>

---

## Google Cloud Console setup

You need an OAuth client. Skip this if a teammate already shared `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` with you (they're per-app, not per-user — same values for everyone on the team).

<details open><summary><b>1. Create / open the project</b></summary>

1. Open https://console.cloud.google.com/
2. Pick or create the project (the team's project is `hai-workspace-assistant`).

</details>

<details open><summary><b>2. Enable required APIs</b></summary>

Under **APIs & Services → Library**, enable each of:

- Gmail API
- Google Calendar API
- Google Drive API
- Google Docs API
- Google Sheets API
- Google Slides API
- Google Tasks API
- People API
- Google Chat API
- Google Classroom API
- Admin SDK API (if using directory scopes)

</details>

<details open><summary><b>3. Configure OAuth consent screen</b></summary>

1. **OAuth consent screen** → External (or Internal if your org uses Workspace).
2. Add app name, support email, developer contact.
3. **Scopes** → click *Add or Remove Scopes* → paste each scope from the [list below](#oauth-scopes-the-app-requests). Sensitive and restricted scopes will be flagged — keep them all.
4. **Test users** → add every Google account that will sign in (yours, your partner's, any teammates).

</details>

<details open><summary><b>4. Create OAuth client credentials</b></summary>

1. **Credentials** → *Create credentials* → **OAuth client ID** → Web application.
2. Authorised JavaScript origins:
    ```
    http://localhost:5173
    http://localhost:8000
    ```
   Add your tunnel URL if you use one (e.g. `https://<sub>.trycloudflare.com`).
3. Authorised redirect URIs:
    ```
    http://localhost:8000/auth/google/callback
    ```
   Add the tunnel equivalent (`https://<sub>.trycloudflare.com/auth/google/callback`) if you're testing remotely.
4. Copy the **Client ID** and **Client secret** into your `.env` as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

</details>

<details open><summary><b>5. Grant IAM (only for shared projects)</b></summary>

If you see *"Caller does not have required permission to use project hai-workspace-assistant"* in the UI, the GCP project owner needs to grant you the **Service Usage Consumer** role:

1. Open https://console.cloud.google.com/iam-admin/iam?project=hai-workspace-assistant
2. *Grant access* → add the user's email → role **Service Usage Consumer**.
3. Wait 1–2 min for propagation. Refresh.

</details>

### OAuth scopes the app requests

The full bundle (canonical source: `WORKSPACE_CLI_SCOPE_BUNDLE` in [backend/config/config.py](backend/config/config.py)). Paste these into your OAuth consent screen.

<details><summary><b>Click to expand the 56-scope list</b></summary>

```
openid
email
profile
https://mail.google.com/
https://www.googleapis.com/auth/calendar
https://www.googleapis.com/auth/drive
https://www.googleapis.com/auth/documents
https://www.googleapis.com/auth/spreadsheets
https://www.googleapis.com/auth/presentations
https://www.googleapis.com/auth/tasks
https://www.googleapis.com/auth/contacts
https://www.googleapis.com/auth/contacts.other.readonly
https://www.googleapis.com/auth/directory.readonly
https://www.googleapis.com/auth/forms.body
https://www.googleapis.com/auth/forms.responses.readonly
https://www.googleapis.com/auth/chat.spaces
https://www.googleapis.com/auth/chat.memberships
https://www.googleapis.com/auth/chat.messages
https://www.googleapis.com/auth/chat.messages.create
https://www.googleapis.com/auth/chat.messages.reactions
https://www.googleapis.com/auth/chat.users.readstate
https://www.googleapis.com/auth/chat.users.sections
https://www.googleapis.com/auth/chat.users.spacesettings
https://www.googleapis.com/auth/chat.customemojis
https://www.googleapis.com/auth/chat.delete
https://www.googleapis.com/auth/chat.import
https://www.googleapis.com/auth/classroom.announcements
https://www.googleapis.com/auth/classroom.courses
https://www.googleapis.com/auth/classroom.courseworkmaterials
https://www.googleapis.com/auth/classroom.coursework.me
https://www.googleapis.com/auth/classroom.coursework.students
https://www.googleapis.com/auth/classroom.guardianlinks.students
https://www.googleapis.com/auth/classroom.profile.emails
https://www.googleapis.com/auth/classroom.profile.photos
https://www.googleapis.com/auth/classroom.push-notifications
https://www.googleapis.com/auth/classroom.rosters
https://www.googleapis.com/auth/classroom.student-submissions.me.readonly
https://www.googleapis.com/auth/classroom.student-submissions.students.readonly
https://www.googleapis.com/auth/classroom.topics
https://www.googleapis.com/auth/admin.chrome.printers
https://www.googleapis.com/auth/admin.directory.customer
https://www.googleapis.com/auth/admin.directory.device.chromeos
https://www.googleapis.com/auth/admin.directory.device.mobile
https://www.googleapis.com/auth/admin.directory.device.mobile.action
https://www.googleapis.com/auth/admin.directory.domain
https://www.googleapis.com/auth/admin.directory.group
https://www.googleapis.com/auth/admin.directory.group.member
https://www.googleapis.com/auth/admin.directory.orgunit
https://www.googleapis.com/auth/admin.directory.resource.calendar
https://www.googleapis.com/auth/admin.directory.rolemanagement
https://www.googleapis.com/auth/admin.directory.user
https://www.googleapis.com/auth/admin.directory.user.alias
https://www.googleapis.com/auth/admin.directory.user.security
https://www.googleapis.com/auth/admin.directory.userschema
```

</details>

> Some scopes (Gmail full access, Chat import, Admin Directory) are flagged "restricted" by Google. For testing-mode OAuth clients, you can omit them and the app still works for the common chat / Gmail / Calendar flows.

---

## `.env` configuration

Copy `.env.example` to `.env` and fill in. **Required** fields are marked.

| Variable | Required | Description |
|---|---|---|
| `GOOGLE_CLIENT_ID` | ✅ | OAuth client ID from Google Cloud Console |
| `GOOGLE_CLIENT_SECRET` | ✅ | OAuth client secret |
| `APP_TOKEN_KEY` | ✅ | Base64-encoded 32-byte key for AES-256-GCM token encryption. Generate with `python -c "import base64,os; print(base64.b64encode(os.urandom(32)).decode())"` |
| `APP_SESSION_SECRET` | ✅ | Long random string for signed session cookies. Generate with `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `GEMINI_API_KEY` | recommended | From [Google AI Studio](https://aistudio.google.com/apikey). Free tier covers normal use. |
| `OPENAI_API_KEY` | optional | Enables OpenAI structured-output intent extraction, document summaries, Whisper |
| `OPENAI_INTENT_MODEL` | optional | Defaults to `gpt-4o-mini` |
| `VERTEX_API_KEY` | optional | Vertex AI express-mode key (AQ.*). When set, a Vertex-backed Gemini provider is placed first in the chain. |
| `GEMINI_MODEL` | optional | Defaults to `gemini-3.5-flash` |
| `OPENROUTER_API_KEY` | optional | Alternative LLM provider |
| `OPENROUTER_MODEL` | optional | e.g. `openai/gpt-4o-mini` |
| `GROQ_API_KEY` | optional | Alternative LLM provider (very fast) |
| `GROQ_MODEL` | optional | e.g. `llama-3.3-70b-versatile` |
| `GWS_BIN_PATH` | only if not on PATH | Absolute path to the `gws` CLI binary |
| `APP_BASE_URL` | optional | Defaults to `http://localhost:8000` |
| `FRONTEND_BASE_URL` | optional | Defaults to `http://localhost:5173` |
| `CORS_ORIGINS` | optional | Comma-separated. Defaults to `http://localhost:5173`. Add tunnel URLs here. |
| `APP_ENV` | optional | `development` (default) or `production` |
| `WORKSPACE_DEMO_MODE` | optional | Set to `true` to return canned demo data for a small set of operations (used for screenshots/recordings). A loud yellow banner shows in the UI when on. |

### LangSmith observability (Phase 7)

Tracing of chat turns is **off by default** and never affects the chat path when disabled. Set both `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` to enable. The integration emits one outer span per chat turn, with nested child spans for each `gws_exec` / `remember` tool call. When the LangGraph planner ships (M3), planner nodes will appear as additional nested spans under the same turn.

| Variable | Required | Description |
|---|---|---|
| `LANGSMITH_TRACING` | optional | Set to `true` to enable LangSmith tracing. Requires `LANGSMITH_API_KEY`. |
| `LANGSMITH_API_KEY` | optional | LangSmith API key. |
| `LANGSMITH_PROJECT` | optional | Project name for trace organization. Defaults to `workspace-chat`. |
| `LANGSMITH_WORKSPACE_ID` | optional | LangSmith workspace ID; only needed for multi-workspace accounts. |
| `LANGSMITH_ENDPOINT` | optional | Custom LangSmith endpoint; only needed for self-hosted deployments. |
| `LANGCHAIN_TRACING_V2`, `LANGCHAIN_API_KEY`, `LANGCHAIN_PROJECT` | optional | Legacy aliases; kept for backward compatibility. Prefer the `LANGSMITH_*` names. |
| `TRACE_CONTENT` | optional | `full` \| `redacted` \| `off`. Controls how much user content lands in traces. Defaults to `full` in development (`APP_ENV=development`) and `redacted` otherwise. A hard secret blocklist (access/refresh tokens, OAuth cookies, API-key patterns, binary content) is always applied regardless of this setting. |

### Phase 7 planner mode (placeholder)

| Variable | Required | Description |
|---|---|---|
| `CHAT_PLANNER_MODE` | optional | `off` \| `on`. Default `off`. Wiring is in place from M2; planner behavior turns on with M3. Until then, `on` is wire-compatible with `off` (planner span emits but always bypasses to the simple loop). |

### Legacy AgentController routes (`/agent/respond`, `/agent/execute`, `/agent/review`, `/agent/langchain`)

| Variable | Required | Description |
|---|---|---|
| `WORKSPACE_AGENT_LEGACY_ENABLED` | optional | `false` (default) returns HTTP 410 for the four AgentController-backed routes. `/agent/transcribe` (Whisper) is never gated. Set to `true` only if you need the partner's agent surface. When enabled, install the optional `partner-agent` extra: `pip install -e .[partner-agent]` (provides `langchain-openai`). |

---

## Running the app

### Linux / macOS

```bash
bash scripts/run.sh
```

Stop with Ctrl-C. Logs go to your terminal.

To run individually:

```bash
# terminal 1 — backend
source .venv/bin/activate
uvicorn backend.main:app --reload --port 8000

# terminal 2 — frontend
cd frontend
npm run dev -- --port 5173
```

### Windows

```cmd
scripts\start.cmd     :: launch both, detached
scripts\stop.cmd      :: stop both
type logs\backend.log :: tail backend log
```

### Smoke test

```bash
curl http://localhost:8000/health
# → {"status":"ok","app":"Workspace Chat Companion", ... }

curl http://localhost:8000/system/status
# → config flags, langchain capability, workspace CLI availability
```

---

## Public-tunnel access (cloudflared / ngrok)

Useful when:
- Testing OAuth on a phone (Google requires HTTPS origins; localhost-on-LAN doesn't qualify)
- Sharing a demo with a remote teammate

### Cloudflare Tunnel (recommended — no signup)

```bash
# Install cloudflared (one-time)
# Linux:  https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/
# macOS:  brew install cloudflared
# Windows: winget install --id Cloudflare.cloudflared

# Run (frontend tunnel)
bash scripts/start-cloudflare-oauth.sh
```

The script prints a `https://<random>.trycloudflare.com` URL and the JavaScript origins / redirect URIs you need to add to your Google OAuth client.

### ngrok

```bash
# Install ngrok and run `ngrok config add-authtoken <your-token>` once.
FRONTEND_PORT=5176 bash scripts/start-ngrok-oauth.sh
```

> Vite's `allowedHosts` already includes wildcards for `.trycloudflare.com`, `.ngrok-free.app`, `.ngrok.io`, and `.loca.lt`. Other hosts will be blocked — add yours to `frontend/vite.config.ts` if needed.

---

## Docker

The shipped `Dockerfile` builds the frontend, bundles it into FastAPI's static dir, and runs uvicorn:

```bash
docker build -t workspace-chat .
docker run -p 8000:8000 \
  --env-file .env \
  -v "$(pwd)/data:/app/data" \
  workspace-chat
```

The container expects the `gws` CLI to be installed inside the image; the default `Dockerfile` doesn't do that yet. Either bake `gws` into a derived image or run the chat-engine paths that don't need `gws` (chat session listing, memory, preferences, /system/status).

---

## Deployment (Linux server + Cloudflare Tunnel)

The live site runs from `ops/` on a small Ubuntu VM: no Docker, no open ports. Only runtime files go to the server.

1. On your machine: `./ops/build-release.sh` builds the frontend, locks the Python deps (with hashes), fetches a
   checksum-verified `gws`, and writes `dist-release/gwiz-<commit>.tar.gz`.
2. On the server: create `/etc/gwiz/gwiz.env` from `ops/gwiz.env.example` and `/etc/cloudflared/gwiz.yml` from
   `ops/cloudflared.yml.example`, unpack the tarball, and run `sudo ./gwiz-<commit>/ops/install.sh`.

With `APP_ENV=production`, startup requires an `APP_TOKEN_KEY` that decodes from base64 to exactly 32 bytes,
a non-empty `APP_SESSION_SECRET` other than the development default, and both `GOOGLE_CLIENT_ID` and
`GOOGLE_CLIENT_SECRET`. Startup errors identify the offending variable by name and omit its value.

`install.sh` is idempotent. It installs the code read-only under `/opt/gwiz`, a venv, and systemd units: the app
on `127.0.0.1:8002`, the tunnel, and a daily SQLite snapshot. All of them start on boot and restart on failure. The
Google OAuth client must list `<APP_BASE_URL>/auth/google/callback` as an authorized redirect URI.

---

## Folder structure

```
hai-workspace-assistant/
├── backend/                Python package (FastAPI app)
│   ├── api/                HTTP routers
│   ├── config/             settings + env loader + system status reporter
│   ├── core/               chat engine, agent controller, planner, scheduler,
│   │                       telemetry, evaluation, confirmation flow,
│   │                       memory + preferences adapters
│   ├── langchain/          optional LangChain agent + tools + executor
│   ├── llm/                provider abstractions (Gemini, OpenAI, OpenRouter,
│   │                       Groq, OpenAI Responses API, Gemini transport)
│   ├── models/             Pydantic schemas + partner-ported dataclasses
│   ├── persistence/        SQLite layer (db.py, crypto.py, ids.py)
│   ├── services/           external IO: gws, raw REST fallback, OAuth, whisper,
│   │                       email_parser, docs_service, calendar/gmail/docs
│   ├── utils/              text helpers, api_wrapper, mock_data
│   ├── chat_engine.py      orchestrator (still chunky; will get further split)
│   ├── dependencies.py     FastAPI deps (current user, etc.)
│   ├── main.py             app entrypoint + router registration
│   └── session.py          signed session-cookie helpers
├── frontend/               React + Vite + TypeScript
│   ├── src/
│   │   ├── components/     panels, settings, banners, voice dictation,
│   │   │                   markdown renderer
│   │   ├── stores/         auth store
│   │   ├── App.tsx, main.tsx, api.ts, types.ts
│   ├── public/             static assets
│   ├── index.html
│   └── vite.config.ts      proxy + allowed-hosts config
├── tests/                  pytest suite (155 tests at last count)
├── scripts/
│   ├── run.sh              Linux / macOS launcher (both servers)
│   ├── start.cmd           Windows launcher (background, logs to /logs)
│   ├── stop.cmd            Windows stopper
│   ├── start-cloudflare-oauth.sh  cloudflared tunnel for OAuth testing
│   ├── start-ngrok-oauth.sh       ngrok equivalent
│   └── verify-gws.sh       checks the gws binary is reachable
├── data/                   SQLite DB (created on first run)
├── logs/                   Windows launcher log dir (created on first run)
├── Dockerfile              multi-stage build (Node → Python)
├── pyproject.toml          backend dep manifest
├── requirements.txt        alternative pip install path
├── uv.lock                 reproducible env (uv lockfile)
├── .env.example            template — copy to .env
└── README.md
```

---

## API surface

Quick reference. See OpenAPI docs at `http://localhost:8000/docs` once the backend is running.

| Family | Methods + paths | Auth | Source |
|---|---|---|---|
| Health & root | `GET /health`, `GET /`, SPA fallback | — | `api/health.py`, `main.py` |
| Auth | `GET /auth/google/{login,callback,me}`, `POST /auth/scope_upgrade`, `POST /auth/logout` | session cookie | `api/auth.py` |
| Sessions | `GET/POST/PATCH/DELETE /sessions[/{id}]`, `POST /sessions/{id}/messages` | ✅ | `api/sessions.py` |
| Panels (chat companion) | `GET /panels/gmail/threads[/{id}]`, `/panels/calendar/events[/{id}]`, `/panels/drive/files[/{id}]`, `/panels/generic/{tasks,docs,sheets,slides,people,classroom,chat}/{config,list,id}` | ✅ | `api/panels.py` |
| Confirmations | `POST /confirmations/{id}/{approve,edit,cancel}` | ✅ | `api/confirmations.py` |
| Memory | `GET /memory`, `PUT/DELETE /memory/{key}` | ✅ | `api/memory.py` |
| Preferences | `GET/PUT /preferences` | ✅ | `api/preferences.py` |
| System | `GET /system/status` | — | `api/system.py` |
| Telemetry | `GET /telemetry`, `/summary`, `/tasks` | — | `api/telemetry.py` |
| Evaluation | `POST/GET /evaluation/feedback`, `GET /summary`, `/session-metrics` | — | `api/evaluation.py` |
| NASA-TLX | `POST/GET /evaluation/nasa-tlx`, `GET /nasa-tlx/summary` | ✅ (`NasaTlxModal`: auto-opens on task completion + "Rate workload" dock button) | `api/evaluation.py` |
| Parser / planner | `POST /parse`, `POST /plan`, `POST /documents/summarize` | — | `api/parse_plan.py` |
| Inbox | `GET /inbox`, `/inbox/threads` | ✅ | `api/inbox.py` |
| Agent | `GET /agent/langchain`, `POST /agent/{respond,execute,review,transcribe}` | — | `api/agent.py` |

---

## Development

From the repository root, install the locked Python dependencies and run the backend checks.

```bash
uv sync --frozen --extra dev
. .venv/bin/activate
ruff check backend tests
pytest -n auto
```

With Node.js 22, install the locked frontend dependencies and run the browser smoke tests. Playwright starts the local fake server for these tests.

```bash
cd frontend
npm ci
npm run typecheck
npx playwright install --with-deps chromium
npm run build:static && npm run test:e2e
```

Compile-check:

```bash
python -m compileall backend
```

Smoke an endpoint:

```bash
curl -s http://localhost:8000/system/status | python -m json.tool
```

---

## Troubleshooting

### "Caller does not have required permission to use project hai-workspace-assistant"
Google Cloud IAM, not OAuth scopes. The GCP project owner needs to grant your account the **Service Usage Consumer** role on the project. See [Google Cloud Console setup → step 5](#google-cloud-console-setup).

### "missing 50 recommended permissions for the broader gws CLI surface"
Some of the 56 OAuth scopes weren't granted at sign-in. Open `/auth/google/login` (or click *Grant full Workspace CLI access* in the UI) and approve the full bundle on the Google consent screen. The `gws` CLI's own scope picker (the 109/172 selector) is a separate flow — don't confuse the two.

### "Blocked request. This host is not allowed."
Vite's `server.allowedHosts` doesn't include the host you're using. Add it to the array in `frontend/vite.config.ts` (currently allows `localhost`, `.trycloudflare.com`, `.ngrok-free.app`, `.ngrok.io`, `.loca.lt`).

### "Backend virtual environment missing at …"
Linux/macOS expects `.venv/` at the repo root; Windows expects `.venv311/`. Create it per the [setup instructions](#detailed-setup) for your OS and retry.

### `gws auth login` says `invalid_scope` with `chat.import`
The OAuth client is in testing-mode and Google caps the scope count. Sign in with a narrower scope set or skip the restricted Chat scopes:

```bash
gws auth login -s drive,gmail,sheets,calendar,docs
```

### Frontend says "Backend not reachable"
Confirm uvicorn is up: `curl http://localhost:8000/health`. If you changed the backend port, update `VITE_BACKEND_ORIGIN` in `.env` (or pass it inline: `VITE_BACKEND_ORIGIN=http://localhost:8002 npm run dev`).

### `/agent/transcribe` returns 500 "OPENAI_API_KEY not configured"
Set `OPENAI_API_KEY` in `.env`. Whisper is the one provider we don't have a non-OpenAI fallback for yet.

### Sign-in succeeds but Gmail/Calendar panels return 401
The OAuth tokens were stored but a scope you're using wasn't granted. Click *Grant scope upgrade* in the Settings panel, or use the *Grant full Workspace CLI access* button on the home page.

### Tests pass locally but fail on a fresh checkout
Make sure you ran `pip install -e .[dev]` (not just `pip install -e .`) so `pytest` is available.

---

## Contributing

- Work on a feature branch off `master`.
- Open a PR against `master`. Include `pytest` output in the description.
- For research / study features (telemetry, evaluation, NASA-TLX), keep the data shape backward-compatible — the SQLite schema has `ALTER TABLE … ADD COLUMN` shims for safe upgrades.

---

## Acknowledgments

Built at **IIIT Delhi Research Platform**.

GWiz is a ground-up rewrite by Yash Kumar Vaibhav of an earlier team prototype, `hai-workspace-assistant`, built by
Vaibhav Tripathi ([vvtrip](https://github.com/vvtrip)) and Harshit ([Hacksbya](https://github.com/Hacksbya)).
Several features were ported from that prototype: NASA-TLX evaluation and telemetry, voice transcription, email
parsing, intent extraction, document summarisation, the legacy agent routes and the Windows start/stop scripts. The
ported modules say so in their headers ("Ported from partner's …").

Workspace integration sits on top of the **`gws` Google Workspace CLI**.

LLM stack: **Gemini** (default), **OpenAI** (optional), **OpenRouter / Groq** (optional). **Whisper** for voice. **LangChain + LangSmith** for the agent path.
