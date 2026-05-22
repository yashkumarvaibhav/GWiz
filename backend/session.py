from __future__ import annotations

from itsdangerous import BadSignature, URLSafeSerializer

from backend.config.config import get_settings


def get_session_serializer() -> URLSafeSerializer:
    settings = get_settings()
    return URLSafeSerializer(settings.app_session_secret, salt="workspace-chat-session")


def sign_session_id(session_id: str) -> str:
    return get_session_serializer().dumps(session_id)


def unsign_session_id(payload: str) -> str | None:
    try:
        return str(get_session_serializer().loads(payload))
    except BadSignature:
        return None
