"""Both active-reset engines compile to cluster instructions with qblox-scheduler and run offline (fake coordinator and
cluster), on the device of ``conftest.py``.

Checked against qqea v0.2.0 (quantify-scheduler 0.23) when ported: the "quantify" engine gives the same cluster settings
(``tools/compare_hardware.py``), and the "q1asm" engine the same conditional blocks, inline waveforms, trigger-network
settings and scratch acquisitions. The inline readouts are equivalent in timing: qblox-scheduler merges the inline block's
trailing ``wait`` with the wait to the next operation.
"""

from __future__ import annotations

import pytest

from qsea.schedules import active_reset as arq
from qsea.schedules import settings, two_qubit
from tests.schedules._compiled import FakeCluster, FakeIC


def _circuits():
    from pygsti.circuits import Circuit

    return [
        Circuit([("Gxpi2", 0), ("Gypi2", 1)], line_labels=(0, 1)),
        Circuit([("Gxpi2", 0), ("Giswap", 0, 1), ("Gympi2", 1)], line_labels=(0, 1)),   # ends with iSWAP corrections
        Circuit([("Giswap", 0, 1), ("Giswap", 0, 1), ("Gx", 0)], line_labels=(0, 1)),
    ]


def _knobs(engine, qd, cluster=None):
    knobs = {"engine": engine, "rounds": 2, "wait": 400e-9, "settle": 200e-9, "lead": 1e-6, "post": 1e-6}
    if engine == "q1asm":
        knobs.update(quantum_device=qd, cluster=cluster)
    return knobs


def _programs(compiled):
    out = {}
    for cdata in compiled.compiled_instructions.values():
        if not isinstance(cdata, dict):
            continue
        for module, mdata in cdata.items():
            if isinstance(mdata, dict) and "sequencers" in mdata:
                for name, seq in mdata["sequencers"].items():
                    out[f"{module}.{name}"] = seq.sequence
    return out


def test_quantify_engine_compiles_after_a_virtual_z(device):
    """A circuit ending with Rz corrections followed by the next block's conditional X compiles to Q1ASM (the bare-X
    conditional body fails there in qblox-scheduler 1.0.1, see active_reset._conditional_x_body)."""
    ic = FakeIC()
    settings.ACTIVE_RESET = _knobs("quantify", device.qd)
    q = [device.q1, device.q2]
    cp = two_qubit.GST_pre_build(q, _circuits(), device.qd)
    two_qubit.GST_schedule(q, _circuits(), instrument_coordinator=ic, quantum_device=device.qd, correction_phase=cp)
    assert ic.calls[:2] == ["stop", "prepare"] and ic.calls[-1] == "stop"
    programs = _programs(ic.compiled)
    n_cond = 2 * 2 * len(_circuits())       # rounds x qubits x blocks
    n = sum(p["program"].count("set_cond 1,") for p in programs.values())
    assert n and n % n_cond == 0, n


def test_readout_template_matches_the_device(device):
    ro = arq.readout_q1asm_data(device.q1, device.qd)
    m = device.q1.measure
    assert ro["pre_wait_ns"] + 4 == round(m.acq_delay * 1e9)
    assert ro["duration_ns"] == round((m.acq_delay + m.integration_time) * 1e9)
    assert 4 + ro["pre_wait_ns"] + 4 + ro["post_wait_ns"] + 4 == round(m.pulse_duration * 1e9)
    x = arq.x_pulse_q1asm_data(device.q1, device.qd)
    assert x["duration_ns"] == round(device.q1.rxy.duration * 1e9) == len(x["wave_I"]) == len(x["wave_Q"])


def test_q1asm_engine_runs_offline(device):
    ic, cluster = FakeIC(), FakeCluster()
    settings.ACTIVE_RESET = _knobs("q1asm", device.qd, cluster)
    q = [device.q1, device.q2]
    cp = two_qubit.GST_pre_build(q, _circuits(), device.qd)
    data = two_qubit.GST_schedule(q, _circuits(), instrument_coordinator=ic, quantum_device=device.qd,
                                  correction_phase=cp)
    assert ic.calls == ["stop", "prepare", "start", ("wait_done", 300), "retrieve_acquisition", "stop"]
    assert data.attrs["source"] == "FakeIC"
    programs = _programs(ic.compiled)
    scratch = {k for k, p in programs.items() if f"acquire {arq.SCRATCH_ACQ_INDEX},0,4" in p["program"]}
    assert len(scratch) == 2 and arq.SCRATCH_TAG not in "".join(
        line for p in programs.values() for line in p["program"].splitlines() if not line.strip().startswith("acquire"))
    for k in scratch:
        assert programs[k]["acquisitions"]["sar_scratch"] == {"num_bins": 1, "index": arq.SCRATCH_ACQ_INDEX}
    # each readout sequencer with a scratch acquisition gets its trigger address; every one is switched off afterwards
    log = cluster.log
    enabled = {(name, args[0]) for name, attr, args in log if attr == "thresholded_acq_trigger_address"}
    assert {a for _, a in enabled} == {arq.DEFAULT_ADDRESSES["qubit1"], arq.DEFAULT_ADDRESSES["qubit2"]}
    assert {name.split(".")[0] for name, _ in enabled} == {k.split(".")[0].split("_")[-1] for k in scratch}
    for name, _ in enabled:
        assert (name, "thresholded_acq_trigger_en", (False,)) in log


@pytest.mark.parametrize("engine", ["quantify", "q1asm"])
def test_engines_keep_the_passive_readout_bins(device, engine):
    """Every circuit readout keeps its own bin: 3 circuits -> acq_index 0..2 per qubit in the returned data."""
    ic, cluster = FakeIC(), FakeCluster()
    settings.ACTIVE_RESET = _knobs(engine, device.qd, cluster)
    q = [device.q1, device.q2]
    cp = two_qubit.GST_pre_build(q, _circuits(), device.qd)
    data = two_qubit.GST_schedule(q, _circuits(), instrument_coordinator=ic, quantum_device=device.qd,
                                  correction_phase=cp)
    assert all(data[ch].size == len(_circuits()) for ch in data.data_vars)
