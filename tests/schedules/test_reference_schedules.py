"""Every ported schedule builder compiles to the same schedule as qqea did.

Runs ``tools/compare_schedules.py`` case by case against the references in
``tests/schedules/reference/`` (see its README) with the mock device, and
``tools/compare_hardware.py`` for the cluster instructions with the example device
(``examples/device/``).

With ``QSEA_DEVICE_DIR`` set, the same checks also run with that device folder against the
references in its ``reference/`` folder (``qqea-v0.2.0-lab.json``, ``qqea-v0.2.0-lab-hardware.json``,
made from qqea built with the same parameters); otherwise those tests are skipped.
"""

import importlib.util
import json
import os
from pathlib import Path

import pytest

from qsea.device import device_dir

_TOOL = Path(__file__).resolve().parents[2] / "tools" / "compare_schedules.py"
_spec = importlib.util.spec_from_file_location("compare_schedules", _TOOL)
compare_schedules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare_schedules)

with open(compare_schedules.REFERENCE) as f:
    REFERENCE = json.load(f)

DEVICE_DIR = device_dir()
LAB_REFERENCE = DEVICE_DIR / "reference" / "qqea-v0.2.0-lab.json" if DEVICE_DIR else None
needs_device_dir = pytest.mark.skipif(LAB_REFERENCE is None or not LAB_REFERENCE.exists(),
                                      reason="QSEA_DEVICE_DIR not set, or no reference/qqea-v0.2.0-lab.json in it")

CASES = [case[0] for case in compare_schedules.cases()]


def test_every_reference_case_is_covered():
    assert sorted(CASES) == sorted(REFERENCE)


@pytest.mark.parametrize("name", CASES)
def test_schedule_matches_qqea(name):
    if name in compare_schedules.PENDING:
        pytest.skip(compare_schedules.PENDING[name])
    new = compare_schedules.dump([name])
    # dump() matches by substring; keep only this case
    new = {name: new[name]}
    report, counts = compare_schedules.compare(REFERENCE, new, verbose=True)
    assert counts["same"] == 1, report


@needs_device_dir
@pytest.mark.parametrize("name", CASES)
def test_schedule_matches_qqea_with_the_device(name):
    if name in compare_schedules.PENDING:
        pytest.skip(compare_schedules.PENDING[name])
    with open(LAB_REFERENCE) as f:
        lab_reference = json.load(f)
    new = {name: compare_schedules.dump([name], str(DEVICE_DIR / "quantum_device.json"))[name]}
    report, counts = compare_schedules.compare(lab_reference, new, verbose=True)
    assert counts["same"] == 1, report


def _compare_hardware():
    spec = importlib.util.spec_from_file_location("compare_hardware", _TOOL.parent / "compare_hardware.py")
    compare_hardware = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compare_hardware)
    return compare_hardware


@pytest.mark.parametrize("folder", [
    pytest.param(None, id="example"),
    pytest.param(DEVICE_DIR, id="QSEA_DEVICE_DIR", marks=needs_device_dir),
])
def test_cluster_instructions_match_qqea(folder, tmp_path, monkeypatch):
    compare_hardware = _compare_hardware()
    device, hardware, reference = compare_hardware.device_files(None if folder is None else os.fspath(folder))
    monkeypatch.chdir(tmp_path)  # the Q1ASM assembler writes scratch files to the cwd
    with open(reference) as f:
        reference = json.load(f)
    report, counts = compare_hardware.compare(reference, compare_hardware.dump_qsea([], device, hardware))
    assert counts["different"] == 0 and counts["error"] == 0, report
