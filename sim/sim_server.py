
import math
import queue
import threading
import time
import os
import logging
import yaml
from typing import Any, Callable, Tuple
from fastapi import FastAPI
from pydantic import BaseModel
import uvicorn
import pybullet as p
import pybullet_data
import requests

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("sim")

HEADLESS = os.environ.get("HEADLESS", "false").lower() in ("1", "true", "yes")
GRAPH_SYNC_URL = os.environ.get("GRAPH_SYNC_URL")  # optional HTTP endpoint to push-sync scene
shutdown_event = threading.Event()
physics_lock = threading.RLock()
command_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
physics_thread_ident: int | None = None

# Load robot config
CONFIG_PATH = os.environ.get("ROBOT_CONFIG", "/app/agent_config.yaml")
if not os.path.exists(CONFIG_PATH):
    # fall back to local repo if running outside container
    alt = os.path.join(os.path.dirname(__file__), "..", "agent", "config.yaml")
    CONFIG_PATH = alt if os.path.exists(alt) else CONFIG_PATH

with open(CONFIG_PATH, "r") as f:
    cfg = yaml.safe_load(f)

ROBOT_URDF = cfg["robot"]["urdf"]
EEF_LINK = int(cfg["robot"]["eef_link_index"])
FINGER_JOINTS = [int(i) for i in cfg["robot"]["finger_joint_indices"]]
HOME_JOINTS = [float(q) for q in cfg["robot"].get("home_q", [])]
APPROACH_ORIENTATION = cfg["robot"].get("tool_down_orientation")
if isinstance(APPROACH_ORIENTATION, list):
    APPROACH_ORIENTATION = tuple(float(v) for v in APPROACH_ORIENTATION)

app = FastAPI()

# Physics and world initialization
conn_mode = p.DIRECT if HEADLESS else p.GUI
log.info("Connecting to PyBullet in %s mode", "HEADLESS" if HEADLESS else "GUI")

try:
    physics = p.connect(conn_mode)
    if physics < 0:
        raise RuntimeError("Failed to connect to PyBullet")
    
    p.setAdditionalSearchPath(pybullet_data.getDataPath())
    p.setGravity(0, 0, -9.81)
    
    # Configure GUI if not headless
    if not HEADLESS:
        p.configureDebugVisualizer(p.COV_ENABLE_GUI, 1)
        p.configureDebugVisualizer(p.COV_ENABLE_SHADOWS, 1)
        p.configureDebugVisualizer(p.COV_ENABLE_WIREFRAME, 0)

    with physics_lock:
        p.setRealTimeSimulation(0)
    
    # Load environment
    plane = p.loadURDF("plane.urdf")
    if plane < 0:
        raise RuntimeError("Failed to load plane.urdf")
    
    # Load robot
    ROBOT_START_POS = [0, 0, 0]
    ROBOT_START_ORN = p.getQuaternionFromEuler([0, 0, 0])
    robot = p.loadURDF(ROBOT_URDF, ROBOT_START_POS, ROBOT_START_ORN, useFixedBase=True)
    if robot < 0:
        raise RuntimeError(f"Failed to load robot URDF: {ROBOT_URDF}")

    log.info("Loaded URDF: %s (EEF_LINK=%s, FINGERS=%s)", ROBOT_URDF, EEF_LINK, FINGER_JOINTS)

    if APPROACH_ORIENTATION is None:
        # Default to pointing Z- down, gripper fingers horizontal
        default_down = p.getQuaternionFromEuler([math.pi, 0.0, math.pi / 2.0])
        APPROACH_ORIENTATION = default_down

    if HOME_JOINTS:
        arm_joint_indices = range(min(len(HOME_JOINTS), p.getNumJoints(robot)))
        with physics_lock:
            for idx, angle in zip(arm_joint_indices, HOME_JOINTS, strict=False):
                p.resetJointState(robot, idx, angle)
                p.setJointMotorControl2(
                    robot,
                    idx,
                    p.POSITION_CONTROL,
                    targetPosition=angle,
                    force=200,
                )
            for finger in FINGER_JOINTS:
                p.resetJointState(robot, finger, 0.04)
                p.setJointMotorControl2(
                    robot,
                    finger,
                    p.POSITION_CONTROL,
                    targetPosition=0.04,
                    force=50,
                )
        log.info("Applied home configuration to %s joints", len(HOME_JOINTS))

except Exception as e:
    log.error("Failed to initialize PyBullet: %s", e)
    raise

# Object registry: map color -> body unique id
objects = {}
held_constraint: int | None = None
held_color: str | None = None

class SpawnReq(BaseModel):
    color: str
    xyz: Tuple[float, float, float] = (0.6, 0.0, 0.02)

class PickReq(BaseModel):
    color: str

