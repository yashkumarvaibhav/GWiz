from backend.chat_engine import _current_access_token
from backend.persistence.crypto import decrypt_token
from backend.persistence.db import (
    connect,
    get_user_token_state,
    initialize_database,
    update_user_access_token,
    upsert_user_with_tokens,
)


def test_oauth_tokens_are_encrypted_on_login_refresh_and_upgrade() -> None:
    user_id = upsert_user_with_tokens(
        profile={"sub": "account", "email": "a@example.com"},
        refresh_token="refresh",
        access_token="access",
        expires_in=3600,
        scopes=["openid"],
    )

    row = get_user_token_state(user_id)
    assert isinstance(row["access_token"], bytes)
    assert decrypt_token(row["refresh_token_enc"]) == "refresh"
    assert _current_access_token(user_id) == "access"

    for scopes in (None, ["email", "openid"]):
        update_user_access_token(user_id=user_id, access_token="refreshed", expires_in=3600, scopes=scopes)
        assert isinstance(get_user_token_state(user_id)["access_token"], bytes)
        assert _current_access_token(user_id) == "refreshed"

    with connect() as connection:
        connection.execute("UPDATE user_tokens SET access_token = 'legacy' WHERE user_id = ?", (user_id,))
    initialize_database()
    assert isinstance(get_user_token_state(user_id)["access_token"], bytes)
    assert _current_access_token(user_id) == "legacy"
