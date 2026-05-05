# Workspace Chat Companion

This repository contains the M0 scaffold for the Workspace Chat Companion described in [plan-opus.md](../plan-opus.md).

## Current status

- FastAPI backend skeleton with SQLite bootstrap, Google OAuth endpoints, signed web sessions, and encrypted token storage.
- React + Vite frontend shell with a login/hello experience wired to the backend.
- Project layout for later milestones: backend, frontend, scripts, and container wiring.

## Assumptions used for this scaffold

- Fresh app in `workspace-chat/`.
- Native-feel services remain Gmail, Calendar, and Drive.
- OAuth uses the initial-scope plus incremental-consent split from the plan.
- `gws` will be available on the host or container later; the wrapper and verification script are in place now.

## Local development

1. Create `workspace-chat/.env` from `.env.example` and fill in the Google OAuth and session values.
2. Install backend dependencies from `workspace-chat/backend/` with `pip install -e .[dev]`.
3. Install frontend dependencies from `workspace-chat/frontend/` with `npm install`.
4. Run `bash workspace-chat/scripts/run.sh` or start the backend and frontend separately.

## Mobile OAuth via ngrok

If Google OAuth rejects a private LAN origin on mobile, start a public HTTPS tunnel for the frontend and register that URL in Google Console.

1. Install ngrok and configure your auth token, or set `NGROK_AUTHTOKEN` for the helper script.
2. Start the app normally.
3. Run `FRONTEND_PORT=5176 bash workspace-chat/scripts/start-ngrok-oauth.sh`.
4. Copy the printed `Authorized JavaScript origins` and `Authorized redirect URIs` into your Google OAuth client.
5. Open the app through the printed `https://...ngrok...` URL when testing from mobile.

## Manual setup still required for M0 completion

- Create or provide the Google OAuth client.
- Provide a valid `APP_TOKEN_KEY` and `APP_SESSION_SECRET`.
- Install the `gws` binary and test it with a user access token.
