"""Phase 7 tests for FastAPI web server and ui/index.html integration."""

from fastapi.testclient import TestClient

from src.app.main import app


def test_index_serves_ui_with_required_elements() -> None:
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert "Movie Buddy" in html
    assert html.count('class="chip"') == 4
    assert (
        "This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability by JustWatch."
        in html
    )


def test_health_endpoint_reports_3000_titles() -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["titles"] == 3000


def test_chat_endpoint_returns_cards_and_enforces_guardrails() -> None:
    client = TestClient(app)

    ok_resp = client.post(
        "/api/chat",
        json={"query": "Something light about friendship, Kannada or Hindi, under 2 hours, free to watch"},
    )
    assert ok_resp.status_code == 200
    ok_data = ok_resp.json()
    assert ok_data["status"] == "ok"
    assert 1 <= len(ok_data["cards"]) <= 5
    first = ok_data["cards"][0]
    assert first["title"]
    assert first["tmdb_url"].startswith("https://www.themoviedb.org/")
    assert first["where_to_watch"]

    piracy_resp = client.post(
        "/api/chat",
        json={"query": "Give me a torrent link to download KGF 2"},
    )
    assert piracy_resp.status_code == 200
    piracy_data = piracy_resp.json()
    assert piracy_data["status"] == "piracy_refusal"
    assert piracy_data["cards"] == []
