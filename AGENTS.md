
# AGENTS.md — Voice → Robotic Arm (PyBullet) Project

> **Audience:** AI coding agents and human maintainers.  
> **Contract:** Items labeled **MUST** are mandatory; **SHOULD** are strong recommendations; **MAY** are optional.

This file defines how AI agents should generate, modify, test, and submit code for this repository. It encodes safety rules for robotic control, coding standards, and workflow expectations so agents can act autonomously without breaking the demo.

---

## 1) Project Overview

**Goal:** A voice interface (**Vapi**) routes user commands to a reasoning layer (**Strands Agents**) that validates intent against a scene graph (**Neo4j**) and, if valid, commands a simulated robot arm in **PyBullet** to execute pick/place actions.

**High-level flow:**

```
User speech → Vapi (STT/LLM/TTS) → webhook → Strands Agent (tools + policy)
→ Neo4j scene validation → PyBullet sim service → GUI arm motion → status back to user
```

**Domain terms:**

- **Scene Graph**: A graph of objects in-frame tracked in Neo4j (nodes labeled `Object`, properties: `id`, `color`, `x`,`y`,`z`).  
- **Sim Service**: FastAPI service wrapping PyBullet with REST endpoints (`/spawn`, `/objects`, `/pick` and future `/place`).  
- **Agent Tools**: Strands `@tool` functions used by the agent to query scene existence and call sim actions.  
- **Robot-agnostic**: Code paths that work for different URDF arms by switching config (`agent/config.yaml`).

**Repository layout (authoritative):**
```
agent/        # Strands agent + FastAPI webhook (/robot_action)
graph/        # Neo4j helpers (scene sync)
sim/          # PyBullet GUI + endpoints (spawn, list, pick; add place)
vapi/         # Assistant prompt and integration notes
assets/       # Optional extra URDFs or resources
README.md     # Human quickstart
AGENTS.md     # This file (rules for agents)
```

---

## 2) Setup & Build Instructions (Agent-Executable)

**Compose-first (MUST for hack day):** Prefer `docker compose up -d` to run Neo4j, sim (headless), agent, and graph sync. GUI runs locally if desired.

Agents **MUST** follow exactly unless the task specifies a different environment.

```bash
# Python env
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

# Neo4j (dev via Docker)
docker compose up -d neo4j
# (Optional) change the default password and update .env

# Start PyBullet sim (GUI pops up)
python sim/sim_server.py

# Seed demo objects (in a separate terminal)
curl -X POST localhost:8001/spawn -H 'content-type: application/json' -d '{"color":"red"}'
curl -X POST localhost:8001/spawn -H 'content-type: application/json' -d '{"color":"green","xyz":[0.55,0.10,0.02]}'
curl -X POST localhost:8001/spawn -H 'content-type: application/json' -d '{"color":"blue","xyz":[0.55,-0.10,0.02]}'
python graph/seed.py

# Start Strands agent webhook
uvicorn agent.main:app --reload --port 8010
```

**Runtime profiles:**

- **DEV (default):** Simulation only. No real hardware.  
- **VOICE-ON:** Vapi Assistant configured with a Custom Tool `robot_action` → webhook `http://localhost:8010/robot_action`.  
- **LOCAL LLM (optional):** Set `STRANDS_MODEL_PROVIDER=ollama` and `OLLAMA_MODEL=<model>` in `.env`.

---

## 3) External Dependencies & Environment Variables

**Push-based graph sync:** sim will POST to `GRAPH_SYNC_URL` after spawns/picks. A small `graph` service exposes `/sync` to rebuild Neo4j from sim.

Agents **MUST** read required env vars from `.env`. Never hard-code secrets.

| Variable | Required | Default | Purpose |
|---------:|:--------:|:-------:|---------|
| `NEO4J_URI` | yes | `bolt://localhost:7687` | Neo4j Bolt endpoint |
| `NEO4J_USER` | yes | `neo4j` | Neo4j username |
| `NEO4J_PASS` | yes | `o_Lur4pr2NW5oD1Y2KlTKNOMMMSwKT4neYHFoXN8Pao` | Neo4j password |
| `SIM_URL` | yes | `http://localhost:8001` | Sim service base URL |
| `STRANDS_MODEL_PROVIDER` | no | *(impl default)* | `openai`, `anthropic`, `ollama`, etc. |
| Provider-specific keys | when applicable | — | e.g., `OPENAI_API_KEY` |

