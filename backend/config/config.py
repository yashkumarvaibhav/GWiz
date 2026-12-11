from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field

# Load project .env early into os.environ so BaseSettings picks it up reliably
try:
    from dotenv import load_dotenv

    # parent.parent = backend/config -> backend -> project root
    _PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
    load_dotenv(_PROJECT_ROOT / ".env")
except Exception:  # noqa: S110  Early dotenv loading is optional. Pydantic can still read env_file.
    pass


ROOT_DIR = Path(__file__).resolve().parents[2]
WORKSPACE_CLI_SCOPE_BUNDLE = [
    "openid",
    "email",
    "profile",
    "https://mail.google.com/",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/presentations",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/contacts",
    "https://www.googleapis.com/auth/contacts.other.readonly",
    "https://www.googleapis.com/auth/directory.readonly",
    "https://www.googleapis.com/auth/forms.body",
    "https://www.googleapis.com/auth/forms.responses.readonly",
    "https://www.googleapis.com/auth/chat.spaces",
    "https://www.googleapis.com/auth/chat.memberships",
    "https://www.googleapis.com/auth/chat.messages",
    "https://www.googleapis.com/auth/chat.messages.create",
    "https://www.googleapis.com/auth/chat.messages.reactions",
    "https://www.googleapis.com/auth/chat.users.readstate",
    "https://www.googleapis.com/auth/chat.users.sections",
    "https://www.googleapis.com/auth/chat.users.spacesettings",
    "https://www.googleapis.com/auth/chat.customemojis",
    "https://www.googleapis.com/auth/chat.delete",
    "https://www.googleapis.com/auth/chat.import",
    "https://www.googleapis.com/auth/classroom.announcements",
    "https://www.googleapis.com/auth/classroom.courses",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials",
    "https://www.googleapis.com/auth/classroom.coursework.me",
    "https://www.googleapis.com/auth/classroom.coursework.students",
    "https://www.googleapis.com/auth/classroom.guardianlinks.students",
    "https://www.googleapis.com/auth/classroom.profile.emails",
    "https://www.googleapis.com/auth/classroom.profile.photos",
    "https://www.googleapis.com/auth/classroom.push-notifications",
    "https://www.googleapis.com/auth/classroom.rosters",
    "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly",
    "https://www.googleapis.com/auth/classroom.student-submissions.students.readonly",
    "https://www.googleapis.com/auth/classroom.topics",
    "https://www.googleapis.com/auth/admin.chrome.printers",
    "https://www.googleapis.com/auth/admin.directory.customer",
    "https://www.googleapis.com/auth/admin.directory.device.chromeos",
    "https://www.googleapis.com/auth/admin.directory.device.mobile",
    "https://www.googleapis.com/auth/admin.directory.device.mobile.action",
    "https://www.googleapis.com/auth/admin.directory.domain",
    "https://www.googleapis.com/auth/admin.directory.group",
    "https://www.googleapis.com/auth/admin.directory.group.member",
    "https://www.googleapis.com/auth/admin.directory.orgunit",
    "https://www.googleapis.com/auth/admin.directory.resource.calendar",
    "https://www.googleapis.com/auth/admin.directory.rolemanagement",
    "https://www.googleapis.com/auth/admin.directory.user",
    "https://www.googleapis.com/auth/admin.directory.user.alias",
    "https://www.googleapis.com/auth/admin.directory.user.security",
    "https://www.googleapis.com/auth/admin.directory.userschema",
]
DEFAULT_SCOPES = " ".join(WORKSPACE_CLI_SCOPE_BUNDLE)
DEFAULT_SESSION_SECRET = "change-this-session-secret"  # noqa: S105  Default placeholder for local development.


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "Workspace Chat Companion"
    app_base_url: str = "http://localhost:8000"
    frontend_base_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173"
    database_path: Path = ROOT_DIR / "data" / "workspace-chat.db"
    session_cookie_name: str = "workspace_chat_session"
    operator_emails: str = ""
    oauth_state_cookie_name: str = "workspace_chat_oauth_state"
    google_client_id: str = Field("", env="GOOGLE_OAUTH_CLIENT_ID")
    google_client_secret: str = Field("", env="GOOGLE_OAUTH_CLIENT_SECRET")
    google_oauth_scopes: str = DEFAULT_SCOPES
    app_token_key: str = ""
    app_session_secret: str = DEFAULT_SESSION_SECRET
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    # Vertex AI express-mode key (AQ.* format, not interchangeable with the
    # AIzaSy* Developer API key above). When set, a Vertex-backed Gemini
    # provider is placed first in the chain.
    vertex_api_key: str = ""
    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-4o-mini"
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    gws_bin_path: str = "gws"
    # When true, a small set of Workspace argvs (gmail threads list, calendar
    # events list, drive files list) return canned data instead of hitting
    # the CLI or REST. Intended only for demos/screenshots. The frontend
    # renders a permanent yellow banner whenever this is on, so the user
    # never confuses demo data for real data.
    workspace_demo_mode: bool = False

    # Phase 7 (M0.3, M0.7): LangSmith observability + planner toggles.
    # LangSmith env vars are also read directly via os.getenv in the
    # observability helpers to support both modern (LANGSMITH_*) and
    # legacy (LANGCHAIN_*) names. Exposing them here so they're
    # discoverable + documented in Settings.
    langsmith_tracing: bool = False  # set true + provide api_key to enable
    langsmith_api_key: str = ""
    langsmith_project: str = "workspace-chat"
    langsmith_workspace_id: str = ""  # optional
    langsmith_endpoint: str = ""  # optional, for self-hosted LangSmith
    # 'full' | 'redacted' | 'off'. Empty string means auto: 'full' when
    # APP_ENV=development, otherwise 'redacted'. Hard secret blocklist
    # always applies regardless. See PHASE_7_PLAN_V3.md §H.2.
    trace_content: str = ""
    # Legacy partner agent, transcription, parsing, planning and document
    # summarization endpoints return HTTP 410 by default.
    workspace_agent_legacy_enabled: bool = False
    # Phase 7 planner mode. 'off' (default) → existing simple loop only.
    # 'on' → planner.process_turn is invoked; with M2's always-bypass stub
    # this is wire-compatible with 'off' (every prompt bypasses to the
    # simple loop) but planner spans appear in LangSmith. M3 lands real
    # planning behavior behind this same flag.
    chat_planner_mode: str = "on"
    # HALLUCINATION_MITIGATION_PLAN.md §5 R1 + §12: backend verification-intent
    # gate. When 'on' (default), a "recheck"/"verify"-style user message after
    # a tool-grounded assistant turn must trigger a fresh read-only tool call
    # or return a fixed refusal. 'off' restores the legacy advisory-only
    # behaviour and is used for soak comparisons.
    verification_intent_gate: str = "on"
    # HALLUCINATION_MITIGATION_PLAN.md §5 B4 + §12: how stale a panel
    # snapshot can be before B4 stops trusting it as a grounding source.
    # Default 30 s. Codex amendment #8 binds the invariant to
    # "freshness + same-turn-scope"; the exact number is configurable.
    panel_snapshot_max_age_seconds: int = 30

    @property
    def operator_email_set(self) -> set[str]:
        return {email.strip().casefold() for email in self.operator_emails.split(",") if email.strip()}

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def google_redirect_uri(self) -> str:
        return f"{self.app_base_url.rstrip('/')}" + "/auth/google/callback"

    @property
    def base_scopes(self) -> list[str]:
        return [scope for scope in self.google_oauth_scopes.split() if scope]

    @property
    def is_secure_cookie(self) -> bool:
        return self.app_base_url.startswith("https://")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
