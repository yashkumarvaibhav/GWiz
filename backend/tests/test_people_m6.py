from __future__ import annotations

from backend.routes import panels


def test_person_row_flattens_contact_fields() -> None:
    row = panels._person_row(
        {
            "resourceName": "people/c123",
            "names": [{"displayName": "Priya Sharma"}],
            "emailAddresses": [{"value": "priya@example.com"}],
            "organizations": [{"name": "IIIT Delhi"}],
            "phoneNumbers": [{"value": "+91 99999 00000"}],
        }
    )

    assert row["id"] == "c123"
    assert row["resource_name"] == "people/c123"
    assert row["name"] == "Priya Sharma"
    assert row["email"] == "priya@example.com"
    assert row["organization"] == "IIIT Delhi"
    assert row["phone"] == "+91 99999 00000"


def test_person_detail_includes_biography() -> None:
    detail = panels._person_detail(
        {
            "resourceName": "people/c456",
            "names": [{"displayName": "Rohan"}],
            "biographies": [{"value": "Research collaborator"}],
            "etag": "%EgUBAQM=",
        }
    )

    assert detail["id"] == "c456"
    assert detail["biography"] == "Research collaborator"
    assert detail["etag"] == "%EgUBAQM="


def test_people_panel_config_uses_person_renderer() -> None:
    config = panels._people_panel_config()

    assert config.service == "people"
    assert config.detail_renderer == "person"
    assert config.columns[0].key == "name"