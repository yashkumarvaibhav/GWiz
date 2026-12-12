import re

from fastapi.testclient import TestClient

from backend import main
from backend.legal import TERMS_VERSION


def test_legal_pages(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "frontend_dist", tmp_path)
    assets = tmp_path / "assets"
    assets.mkdir()
    face = '@font-face{font-family:"DM Sans";src:url(/assets/dm-sans-latin-hash.woff2)}'
    (assets / "index.css").write_text(face + "body{display:none}")
    client = TestClient(main.app)
    css = client.get("/legal.css")
    assert css.headers["content-type"].startswith("text/css")
    assert face in css.text and "display:none" not in css.text
    assert "Bricolage Grotesque" in css.text and "DM Sans" in css.text
    assert "aria-current" in client.get("/legal.js").text
    for path, title, ids in [
        ("/privacy", "Privacy policy", ["google-oauth-scopes"]),
        ("/terms", "Terms of service", []),
    ]:
        page = client.get(path)
        assert page.status_code == 200
        html = page.text
        assert f"<h1>{title}</h1>" in html
        assert f'<time datetime="{TERMS_VERSION}">' in html
        assert re.findall(r'\bid="([^"]+)"', html) == ids
        assert html.index('localStorage.getItem("gwiz.theme")') < html.index('href="/legal.css"')
        assert "prefers-color-scheme: light" in html.split("</head>")[0]
        assert not re.search(r"246d69|newsreader|arial", html + css.text, re.I)
