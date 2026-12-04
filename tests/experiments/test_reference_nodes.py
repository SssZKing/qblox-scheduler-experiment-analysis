"""The calibration nodes against qqea's, node by node.

Runs ``tools/compare_nodes.py`` for each node against
``tests/experiments/reference/qqea-v0.2.0-example-nodes.json``: the node runs on a dummy cluster
with the example device (``examples/device/``) and simulated data, and its result, the device
parameters it wrote and the datasets it saved must match qqea's. With ``QSEA_DEVICE_DIR`` set,
the nodes also run with that device against its ``reference/qqea-v0.2.0-lab-nodes.json``.
Each set takes about a minute.

Run in qbs_env:  python -m pytest tests/experiments/test_reference_nodes.py
"""

import importlib.util
import json
import os
from pathlib import Path

import pytest

from qsea.device import device_dir

_TOOL = Path(__file__).resolve().parents[2] / "tools" / "compare_nodes.py"
_spec = importlib.util.spec_from_file_location("compare_nodes", _TOOL)
compare_nodes = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare_nodes)

with open(compare_nodes.REFERENCE) as f:
    REFERENCE = json.load(f)

DEVICE_DIR = None if device_dir() is None else os.fspath(device_dir())
LAB_REFERENCE = compare_nodes.device_files(DEVICE_DIR)[2] if DEVICE_DIR else None

CASES = [case[0] for case in compare_nodes.CASES]


def test_every_reference_case_is_covered():
    assert sorted(CASES) == sorted(REFERENCE)


@pytest.mark.parametrize("name", CASES)
def test_node_matches_qqea(name, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # compilation writes scratch files to the working directory
    new = {name: compare_nodes.dump_qsea([name])[name]}
    report, counts = compare_nodes.compare(REFERENCE, new)
    assert counts["same"] == 1, report


@pytest.mark.skipif(LAB_REFERENCE is None or not os.path.exists(LAB_REFERENCE),
                    reason="QSEA_DEVICE_DIR not set, or no reference/qqea-v0.2.0-lab-nodes.json in it")
@pytest.mark.parametrize("name", CASES)
def test_node_matches_qqea_with_the_device(name, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with open(LAB_REFERENCE) as f:
        reference = json.load(f)
    new = {name: compare_nodes.dump_qsea([name], DEVICE_DIR)[name]}
    report, counts = compare_nodes.compare(reference, new)
    assert counts["same"] == 1, report
