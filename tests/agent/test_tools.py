"""Unit tests for agent.tools helpers."""

from __future__ import annotations

import importlib
from types import SimpleNamespace
from typing import List

import pytest


def _reload_tools(monkeypatch: pytest.MonkeyPatch, *, sim_url: str | None = None) -> object:
    """Reload the agent.tools module with controlled environment variables."""

    from neo4j import GraphDatabase

    monkeypatch.setenv("NEO4J_URI", "bolt://fake")
    monkeypatch.setenv("NEO4J_USER", "neo4j")
    monkeypatch.setenv("NEO4J_PASS", "pass")
    if sim_url is not None:
        monkeypatch.setenv("SIM_URL", sim_url)
    else:
        monkeypatch.delenv("SIM_URL", raising=False)
    monkeypatch.delenv("SIM_URL_FALLBACKS", raising=False)

    monkeypatch.setattr(GraphDatabase, "driver", lambda *_args, **_kwargs: SimpleNamespace())

    import agent.tools as tools_mod

    return importlib.reload(tools_mod)


def test_robot_pick_falls_back_when_primary_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = _reload_tools(monkeypatch, sim_url="http://sim:8001")

    calls: List[str] = []

    def fake_post(url: str, json: dict, timeout: float):  # noqa: ARG001
        calls.append(url)
        if len(calls) == 1:
            from requests.exceptions import ConnectionError

            raise ConnectionError("primary down")

        class _Resp:
            def raise_for_status(self) -> None:  # noqa: D401, ANN202
                return None

            def json(self) -> dict[str, bool]:
                return {"ok": True}

        return _Resp()

    monkeypatch.setattr(tools.requests, "post", fake_post)

    result = tools.robot_pick("red")

    assert result == {"ok": True}
    assert calls[0].startswith("http://sim:8001")
    assert calls[1].startswith("http://host.docker.internal:8001")
    assert tools.SIM_URLS[0].startswith("http://host.docker.internal:8001")


def test_robot_pick_reports_failure_when_all_endpoints_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = _reload_tools(monkeypatch, sim_url="http://sim:8001")

    def failing_post(url: str, json: dict, timeout: float):  # noqa: ARG001
        from requests.exceptions import ConnectionError

        raise ConnectionError(f"unreachable: {url}")

    monkeypatch.setattr(tools.requests, "post", failing_post)

    result = tools.robot_pick("red")
    assert result == {"ok": False, "reason": "sim_unreachable"}