def _drain_commands(block: bool = False, timeout: float = 0.01) -> None:
    """Run all pending commands on the physics client."""
    while not shutdown_event.is_set():
        try:
            if block:
                command = command_queue.get(timeout=timeout)
            else:
                command = command_queue.get_nowait()
        except queue.Empty:
            break
        command()


def simulation_loop_headless(step_hz: float = 240.0) -> None:
    """Continuously step the physics world in headless mode."""
    global physics_thread_ident
    physics_thread_ident = threading.get_ident()
    delay = 1.0 / step_hz if step_hz > 0 else 0.004
    log.info("Headless simulation loop started")
    try:
        while not shutdown_event.is_set():
            _drain_commands(block=True, timeout=delay)
            if not p.isConnected():
                time.sleep(0.05)
                continue
            with physics_lock:
                p.stepSimulation()
            time.sleep(delay)
    except Exception as e:
        log.error("Simulation loop error: %s", e)
    finally:
        log.info("Simulation loop exiting")


sim_thread: threading.Thread | None = None
if HEADLESS:
    sim_thread = threading.Thread(target=simulation_loop_headless, name="sim-loop", daemon=True)
    sim_thread.start()
    log.info("Started physics simulation loop thread")
else:
    physics_thread_ident = threading.get_ident()
    with physics_lock:
        p.setRealTimeSimulation(1)
    log.info("GUI mode - main thread drives PyBullet")


def run_on_physics_thread(func: Callable[[], Any]) -> Any:
    """Execute a callable on the physics thread and return its result."""
    if threading.get_ident() == physics_thread_ident:
        return func()

    result: dict[str, Any] = {}
    done = threading.Event()

    def command() -> None:
        try:
            result["value"] = func()
        except Exception as exc:
            result["error"] = exc
        finally:
            done.set()

    command_queue.put(command)
    while not done.wait(timeout=0.01):
        if not HEADLESS:
            _drain_commands(block=False)

    if "error" in result:
        raise result["error"]
    return result.get("value")

def push_sync():
    if not GRAPH_SYNC_URL:
        return
    try:
        requests.post(GRAPH_SYNC_URL, json={}, timeout=5)
        log.info("Pushed scene sync to %s", GRAPH_SYNC_URL)
    except Exception as e:
        log.warning("Graph sync failed: %s", e)

def set_fingers(opening: float = 0.04):
    def op() -> None:
        with physics_lock:
            for j in FINGER_JOINTS:
                p.setJointMotorControl2(
                    robot,
                    j,
                    p.POSITION_CONTROL,
                    targetPosition=opening,
                    force=120,
                )

    run_on_physics_thread(op)


def release_grasp() -> None:
    """Remove any active constraint holding an object to the gripper."""

    global held_constraint, held_color

    def op() -> None:
        if held_constraint is not None:
            if p.isConnected():
                p.removeConstraint(held_constraint)

    if held_constraint is not None:
        run_on_physics_thread(op)
    held_constraint = None
    held_color = None


def attach_grasp(body_id: int, color: str) -> None:
    """Create a fixed constraint between the gripper and a grasped object."""

    global held_constraint, held_color

    def op() -> None:
        global held_constraint
        if held_constraint is not None:
            if p.isConnected():
                p.removeConstraint(held_constraint)
        held_constraint = p.createConstraint(
            parentBodyUniqueId=robot,
            parentLinkIndex=EEF_LINK,
            childBodyUniqueId=body_id,
            childLinkIndex=-1,
            jointType=p.JOINT_FIXED,
            jointAxis=(0.0, 0.0, 0.0),
            parentFramePosition=(0.0, 0.0, 0.0),
            childFramePosition=(0.0, 0.0, 0.0),
        )

    run_on_physics_thread(op)
    held_color = color

def goto_cartesian(
    target: Tuple[float, float, float],
    *,
    steps: int = 1,
    orientation: Tuple[float, float, float, float] | None = None,
) -> bool:
    def op() -> bool:
        try:
            with physics_lock:
                if orientation is None:
                    q = p.calculateInverseKinematics(robot, EEF_LINK, target)
                else:
                    q = p.calculateInverseKinematics(
                        robot, EEF_LINK, target, orientation
                    )
                if not isinstance(q, (list, tuple)):
                    return False
                n_j = p.getNumJoints(robot)
                controlled = min(len(q), n_j)
                if controlled == 0:
                    return False
                for _ in range(steps):
                    for j in range(controlled):
                        p.setJointMotorControl2(
                            robot,
                            j,
                            p.POSITION_CONTROL,
                            q[j],
                            force=200,
                        )
                    time.sleep(0.02)
            return True
        except Exception as err:  # pylint: disable=broad-except
            log.error("IK failure for target %s: %s", target, err)
            return False

    return bool(run_on_physics_thread(op))

