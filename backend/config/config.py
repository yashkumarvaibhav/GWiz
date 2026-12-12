from __future__ import annotations

from collections.abc import Iterable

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
SIGN_IN_SCOPES = ("openid", "email", "profile")
GOOGLE_SCOPE_ALIASES = {
    "https://www.googleapis.com/auth/userinfo.email": "email",
    "https://www.googleapis.com/auth/userinfo.profile": "profile",
    "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly":
        "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
    "https://www.googleapis.com/auth/classroom.student-submissions.students.readonly":
        "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
    "https://www.google.com/m8/feeds": "https://www.googleapis.com/auth/contacts",
    "https://www.google.com/m8/feeds/": "https://www.googleapis.com/auth/contacts",
}
WORKSPACE_CLI_SCOPE_BUNDLE = (
    *SIGN_IN_SCOPES,
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/calendar.events.freebusy",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/contacts",
    "https://www.googleapis.com/auth/contacts.other.readonly",
    "https://www.googleapis.com/auth/directory.readonly",
    "https://www.googleapis.com/auth/chat.spaces.readonly",
    "https://www.googleapis.com/auth/chat.memberships.readonly",
    "https://www.googleapis.com/auth/chat.messages.readonly",
    "https://www.googleapis.com/auth/chat.messages.create",
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
    "https://www.googleapis.com/auth/classroom.rosters.readonly",
    "https://www.googleapis.com/auth/classroom.profile.emails",
    "https://www.googleapis.com/auth/classroom.profile.photos",
)
DEFAULT_SESSION_SECRET = "change-this-session-secret"  # noqa: S105  Default placeholder for local development.


def normalize_google_scopes(scopes: Iterable[str]) -> set[str]:
    return {GOOGLE_SCOPE_ALIASES.get(scope, scope) for scope in scopes if scope}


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
    invite_only: bool = False
    tombstone_pepper: str = ""
    invited_daily_ai_limit: int = Field(30, ge=1)
    oauth_state_cookie_name: str = "workspace_chat_oauth_state"
    google_client_id: str = Field("", env="GOOGLE_OAUTH_CLIENT_ID")
    google_client_secret: str = Field("", env="GOOGLE_OAUTH_CLIENT_SECRET")
    app_token_key: str = ""
    app_session_secret: str = DEFAULT_SESSION_SECRET
    gemini_api_key: str = ""
    gemini_model: str = ""
    gemini_models: str = ""
    gemini_model_limits: str = ""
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
        return list(WORKSPACE_CLI_SCOPE_BUNDLE)

    @property
    def is_secure_cookie(self) -> bool:
        return self.invite_only or self.app_base_url.startswith("https://")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
