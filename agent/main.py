"""FastAPI webhook for handling robot actions."""

from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

log = logging.getLogger("agent")

app = FastAPI()


class RobotAction(BaseModel):
    transcript: str


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def _load_tools():
    for key in ("NEO4J_URI", "NEO4J_USER", "NEO4J_PASS", "SIM_URL"):
        _require_env(key)
    try:
        from . import tools
    except ModuleNotFoundError as exc:  # dependency missing
        raise RuntimeError(
            "Missing Python dependency. Did you run 'pip install -r requirements.txt'?"
        ) from exc
    return tools


@app.get("/healthz")
def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.post("/robot_action")
def robot_action(req: RobotAction) -> dict[str, Any]:
    try:
        tools = _load_tools()
    except RuntimeError as exc:
        log.error("AGENT_INIT_FAILED %s", exc)
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    transcript = req.transcript.strip().lower()
    log.info("Received transcript: %s", transcript)

    if "pick" not in transcript:
        return {"ok": False, "message": "I'm only able to help with pick commands right now."}

    for color in ("red", "green", "blue", "white"):
        if color in transcript:
            try:
                obj = tools.scene_query(color)
            except Exception as exc:  # noqa: BLE001
                log.exception("AGENT_TOOL_FAILED scene_query")
                raise HTTPException(status_code=502, detail="Scene query failed") from exc
            if not obj:
                log.info("AGENT_REFUSAL Missing color %s", color)
                raise HTTPException(status_code=400, detail=f"I don't see a {color} block.")
            try:
                result = tools.robot_pick(color)
            except Exception as exc:  # noqa: BLE001
                log.exception("AGENT_TOOL_FAILED robot_pick")
                raise HTTPException(status_code=502, detail="Robot pick failed") from exc
            if not isinstance(result, dict) or not result.get("ok"):
                reason = "unknown_error"
                if isinstance(result, dict) and result.get("reason"):
                    reason = str(result["reason"])
                log.error("AGENT_TOOL_FAILED robot_pick_response reason=%s", reason)
                raise HTTPException(
                    status_code=502,
                    detail=f"Robot pick failed: {reason}",
                )
            return {"ok": True, "message": f"Picking up the {color} block."}

    raise HTTPException(status_code=400, detail="I can only pick known block colors right now.")