@app.get("/healthz")
def healthz():
    return {"ok": True, "headless": HEADLESS}

@app.get("/objects")
def list_objects():
    def op() -> list[dict[str, Any]]:
        data = []
        with physics_lock:
            for color, bid in objects.items():
                pos, _ = p.getBasePositionAndOrientation(bid)
                data.append({"id": bid, "color": color, "position": pos})
        return data

    return run_on_physics_thread(op)

@app.post("/spawn")
def spawn(req: SpawnReq):
    color = req.color.lower()
    rgba = {
        "red":   [1, 0, 0, 1],
        "green": [0, 1, 0, 1],
        "blue":  [0, 0, 1, 1],
        "white": [1, 1, 1, 1],
    }.get(color, [1, 1, 1, 1])

    def op() -> int:
        with physics_lock:
            vis = p.createVisualShape(
                p.GEOM_BOX,
                halfExtents=[0.02, 0.02, 0.02],
                rgbaColor=rgba,
            )
            col = p.createCollisionShape(p.GEOM_BOX, halfExtents=[0.02, 0.02, 0.02])
            bid = p.createMultiBody(
                baseMass=0.05,
                baseCollisionShapeIndex=col,
                baseVisualShapeIndex=vis,
                basePosition=list(req.xyz),
            )
            objects[color] = bid
            return bid

    bid = int(run_on_physics_thread(op))
    log.info("Spawned %s cube at %s (id=%s)", color, req.xyz, bid)

    # Push-based graph sync
    push_sync()
    return {"ok": True, "id": bid}

@app.post("/pick")
def pick(req: PickReq):
    color = req.color.lower()
    def get_pose() -> tuple[int, Tuple[float, float, float]]:
        with physics_lock:
            bid = objects[color]
            pos, _ = p.getBasePositionAndOrientation(bid)
            return int(bid), pos

    try:
        bid, pos = run_on_physics_thread(get_pose)
    except KeyError:
        log.info("Pick requested for missing color: %s", color)
        return {"ok": False, "reason": "not_found"}

    # Ensure previous grasp is released and gripper open before approaching
    release_grasp()
    set_fingers(0.05)
    time.sleep(0.2)

    # Approach, descend, close gripper, and lift
    approach = (pos[0], pos[1], pos[2] + 0.18)
    if not goto_cartesian(approach, steps=10, orientation=APPROACH_ORIENTATION):
        return {"ok": False, "reason": "ik_failed"}
    if not goto_cartesian(
        (pos[0], pos[1], pos[2] + 0.01), steps=12, orientation=APPROACH_ORIENTATION
    ):
        return {"ok": False, "reason": "ik_failed"}
    set_fingers(0.0)  # close
    time.sleep(0.3)
    attach_grasp(bid, color)
    if not goto_cartesian(
        (pos[0], pos[1], pos[2] + 0.25), steps=12, orientation=APPROACH_ORIENTATION
    ):
        return {"ok": False, "reason": "ik_failed"}
    time.sleep(0.2)

    log.info("Picked %s cube", color)
    push_sync()
    return {"ok": True}

def build_server() -> uvicorn.Server:
    """Create a uvicorn server instance with common configuration."""
    port = int(os.getenv("SIM_PORT", "8001"))
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_level="info")
    return uvicorn.Server(config)


def start_server_thread(server: uvicorn.Server) -> threading.Thread:
    """Launch uvicorn in a dedicated thread so the GUI stays responsive."""

    def worker() -> None:
        server.install_signal_handlers = lambda: None
        server.run()

    thread = threading.Thread(target=worker, name="uvicorn-server")
    thread.start()
    return thread


@app.on_event("shutdown")
def on_shutdown() -> None:
    log.info("Shutdown event triggered")
    shutdown_event.set()
    if sim_thread and sim_thread.is_alive():
        sim_thread.join(timeout=2.0)
    with physics_lock:
        if p.isConnected():
            p.disconnect()


if __name__ == "__main__":
    server = build_server()
    if HEADLESS:
        log.info("Starting server in headless mode")
    else:
        log.info("Starting server in GUI mode - PyBullet window will stay open")
    server_thread = start_server_thread(server)
    try:
        while server_thread.is_alive() and not shutdown_event.is_set():
            if not HEADLESS:
                _drain_commands(block=False)
            time.sleep(0.01)
    except KeyboardInterrupt:
        log.info("Shutting down...")
    finally:
        shutdown_event.set()
        server.should_exit = True
        server.force_exit = True
        server_thread.join(timeout=5.0)
        if sim_thread and sim_thread.is_alive():
            sim_thread.join(timeout=2.0)
        with physics_lock:
            if p.isConnected():
                p.disconnect()
