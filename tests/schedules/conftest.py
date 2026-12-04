"""Offline quantum device for the schedule tests.

The device is a qsea device JSON (``qsea.device.load_quantum_device``) with its hardware config: two transmons and
their iSWAP edge. Schedules compile all the way to Q1ASM with it; no instrument is contacted. It is the device folder
named by ``QSEA_DEVICE_DIR`` (a real device, kept outside this repository) or else the example device in
``examples/device/`` (made-up values).
"""

from __future__ import annotations

import types

import pytest

from qsea.device import EXAMPLE_DEVICE_DIR, device_dir

DEVICE_DIR = device_dir() or EXAMPLE_DEVICE_DIR
DEVICE = DEVICE_DIR / "quantum_device.json"
HARDWARE_CONFIG = DEVICE_DIR / "hardware_config.json"


def build_device():
    """QuantumDevice with the device file's elements, iSWAP edge and hardware config. Returns (device, [q1, q2], edge)."""
    from qsea.device import load_hardware_config, load_quantum_device

    if not DEVICE.exists() or not HARDWARE_CONFIG.exists():
        pytest.skip(f"device files not available ({DEVICE}, {HARDWARE_CONFIG}); check QSEA_DEVICE_DIR")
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