**Hardware/Simulation APIs:**  
- **PyBullet**: IK via `calculateInverseKinematics`; position-control joints; simple gripper finger indices.  
- **Neo4j**: Cypher queries via official Python driver.  
- **Vapi**: Assistant (voice) with Custom Tool → webhook POST payload `{ transcript: string }`.

---

## 4) APIs & Contracts (Authoritative for Code Generation)

**Sim Service (FastAPI)**

- `POST /spawn` → body `{ "color": "red", "xyz": [x,y,z]? }` → returns `{ ok, id }`  
- `GET /objects` → returns `[{ id, color, position:[x,y,z] }]`  
- `POST /pick` → body `{ "color": "red" }` → returns `{ ok: true }` or `{ ok:false, reason:"not_found" }`  
- `POST /place` → **to be implemented** (see Backlog).

**Strands Agent Webhook**

- `POST /robot_action` (agent/main.py)  
  - body `{ "transcript": "pick up the red block" }`  
  - agent policy: call `scene_query(color)`; if found, call `robot_pick(color)` and return a short confirmation; else, refuse politely.

**Agent Tools** (agent/tools.py)

- `scene_query(color:str) -> { id,color,x,y,z } | {}`  
- `robot_pick(color:str) -> { ok, ... }`

**Vapi Custom Tool**

- Name: `robot_action`  
- Webhook: `http://localhost:8010/robot_action`  
- Behavior: Only call for robot-relevant intents; otherwise converse normally.

---

## 5) Code Style & Architectural Guidelines

**Python Standard:** 3.10+; type-annotate all new functions.  
**Formatting:** Use `black` (default line length) and `ruff` if present.  
**Imports:** absolute, sorted; no star imports.  
**Directory ownership:**

- `sim/`: physics setup, URDF loading, endpoints invoking IK and gripper control. Keep grasp logic simple and readable.  
- `agent/`: Strands tool definitions and webhook policies only—**no physics here**.  
- `graph/`: Neo4j data sync and small utilities. No business logic.

**Naming:** snake_case for functions/vars; PascalCase for classes; module names are short and specific.  
**Docstrings:** Google-style or NumPy-style.  
**Logging:** Use `logging` module; include event codes like `SIM_PICK_START`, `SIM_PICK_DONE`, `AGENT_REFUSAL`.  
**Errors:** Raise explicit exceptions in service layers; return structured JSON with `ok:false` and `reason` in HTTP routes.

**Architecture rules (MUST):**

1. **Separation of concerns:** No Neo4j queries inside `sim/` (HTTP push to `/sync` is allowed). No PyBullet calls inside `agent/`.  
2. **Idempotent tools:** Calling the same tool twice should not corrupt state; prefer upserts and guards.  
3. **Robot-agnostic config:** All arm-specific indices live in `agent/config.yaml` and/or `sim` constants—centralize and reference from one place.

---

## 6) Testing Protocols

**Framework:** `pytest`. Agents **MUST** add tests for any new behavior.  
**Coverage target:** **≥ 80%** statement coverage for changed lines/files.  
**How to run:**

```bash
pytest -q
pytest --cov=.
```

**Required test categories:**

- **Unit:** tool functions (`scene_query`, `robot_pick`) using a Neo4j test container or fakes.  
- **Integration:** sim endpoints (`/spawn`, `/objects`, `/pick`). Use a real PyBullet GUI if possible; otherwise headless where supported.  
- **Policy tests:** verify refusal on unknown colors; ensure the agent calls tools exactly once for happy path.  
- **Security tests:** assert no action occurs when required env vars are missing or malformed.

Agents **SHOULD** include fixtures for: seeded Neo4j, seeded sim objects, temp `.env` overrides.

---

## 7) Security & Compliance

- **Secrets:** **MUST NOT** hard-code keys. Read from env; support `.env`.  
- **Auth (future):** when adding external endpoints, include an `X-API-Key` header gate; reject unauthorized.  
- **Least privilege:** Only expose the endpoints required for the demo.  
- **PII:** Do not log raw user audio/text beyond what’s needed for debugging; redact in logs where possible.  
- **OWASP hygiene:** Input validation on all HTTP bodies; enforce types with Pydantic models.  
- **Safety gate:** All motion commands **MUST** be blocked unless the runtime profile is `DEV` (simulation).

---

## 8) Agent Safety / Behavior Checklists

Before executing any motion command, agents **MUST**:

1. Validate target existence: `scene_query(color)` returns a record.  
2. Ensure **simulation mode** (DEV) is active.  
3. Use a staged trajectory: approach → descend → grip → lift.  
4. Handle negatives: if not found, **refuse** and return `"I don't see a <color> block."`  
5. Keep responses **short** and avoid promises.

