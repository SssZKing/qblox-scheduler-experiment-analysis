"""Reference side of ``compare_schedules.py`` and ``compare_hardware.py``: qqea with quantify-scheduler.

Runs in the ``qblox_env`` stack (Python 3.9, see ``tests/schedules/reference/README.md``) and imports
nothing from qsea. It loads qqea's own ``tools/compare_schedules.py`` from a qqea checkout and sets
it up like qsea's tool:

- every case starts from the default run-time knobs (``qqea.schedules.settings.reset()``, v0.2.0);
- ``qubit1`` and ``qubit2`` get an e-f pulse (``rxy12``) with ``EF_PARAMS``: qqea 4de2850's
  module defaults ``E2F_G_AMP``/``E2F_DURATION``, which v0.2.0 replaced by the element's ``rxy12``;
- the TWPA compile pass is installed (``install_twpa_measure``, v0.2.0), as ``make_agent`` does;
- the fake instrument coordinator gets ``stop()`` (v0.2.0's runners call it) and returns
  ``acq`` from ``retrieve_acquisition`` when a case sets one;
- the cases added for v0.2.0 (``compare_schedules.v020_cases``) are appended.

A device is given as a qsea device JSON (``quantum_device.json``, and ``hardware_config.json``):
:func:`snapshot_from_configs` turns it back into the dataset-snapshot form qqea's tool reads
(``measure.acq_label`` -> ``acq_channel``, ``rxy.beta`` -> ``motzoi``, the reverse of
``qsea.device.quantum_device_from_snapshot``), so the instruments' snapshot is not needed.
"""

from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# qqea 4de2850's E2F_G_AMP / E2F_DURATION (schedules/single_qubit.py)
EF_PARAMS = {"amp180": 0.28971234624362635, "duration": 400e-9}
EF_QUBITS = ("qubit1", "qubit2")
QQEA_HARDWARE_CONFIG_TYPE = "quantify_scheduler.backends.qblox_backend.QbloxHardwareCompilationConfig"
DRAG_NR_SIGMA = 4


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def snapshot_from_configs(device_json, hardware_json=None) -> dict:
    """A dataset snapshot (``{"instruments": ...}``) with the parameters of a qsea device JSON."""
    with open(device_json) as f:
        device = json.load(f)
    instruments = {}
    for name, element in device["elements"].items():
        subs = {}
        for sub_name, sub in element.items():
            if not isinstance(sub, dict):
                continue
            params = {}
            for p, value in sub.items():
                if p == "name":
                    continue
                if (sub_name, p) == ("measure", "acq_label"):
                    p = "acq_channel"
                elif (sub_name, p) == ("rxy", "beta"):
                    p, value = "motzoi", value / (sub["duration"] / (2 * DRAG_NR_SIGMA))
                elif sub_name == "measure" and p.startswith("acq_weights_") and value is None:
                    value = []
                params[p] = {"value": value}
            subs[sub_name] = {"parameters": params}
        instruments[name] = {"submodules": subs}
    for name, edge in device["edges"].items():
        iswap = {p: {"value": v} for p, v in edge["iswap"].items() if p != "name"}
        instruments[name] = {"submodules": {"iswap": {"parameters": iswap}}}
    qd_params = {"elements": {"value": list(device["elements"])}, "edges": {"value": list(device["edges"])}}
    if hardware_json:
        with open(hardware_json) as f:
            hardware = json.load(f)
        hardware["config_type"] = QQEA_HARDWARE_CONFIG_TYPE
        qd_params["hardware_config"] = {"value": hardware}
    instruments["quantum_device"] = {"parameters": qd_params}
    return {"instruments": instruments}


def write_snapshot(device_json, hardware_json, path):
    with open(path, "w") as f:
        json.dump(snapshot_from_configs(device_json, hardware_json), f)
    return path


def load_qqea_tool(qqea):
    """qqea's ``tools/compare_schedules.py`` from the checkout ``qqea``, set up as described above."""
    src = os.path.join(qqea, "src")
    if src not in sys.path:
        sys.path.insert(0, src)
    tool = load_module(os.path.join(qqea, "tools", "compare_schedules.py"), "qqea_compare")
    qsea_tool = load_module(os.path.join(HERE, "compare_schedules.py"), "qsea_compare_cases")

    try:
        settings = importlib.import_module("qqea.schedules.settings")
    except ImportError:  # before v0.2.0
        settings = None

    class FakeCoordinator(tool.FakeCoordinator):
        acq = None

        def stop(self):
            pass

        def retrieve_acquisition(self):
            return self.acq

    tool.FakeCoordinator = FakeCoordinator
    tool._jsonable = qsea_tool._jsonable
    base_build = tool.build_device

    def build_device(snapshot=None):
        if settings is not None:
            settings.reset()
        qd, q1, q2 = base_build(snapshot)
        if settings is not None:
            from qqea.schedules.elements import add_rxy12
            from qqea.schedules.twpa import install_twpa_measure

            for q in (q1, q2):
                add_rxy12(q, **EF_PARAMS)
            with contextlib.redirect_stdout(io.StringIO()):
                install_twpa_measure(qd)
        return qd, q1, q2

    tool.build_device = build_device
    if settings is not None:
        base_cases = tool.cases
        tool.cases = lambda: base_cases() + qsea_tool.v020_cases()
    return tool
