
import logging
import os
from typing import Any, Dict, Iterable, List

import requests
from neo4j import GraphDatabase

try:
    from strands import tool
    _STRANDS_AVAILABLE = True
except ModuleNotFoundError:  # pragma: no cover - fallback path
    _STRANDS_AVAILABLE = False

    def tool(func=None, **kwargs):  # type: ignore[override]
        """Fallback no-op decorator when strands is unavailable."""

        if func is None:
            return lambda wrapped: wrapped
        return func

log = logging.getLogger("agent.tools")
logging.basicConfig(level=logging.INFO)

if not _STRANDS_AVAILABLE:
    log.warning(
        "Strands package not installed; using local tool decorator fallback."
    )

NEO4J = GraphDatabase.driver(
    os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
    auth=
    (
        os.environ.get("NEO4J_USER", "neo4j"),
        os.environ.get("NEO4J_PASS", "o_Lur4pr2NW5oD1Y2KlTKNOMMMSwKT4neYHFoXN8Pao"),
    ),
)


def _build_sim_url_list() -> List[str]:
    """Compose an ordered list of simulator endpoints to try."""

    urls: List[str] = []
    env_value = os.getenv("SIM_URL", "")
    if env_value:
        if "," in env_value:
            urls.extend(u.strip() for u in env_value.split(",") if u.strip())
        else:
            urls.append(env_value.strip())

    fallbacks: Iterable[str]
    fallback_env = os.getenv("SIM_URL_FALLBACKS", "")
    if fallback_env:
        fallbacks = (u.strip() for u in fallback_env.split(",") if u.strip())
    else:
        fallbacks = ()

    defaults = ("http://sim:8001", "http://host.docker.internal:8001", "http://localhost:8001")

    for candidate in list(fallbacks) + list(defaults):
        if candidate and candidate not in urls:
            urls.append(candidate)

    return urls


SIM_URLS: List[str] = _build_sim_url_list()
if not SIM_URLS:
    SIM_URLS.append("http://localhost:8001")

@tool
def colors_available() -> List[str]:
    """Return the list of distinct colors present in the scene graph."""
    with NEO4J.session() as session:
        result = session.run(
            "MATCH (o:Object) RETURN DISTINCT o.color AS color ORDER BY color"
        )
        return [record["color"] for record in result]

@tool
def scene_query(color: str) -> Dict[str, Any]:
    """Return an object record (id,color,xyz) matching a color; empty dict if none."""
    with NEO4J.session() as session:
        result = session.run(
            """
            MATCH (o:Object {color: toLower($c)})
            RETURN o.id AS id, o.color AS color, o.x AS x, o.y AS y, o.z AS z
            LIMIT 1
            """,
            c=color.lower(),
        )
        record = result.single()
        return record.data() if record else {}

@tool
def robot_pick(color: str) -> Dict[str, Any]:
    """Pick up the first object of the requested color if present. Returns sim response."""
    last_error: requests.exceptions.RequestException | None = None
    for idx, base_url in enumerate(list(SIM_URLS)):
        try:
            r = requests.post(f"{base_url}/pick", json={"color": color}, timeout=5)
            r.raise_for_status()
            if idx != 0:
                SIM_URLS.insert(0, SIM_URLS.pop(idx))  # prioritize the working endpoint
            return r.json()
        except requests.exceptions.RequestException as err:
            last_error = err
            log.warning("robot_pick request failed for %s: %s", base_url, err)
            continue

    if last_error:
        log.error("robot_pick unavailable after trying %s endpoints", len(SIM_URLS))
    return {"ok": False, "reason": "sim_unreachable"}
