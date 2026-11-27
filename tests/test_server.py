from datetime import date, timedelta

import pytest

from backend import server
from backend.session import CallSession

TestClient = pytest.importorskip("starlette.testclient").TestClient


def next_open_day():
    day = date.today() + timedelta(days=1)
    return day + timedelta(days=1) if day.weekday() == 6 else day


@pytest.fixture
def app(tmp_path):
    return server.create_app(tmp_path / "test.db")


def test_dashboard_and_api(app):
    client = TestClient(app)
    assert "Slotline" in client.get("/").text
    assert len(client.get("/api/clinic").json()["doctors"]) == 4
    slots = client.get(f"/api/slots?date={next_open_day()}").json()
    assert "10:00" in slots["open"]["dr-sharma"]
    assert client.get("/api/appointments").json() == {"appointments": []}


def test_errors(app):
    client = TestClient(app)
    assert client.get("/api/slots?date=nonsense").status_code == 400
    assert client.get("/api/sessions/missing").status_code == 404


def test_session_state_and_end(app):
    app.state.sessions["abc"] = CallSession("abc", app.state.service)
    client = TestClient(app)
    assert client.get("/api/sessions/abc").json()["status"] == "connecting"
    client.post("/api/sessions/abc/end")
    assert client.get("/api/sessions/abc").json()["status"] == "ended"


def test_offer_explains_when_voice_is_not_ready(app, monkeypatch):
    monkeypatch.setattr(server, "voice_problem", lambda: "Add keys")
    response = TestClient(app).post("/api/offer", json={"sdp": "x", "type": "offer"})
    assert response.status_code == 503
    assert response.json()["error"] == "Add keys"


def test_env_file_is_not_served(app):
    assert TestClient(app).get("/.env").status_code == 404
    assert TestClient(app).get("/../.env").status_code == 404
