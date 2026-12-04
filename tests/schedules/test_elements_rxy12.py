"""The e-f pulse calibration lives on the element (``rxy12``): per qubit, in the device JSON, explicit arguments first."""
import math

import pytest
from qblox_applications.qblox_scheduler.superconducting.transmon import BasicTransmonElement
from qblox_scheduler import QuantumDevice

from qsea.device import drag_beta_from_motzoi, load_quantum_device, save_quantum_device
from qsea.schedules import single_qubit as sq
from qsea.schedules.elements import RXY12_DEFAULT_DURATION, Rxy12, TransmonElementEF, add_rxy12, element_rxy12


def _device(*names):
    qd = QuantumDevice(name="rxy12_test")
    for name in names:
        qd.add_element(BasicTransmonElement(name=name))
    return qd


def test_add_rxy12_replaces_the_element_defaults_and_idempotent():
    qd = _device("qa")
    sub = add_rxy12("qa", quantum_device=qd)
    q = qd.get_element("qa")
    assert isinstance(q, TransmonElementEF) and isinstance(sub, Rxy12) and q.rxy12 is sub
    assert math.isnan(sub.amp180) and sub.duration == RXY12_DEFAULT_DURATION and sub.beta == 0.0
    assert add_rxy12(q, amp180=0.3, duration=160e-9) is sub        # an EF element needs no device
    assert add_rxy12("qa", quantum_device=qd) is sub
    assert (sub.amp180, sub.duration) == (0.3, 160e-9)


def test_add_rxy12_keeps_the_other_parameters_and_converts_motzoi():
    qd = _device("qa")
    qd.get_element("qa").rxy.amp180 = 0.42
    qd.get_element("qa").clock_freqs.f12 = 4.8e9
    sub = add_rxy12("qa", quantum_device=qd, motzoi=0.5, duration=200e-9)
    q = qd.get_element("qa")
    assert (q.rxy.amp180, q.clock_freqs.f12) == (0.42, 4.8e9)
    assert sub.beta == pytest.approx(drag_beta_from_motzoi(0.5, 200e-9))


def test_plain_element_without_device_raises():
    with pytest.raises(TypeError, match="no rxy12 field"):
        add_rxy12(BasicTransmonElement(name="qz"))


def test_transmon_element_ef_json_round_trip(tmp_path):
    qd = _device()
    qd.add_element(TransmonElementEF(name="qb", rxy12={"amp180": 0.25, "duration": 300e-9}))
    save_quantum_device(qd, tmp_path / "qd.json")
    q2 = load_quantum_device(tmp_path / "qd.json").get_element("qb")
    assert isinstance(q2, TransmonElementEF) and (q2.rxy12.amp180, q2.rxy12.duration) == (0.25, 300e-9)


def test_e2f_pulse_explicit_then_element_then_error():
    qd = _device("qc")
    q = qd.get_element("qc")
    with pytest.raises(ValueError, match="e-f pulse amplitude of qc not set"):
        sq._e2f_pulse(q, None, None)                                   # no rxy12 at all
    assert sq._e2f_pulse(q, None, None, needed=False) == (None, RXY12_DEFAULT_DURATION)
    add_rxy12(q, quantum_device=qd)
    q = qd.get_element("qc")
    with pytest.raises(ValueError):
        sq._e2f_pulse(q, None, None)                                   # rxy12 present, amp180 not calibrated (NaN)
    q.rxy12.amp180 = 0.3
    q.rxy12.duration = 160e-9
    assert sq._e2f_pulse(q, None, None) == (0.3, 160e-9)               # from the element
    assert sq._e2f_pulse(q, 0.25, None) == (0.25, 160e-9)              # explicit amplitude wins
    assert sq._e2f_pulse(q, None, 400e-9) == (0.3, 400e-9)             # explicit duration wins
    assert sq._e2f_pulse("qc", None, None) == (0.3, 160e-9)            # an element name is looked up
    assert element_rxy12("no_such_element") is None


def test_each_qubit_plays_its_own_e_f_pulse():
    """Two elements with different rxy12 calibrations: the readout-calibration schedule with state 2 uses each one's."""
    qd = _device("qd1", "qd2")
    amps = {}
    for name, amp, dur in (("qd1", 0.21, 120e-9), ("qd2", 0.33, 80e-9)):
        add_rxy12(name, quantum_device=qd, amp180=amp, duration=dur)
        sched = sq.readout_calibration_sched(qd.get_element(name), prepared_states=[0, 1, 2])
        ef = [op.data["pulse_info"] for op in sched.operations.values()
              if op.data.get("pulse_info", {}).get("port") == f"{name}:fs"]
        assert ef, "no e-f pulse in the schedule"
        amps[name] = {(p["amplitude"], p["duration"]) for p in ef}
    assert amps == {"qd1": {(0.21, 120e-9)}, "qd2": {(0.33, 80e-9)}}
