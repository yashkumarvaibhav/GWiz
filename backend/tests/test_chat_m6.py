from __future__ import annotations

from backend.routes import panels


def test_chat_space_row_flattens_space_fields() -> None:
    row = panels._chat_space_row(
        {
            "name": "spaces/AAAAexample",
            "displayName": "Research Ops",
            "spaceType": "SPACE",
            "historyState": "HISTORY_ON",
            "spaceUri": "https://chat.google.com/room/AAAAexample",
            "adminInstalled": True,
        }
    )

    assert row["id"] == "AAAAexample"
    assert row["resource_name"] == "spaces/AAAAexample"
    assert row["display_name"] == "Research Ops"
    assert row["space_type"] == "SPACE"
    assert row["admin_installed"] is True


def test_chat_space_detail_includes_customer_and_external_flag() -> None:
    detail = panels._chat_space_detail(
        {
            "name": "spaces/BBBBexample",
            "displayName": "Team Sync",
            "customer": "customers/C123",
            "externalUserAllowed": True,
        }
    )

    assert detail["id"] == "BBBBexample"
    assert detail["customer"] == "customers/C123"
    assert detail["external_user_allowed"] is True


def test_chat_panel_config_uses_space_renderer() -> None:
    config = panels._chat_panel_config()

    assert config.service == "chat"
    assert config.detail_renderer == "space"
    assert config.columns[0].key == "display_name"