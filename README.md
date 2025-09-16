# Voice → Robotic Arm (PyBullet)

Interact with a voice assistant, verify the request against a live scene graph, and watch a Franka Panda arm pick blocks inside PyBullet. The repository glues together speech (Vapi), a Strands reasoning agent, Neo4j world state, and a FastAPI simulator so you can demo speech-to-action robotics from any laptop. **Voice capture is not wired up yet—use the curl examples below (or the Vapi webhook tester) to issue pick commands.**

## Project Overview
- **Intent flow:** User speech → Vapi Assistant → Strands Agent webhook → Neo4j validation → PyBullet pick.
- **Current capability:** `/pick` executes a staged grasp (approach → descend → grip → lift) using inverse kinematics and a fixed constraint so the block visibly leaves the table.
- **Roadmap snippets:** `/place` endpoint, richer refusal policy, multi-arm configs (see `AGENTS.md`).

## Technology Stack
- **Voice:** [Vapi](https://www.vapi.ai/) assistant with a custom tool `robot_action`.
- **Reasoning:** [Strands Agents](https://github.com/strandsai/agents) running inside FastAPI (`agent/`).
- **World model:** [Neo4j](https://neo4j.com/) storing objects as nodes (`graph/`).
- **Simulation:** [PyBullet](https://pybullet.org/) GUI server exposing `/spawn`, `/objects`, and `/pick` (`sim/`).
- **APIs:** FastAPI + Pydantic contracts; REST between services.
- **Orchestration:** Docker Compose for one-command startup, or Python 3.10+/3.11 virtualenv for local dev.

## Run It On Your Laptop
You can run entirely with Docker (recommended) or with local Python. Both flows need an X11 display if you want to see the GUI.

### Prerequisites
- Docker Desktop (macOS/Windows) or Docker Engine (Linux).
- Python 3.10 or 3.11 (only for the optional local setup).
- X11 server if you want the PyBullet window:
  - **macOS:** install [XQuartz](https://www.xquartz.org/), enable “Allow connections from network clients”, run `xhost +127.0.0.1`, and `export DISPLAY=host.docker.internal:0` before launching Compose.
  - **Linux:** `xhost +local:` in a terminal and keep your default `$DISPLAY` (usually `:0`).
  - **Windows (WSL2):** install VcXsrv or X410, start it, then in WSL run `export DISPLAY=$(grep -m1 nameserver /etc/resolv.conf | awk '{print $2}'):0`.

### Option A — Docker Compose (fastest path)
```bash
# 1. Start all services (Neo4j, PyBullet sim, Strands agent, graph sync)
docker compose up -d

# 2. Check health endpoints
curl localhost:8001/healthz   # sim
curl localhost:8010/healthz   # agent
curl localhost:8011/healthz   # graph sync

# 3. Start PyBullet GUI (in another terminal)
python sim/sim_server.py

# 4. Seed blocks
curl -X POST localhost:8001/spawn -H 'content-type: application/json' -d '{"color":"red"}'
curl -X POST localhost:8001/spawn -H 'content-type: application/json' -d '{"color":"green","xyz":[0.55,0.10,0.02]}'
curl -X POST localhost:8001/spawn -H 'content-type: application/json' -d '{"color":"blue","xyz":[0.55,-0.10,0.02]}'

# 5. Trigger the policy without voice
curl -X POST localhost:8010/robot_action -H 'content-type: application/json' -d '{"transcript":"pick up the red block"}'
```

Compose mounts the repo into each container so live code edits are reflected instantly. Logs:
```
docker logs -f sim
docker logs -f agent
```

### Option B — Local Python (no Docker)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Start Neo4j in Docker (recommended even for local flow)
docker compose up -d neo4j

# Terminal 1 – PyBullet sim GUI
python sim/sim_server.py

# Terminal 2 – Graph sync
uvicorn graph.sync_server:app --host 0.0.0.0 --port 8011

# Terminal 3 – Strands agent webhook
uvicorn agent.main:app --reload --port 8010
```

## Environment Variables
Copy `.env.example` to `.env` and tweak as needed. Key entries:

| Variable | Purpose |
| --- | --- |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASS` | Connection info for the Neo4j instance. |
| `SIM_URL` | Base URL for the simulator (defaults to local/Compose values; agent auto-falls back if unreachable). |
| `GRAPH_SYNC_URL` | Where the sim POSTs updates so Neo4j stays in sync. |
| `STRANDS_MODEL_PROVIDER` | LLM backend (`openai`, `anthropic`, `ollama`, …). |
| Provider-specific keys | e.g. `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`.

## Services & Ports

| Service | Port | Description |
| --- | --- | --- |
| `sim` | 8001 | PyBullet HTTP API (`/spawn`, `/objects`, `/pick`) + GUI when not headless. |
| `agent` | 8010 | Strands webhook `/robot_action` that validates colors, calls tools, and replies. |
| `graph` | 8011 | Neo4j sync microservice listening on `/sync`. |
| `neo4j` | 7474/7687 | Browser + Bolt protocol.

## Testing & Tooling
- Run all fast tests: `pytest tests -q`
- Development linting (optional but recommended): install [ruff](https://github.com/astral-sh/ruff) and [black](https://github.com/psf/black).
- Coverage focus: ≥80% for touched files. Tests live under `tests/` and include agent policy, simulator motion helpers, and failure fallbacks.

## How the Pieces Talk
1. **Vapi** sends `{ transcript }` to `/robot_action` when it hears a robot intent.
2. The **agent** queries Neo4j via `scene_query(color)` to ensure the block exists.
3. If found, it calls `robot_pick(color)` which hits the **sim** `/pick` endpoint.
4. The sim runs staged IK moves, closes the gripper with a fixed constraint, lifts the cube, and pushes a sync to the **graph** service so Neo4j stays current.
5. A short confirmation is returned to Vapi (or your curl client).

## Troubleshooting Tips
- **IK failed:** ensure the arm starts in home pose (restart the sim) and that blocks are within reachable workspace (≈60 cm in front of base).
- **GUI missing in Docker:** confirm `DISPLAY` is exported and `xhost` allows connections; check `docker inspect sim` to ensure `HEADLESS=false`.
- **Neo4j auth errors:** if you change the default password in the container, update `.env` and restart the agent/graph services.
- **Voice latency:** when using an external provider (OpenAI/Anthropic) set the corresponding API key and reduce background noise for cleaner transcripts.

## Contributing
See `AGENTS.md` for detailed automation guidelines, safety constraints, and the hack-day backlog. Highlight: next major feature is the `/place` endpoint with collision-safe release.
