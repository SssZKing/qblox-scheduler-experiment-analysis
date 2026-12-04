"""Offline quantum device for the schedule tests.

The device is a qsea device JSON (``qsea.device.load_quantum_device``) with its hardware config: two transmons and
their iSWAP edge. Schedules compile all the way to Q1ASM with it; no instrument is contacted. By default these are the
repository's ``configs/quantum_device.json`` and ``configs/hardware_config.json``; ``QSEA_DEVICE`` and
``QSEA_HARDWARE_CONFIG`` point to other files (e.g. the device's own, kept outside this repository).
"""

from __future__ import annotations

import os
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DEVICE = Path(os.environ.get("QSEA_DEVICE", ROOT / "configs" / "quantum_device.json"))
HARDWARE_CONFIG = Path(os.environ.get("QSEA_HARDWARE_CONFIG", ROOT / "configs" / "hardware_config.json"))


def build_device():
    """QuantumDevice with the device file's elements, iSWAP edge and hardware config. Returns (device, [q1, q2], edge)."""
    from qsea.device import load_hardware_config, load_quantum_device

    if not DEVICE.exists() or not HARDWARE_CONFIG.exists():
        pytest.skip(f"device files not available ({DEVICE}, {HARDWARE_CONFIG}); set QSEA_DEVICE / QSEA_HARDWARE_CONFIG")
    qd = load_quantum_device(DEVICE)
    qd.hardware_config = load_hardware_config(HARDWARE_CONFIG)
    edge = next(iter(qd.edges.values()))
    return qd, [qd.get_element(edge.parent_element_name), qd.get_element(edge.child_element_name)], edge


@pytest.fixture(scope="module")
def device():
    """(quantum_device, qubit1, qubit2, edge) built from the device files."""
    qd, (q1, q2), edge = build_device()
    return types.SimpleNamespace(qd=qd, q1=q1, q2=q2, edge=edge)


@pytest.fixture(autouse=True)
def _reset_settings():
    """Every test starts and ends with the default knobs."""
    from qsea.schedules import settings

    settings.reset()
    yield
    settings.reset()
