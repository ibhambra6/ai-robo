"""Unit tests for motion helper utilities in the simulator."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if "pybullet" not in sys.modules:
    pybullet_stub = ModuleType("pybullet")
    pybullet_stub.DIRECT = 0
    pybullet_stub.GUI = 1
    pybullet_stub.POSITION_CONTROL = 2
    pybullet_stub.JOINT_FIXED = 7
    pybullet_stub.COV_ENABLE_GUI = 0
    pybullet_stub.COV_ENABLE_SHADOWS = 0
    pybullet_stub.COV_ENABLE_WIREFRAME = 0

    def _zero(*_args, **_kwargs):
        return 0

    def _true(*_args, **_kwargs):
        return True

    def _quat(_vec):
        return (0.0, 0.0, 0.0, 1.0)

    pybullet_stub.connect = _zero
    pybullet_stub.setAdditionalSearchPath = lambda *_args, **_kwargs: None
    pybullet_stub.setGravity = lambda *_args, **_kwargs: None
    pybullet_stub.configureDebugVisualizer = lambda *_args, **_kwargs: None
    pybullet_stub.setRealTimeSimulation = lambda *_args, **_kwargs: None
    pybullet_stub.loadURDF = lambda *_args, **_kwargs: 1
    pybullet_stub.getQuaternionFromEuler = _quat
    pybullet_stub.isConnected = _true
    pybullet_stub.stepSimulation = lambda *_args, **_kwargs: None
    pybullet_stub.setJointMotorControl2 = lambda *_args, **_kwargs: None
    pybullet_stub.getNumJoints = lambda *_args, **_kwargs: 11
    pybullet_stub.calculateInverseKinematics = lambda *_args, **_kwargs: [0.0] * 7
    pybullet_stub.resetJointState = lambda *_args, **_kwargs: None
    pybullet_stub.createConstraint = lambda *_args, **_kwargs: 1
    pybullet_stub.removeConstraint = lambda *_args, **_kwargs: None
    pybullet_stub.disconnect = lambda *_args, **_kwargs: None

    sys.modules["pybullet"] = pybullet_stub

if "pybullet_data" not in sys.modules:
    pybullet_data_stub = ModuleType("pybullet_data")
    pybullet_data_stub.getDataPath = lambda: ""
    sys.modules["pybullet_data"] = pybullet_data_stub

from sim import sim_server


class PyBulletStub:
    """Minimal stub of the pybullet module for goto_cartesian tests."""

    POSITION_CONTROL = 1

    def __init__(self, joint_count: int, solution: list[float]):
        self._joint_count = joint_count
        self._solution = solution
        self.calls: list[tuple[int, float]] = []
        self.last_orientation: tuple[float, float, float, float] | None = None

    def calculateInverseKinematics(self, *args, **kwargs):  # noqa: N802
        orientation = kwargs.get("targetOrientation")
        if len(args) >= 4:
            orientation = args[3]
        self.last_orientation = orientation
        return self._solution

    def getNumJoints(self, _robot):  # noqa: N802
        return self._joint_count

    def setJointMotorControl2(self, _robot, joint, _mode, targetPosition, force):  # noqa: N802, D401
        self.calls.append((joint, targetPosition, force))


@pytest.fixture(autouse=True)
def _fake_context(monkeypatch: pytest.MonkeyPatch):
    class _DummyLock:
        def __enter__(self):  # noqa: D401
            return None

        def __exit__(self, _exc_type, _exc, _tb):  # noqa: D401
            return False

    monkeypatch.setattr(sim_server, "robot", SimpleNamespace())
    monkeypatch.setattr(sim_server, "EEF_LINK", 11)
    monkeypatch.setattr(sim_server, "physics_lock", _DummyLock())
    monkeypatch.setattr(sim_server, "run_on_physics_thread", lambda fn: fn())
    monkeypatch.setattr(sim_server.time, "sleep", lambda _t: None)


def test_goto_cartesian_uses_available_joints(monkeypatch: pytest.MonkeyPatch) -> None:
    solution = [0.1] * 7  # IK returns fewer joints than robot has
    stub = PyBulletStub(joint_count=11, solution=solution)
    monkeypatch.setattr(sim_server, "p", stub)

    ok = sim_server.goto_cartesian((0.5, 0.0, 0.2), steps=2)

    assert ok is True
    # Only 7 * 2 calls should be made (steps x solution length)
    assert len(stub.calls) == len(solution) * 2
    assert all(joint < len(solution) for joint, *_ in stub.calls)


def test_goto_cartesian_handles_empty_solution(monkeypatch: pytest.MonkeyPatch) -> None:
    stub = PyBulletStub(joint_count=11, solution=[])
    monkeypatch.setattr(sim_server, "p", stub)

    ok = sim_server.goto_cartesian((0.5, 0.0, 0.2))

    assert ok is False


def test_goto_cartesian_passes_orientation(monkeypatch: pytest.MonkeyPatch) -> None:
    solution = [0.1] * 7
    stub = PyBulletStub(joint_count=11, solution=solution)
    monkeypatch.setattr(sim_server, "p", stub)

    quat = (0.0, 0.0, 0.0, 1.0)
    ok = sim_server.goto_cartesian((0.4, 0.1, 0.3), steps=1, orientation=quat)

    assert ok is True
    assert stub.last_orientation == quat
