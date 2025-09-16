"""Tests for the robot action webhook."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agent import main


@pytest.fixture(autouse=True)
def _set_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure required environment variables are present for each test."""
    monkeypatch.setenv("NEO4J_URI", "bolt://test")
    monkeypatch.setenv("NEO4J_USER", "neo4j")
    monkeypatch.setenv("NEO4J_PASS", "pass")
    monkeypatch.setenv("SIM_URL", "http://sim:8001")


def _stub_tools(
    monkeypatch: pytest.MonkeyPatch,
    *,
    scene_response: dict[str, object] | None,
    pick_response: dict[str, object],
) -> None:
    """Install a stub tools module returning the provided responses."""

    def scene_query(color: str) -> dict[str, object]:
        if scene_response is None:
            return {}
        return scene_response

    def robot_pick(color: str) -> dict[str, object]:
        return pick_response

    stub = types.SimpleNamespace(scene_query=scene_query, robot_pick=robot_pick)
    monkeypatch.setattr(main, "_load_tools", lambda: stub)


def test_robot_action_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_tools(
        monkeypatch,
        scene_response={"id": "1", "color": "red", "x": 0.5, "y": 0.0, "z": 0.0},
        pick_response={"ok": True},
    )
    client = TestClient(main.app)
    response = client.post(
        "/robot_action", json={"transcript": "Please pick up the red block"}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert "red block" in payload["message"]


def test_robot_action_reports_pick_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_tools(
        monkeypatch,
        scene_response={"id": "1", "color": "red", "x": 0.5, "y": 0.0, "z": 0.0},
        pick_response={"ok": False, "reason": "sim_unreachable"},
    )
    client = TestClient(main.app)
    response = client.post(
        "/robot_action", json={"transcript": "pick the red block"}
    )
    assert response.status_code == 502
    payload = response.json()
    assert payload["detail"] == "Robot pick failed: sim_unreachable"
