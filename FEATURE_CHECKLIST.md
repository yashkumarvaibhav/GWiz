# Feature Checklist

This checklist reflects the current implementation status of the Human-AI Workspace Assistant.

## Implemented

- Browser workspace with Inbox, Conversation, and Review panels
- Email Reader Modal for distraction-free inbox reading without losing context
- FastAPI backend for inbox retrieval, assistant response generation, execution, review logging, preferences, telemetry, memory, and evaluation
- CLI entrypoint for inbox, response generation, and reviewed execution
- Heuristic intent extraction for meeting, reminder, document-summary, and reply workflows
- Optional OpenAI-backed structured intent extraction
- Optional LangChain planning layer with tool-plan output and execution traces
- LangChain orchestration support with context management
- Meeting scheduling recommendation flow using the local scheduling engine
- Scheduler heuristics intelligently matching direct user time requests (e.g. prioritizing "4 PM")
- Deadline detection and reviewable reminder flow
- Document-summary flow with reviewable output
- Reply-draft generation and reviewed Gmail send/reply execution path
- Human-in-the-loop approval controls for accept, keep reviewing, reject, and regenerate
- Editable meeting, reminder, summary, and reply review cards
- Gmail thread metadata propagation, including message ID and thread ID for reply execution
- Google Workspace CLI-first integration layer
- Project-local `gws/` binary auto-discovery with `GWS_BINARY_PATH` override
- Raw Google Workspace API fallback for supported Gmail, Calendar, and Docs actions
- Mock/demo fallback for local development and test stability
- Service adapters for Gmail, Calendar, and Docs
- Shared memory persistence backed by SQLite
- Telemetry persistence backed by SQLite
- Telemetry extensions recording `user_id`, `session_id`, and `timestamp` for evaluation tracking
- Per-task telemetry summaries for review decisions and execution outcomes
- Persistent user scheduling preferences
- Evaluation feedback endpoints and summary reporting
- NASA-TLX study capture and summary reporting (with strict 100-point scale enforcement and descriptive hover tooltips)
- Context Switching (browser tabs) measurement added to NASA-TLX study tracking
- Dynamic user session tracking integrating authentic Google OAuth user email
- Offline CLI manager (`tlx_manager.py`) for NASA-TLX feedback viewing, exporting, and database cleaning
- Auto-triggering NASA-TLX study modal on task completion/exhaustion
- Modal feedback capture after execution
- Loading and error states for inbox fetches
- Light/dark theme toggle with persisted preference
- Dark mode UI enhancements (contrast fixes on email modals)
- Material-like frontend styling using the existing HTML/CSS/JS stack
- Voice input support via Whisper audio transcription in the UI
- Fixed-width UI sidebar for stable fluid scaling of chat and review panels
- Accessibility refinements including skip link, focus-visible states, reduced-motion handling, and improved contrast
- Opt-in live integration test hooks

## Ready For Live Validation

- Gmail inbox listing through `gws`
- Gmail send/reply through `gws`
- Calendar event/reminder creation through `gws`
- Calendar event listing through `gws`
- Docs document retrieval through `gws`
- Raw API fallback with an externally provided OAuth access token
- In-app Google OAuth authorize/callback flow for token acquisition

## Needs Hardening Before Full Live Use

- Add strict live-data mode to prevent silent fallback to mock data
- Replace sample availability in meeting planning with live Calendar free/busy data
- Validate exact `gws` outputs against a connected account and adjust parsers if needed
- Add clearer UI status for the active execution layer: CLI, API, or demo mode
- Expand live integration tests for Gmail, Calendar, Docs, and reviewed execution
- Improve production error handling for expired auth, missing scopes, disabled APIs, and inaccessible documents

## Known Limitations

- Meeting suggestions are not yet fully based on live participant calendars.
- Multi-person availability depends on calendar permissions and shared calendar access.
- Mock fallback is still enabled by default for development resilience.
- LangChain support enriches planning but does not yet run a fully autonomous long-horizon agent loop.
- The browser UI is implemented with plain HTML, CSS, and JavaScript rather than a component framework.

## Recommended Next Commits

1. Add `WORKSPACE_DATA_MODE=mock|hybrid|live`.
2. Disable mock fallback when `WORKSPACE_DATA_MODE=live`.
3. Use Calendar free/busy data for live scheduling recommendations.
4. Add live integration tests for the `gws` execution path.

## Final Phase Deliverables
- [x] LangSmith observability for agent tracing (LANGCHAIN_TRACING_V2).
- [x] Resilient prompt structure handling relative date expressions via absolute current-time injection.
- [x] Safety-enhanced WORKSPACE_DATA_MODE toggles for hybrid/mock execution without UI crashing.
- [x] Persistent decoupled NASA-TLX feedback UI (fixed/bottom-docked) to capture workload telemetry independently of active sequences.
- [x] UI sanitized to prevent developer-facing execution layer string interpolation in production builds.
- [x] Top-level "Refresh System" functionality for rapid context resetting.
- [x] Whisper audio transcription for hands-free voice input.