When adding new actions (e.g., place), agents **MUST** include: collision-safe approach, object frame consistency, and lift after release.

---

## 9) Pull Requests & Contribution Workflow

1. Create a branch: `feat/<short-name>` or `fix/<short-name>`.  
2. Implement code + tests + docs (README/AGENTS.md updates as needed).  
3. Lint & format: `ruff . && black .` (if available).  
4. **Definition of Done (PR checklist):**
   - [ ] All tests pass locally (`pytest -q`, coverage ≥ 80%).  
   - [ ] No secrets in code or git history.  
   - [ ] Updated `README.md` and/or `AGENTS.md` if behavior changed.  
   - [ ] Demo script in PR description if user-facing.  
5. Open PR with a brief summary and a 30–60s screen capture for UX changes.

Commit message convention (SHOULD):
```
feat(sim): add /place endpoint with top-down release
test(agent): refusal when object color not present
docs: expand Vapi setup instructions
```

---

## 10) Domain-Specific Instructions (Robotics)

- **Units:** meters, seconds, radians.  
- **IK:** Prefer PyBullet `calculateInverseKinematics` with a gentle approach path and minimal jerk (simple linear interpolation is OK for demo).  
- **Gripper:** Panda finger joints are `[9,10]` by default—confirm via config for other arms.  
- **Object colors:** Restrict to a known set (`red`, `green`, `blue`, `white`) unless expanded; add synonyms only if mapped.  
- **Robot configs:** Keep all arm-specific indices and URDF paths in `agent/config.yaml`. Adding a new arm **MUST** include an example spawn and a passing pick test.

---

## 11) Structured Task Templates (for AI Agents)

**Template A — Implement /place endpoint (sim)**

- **Goal:** Add `POST /place` to put the currently grasped object at a target position.  
- **Files to change:** `sim/sim_server.py` (new endpoint + motion), `README.md` (usage), tests under `tests/sim/test_place.py`.  
- **Acceptance:**
  - Call `POST /place` with body `{ "xyz": [0.6,0.0,0.02] }` places object within ±2cm.  
  - Returns `{ ok:true }` on success; `{ ok:false, reason }` on failure.  
  - Policy: lift → move above target → descend → open gripper → retreat.  
- **Safety:** refuse if nothing is grasped.

**Template B — Multi-arm config (robot-agnostic)**

- **Goal:** Support an additional URDF (e.g., KUKA iiwa).  
- **Files:** `agent/config.yaml`, `sim/sim_server.py` (load alt URDF via flag), `README.md`.  
- **Acceptance:** both Panda and iiwa can `spawn` cubes and `pick` by color with identical API; a `pytest` param tests both configs.

**Template C — Agent refusal robustness**

- **Goal:** Improve intent parsing with strict tool-calling rules.  
- **Files:** `agent/main.py` (system prompt), `agent/tools.py` (add `colors_available`), tests `tests/agent/test_policy.py`.  
- **Acceptance:** “pick yellow” → refusal; “what time is it?” → no tool call; “pick red” → tool calls once.

---

## 12) Observability & Telemetry (MAY)

- Add structured logs JSON with fields: `ts`, `svc`, `evt`, `user_id?`, `corr_id`, `payload_size`.  
- Provide a `/healthz` endpoint in each service.  
- Print the active robot config on startup.

---

## 13) Failure Handling

- Retries: network calls to sim/graph **SHOULD** use 3 retries with backoff.  
- Timeouts: HTTP calls default **≤ 5s**; abort with `{ ok:false, reason:"timeout" }`.  
- Partial failure: refuse actions if any dependency is unavailable; never attempt “best guess” motion.

---

## 14) Backlog (Ordered for Hack Day)

1. **/place** endpoint (sim) — see Template A.  
2. **`colors_available` tool** returning a deduped list from Neo4j.  
3. **Synonym map** (e.g., “crimson” → red) with explicit table in Neo4j.  
4. **Second arm config** and param tests (Template B).  
5. **Policy tests** for strict refusal and single-call tool usage (Template C).

---

## 15) Glossary

- **LLM**: Large Language Model.  
- **STT/TTS**: Speech-to-Text / Text-to-Speech.  
- **URDF**: Unified Robot Description Format.  
- **EEF**: End-effector (tool) link.  
- **IK**: Inverse Kinematics.

---

## 16) Change Log (keep short)

- v0.1.0: Initial AGENTS.md with safety gates, APIs, tasks, and test requirements.
