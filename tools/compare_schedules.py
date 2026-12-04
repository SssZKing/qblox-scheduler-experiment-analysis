"""Check that every ported ``qsea.schedules`` builder compiles to the same schedule as qqea.

Builds each case (qqea's ``tools/compare_schedules.py`` cases on its mock two-qubit device, plus
``v020_cases`` for what qqea v0.2.0 added) with qblox-scheduler, compiles it to device level and
compares the timing table (start time, duration, port, clock, acquisition flag, operation type and
its key arguments) with the reference dumped from qqea v0.2.0 in
``tests/schedules/reference/qqea-v0.2.0.json`` (see the README there).

Both sides are set up alike (``build_device`` here, ``tools/qqea_side.py`` for qqea): run-time
knobs at their defaults, an e-f pulse (``rxy12``) on both qubits, the TWPA compile pass installed.

What is expected to differ, and is normalised before comparing:

- Renamed operations and arguments: ``SSBIntegrationComplex`` -> ``IQIntegration``,
  ``ThresholdedAcquisition`` -> ``ThresholdedIQIntegration``, ``amp``/``G_amp`` ->
  ``amplitude``, ``D_amp`` -> ``beta``, ``acq_channel`` -> ``acq_label``,
  ``bin_mode`` -> ``average_segment_repetitions``, ``SetClockFrequency(clock_freq_new=)`` ->
  ``SetClockFrequency(frequency=)``.
- qblox-scheduler 1.0 turns ``repetitions`` into a loop whose body starts with a
  ``ResetClockPhase`` of every clock used and a 4 ns ``IdlePulse``
  (``qblox_scheduler.compilation.schedule_repetitions_to_loop``). Those rows are
  dropped and the 4 ns shift is taken off.
- Zero-length ``IdlePulse`` rows are dropped on both sides: they do nothing, and
  ``qsea.schedules.gates.add_layers`` uses them as anchors where qqea had sub-schedules.
- A multi-qubit ``Reset`` shows up as the ``IdlePulse`` it compiles to; both count as an
  idle on the baseband clock.
- The conditional X of the active reset carries its 4 ns buffer as an ``IdlePulse`` in its body
  (``qsea.schedules.active_reset._conditional_x_body``); that row is dropped.

No instruments are touched: pump generators and the instrument coordinator are fakes,
and compilation stops before the hardware backend.

- The reference's ``D_amp`` is compared as ``beta = D_amp * duration / 8`` (see
  ``qsea.device.drag_beta_from_motzoi``); compared values are rounded to 10 digits.

Run it from the repo root in ``qbs_env``::

    python tools/compare_schedules.py
    python tools/compare_schedules.py --only rabi,t1 --verbose

``--device <device folder>/quantum_device.json --reference <device folder>/reference/qqea-v0.2.0-lab.json``
compares a real device (kept outside this repository, see ``qsea.device.device_dir``) against qqea
built with the same parameters. A case that fails on both sides (e.g. a clock left at NaN) counts
as the same.

Make a reference in the ``qblox_env`` stack (Python 3.9, see the README) from a qqea checkout::

    python tools/compare_schedules.py --dump-qqea <qqea checkout> --out qqea-v0.2.0.json
    python tools/compare_schedules.py --dump-qqea <qqea checkout> --device <device folder>/quantum_device.json \\
        --out <device folder>/reference/qqea-v0.2.0-lab.json
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sys
import traceback

sys.dont_write_bytecode = True

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REFERENCE_DIR = os.path.join(REPO, "tests", "schedules", "reference")
REFERENCE = os.path.join(REFERENCE_DIR, "qqea-v0.2.0.json")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import qqea_side as _qqea_side  # noqa: E402

# Cases left out of the comparison, with the reason (none at the moment).
PENDING = {}

# The DRAG and readout-optimization runners moved to qsea.experiments.runners and run on
# the HardwareAgent: (case function) -> qsea runner. Their old ``instrument_coordinator`` and
# ``quantum_device`` arguments become ``agent``, and the DRAG sweep is in rxy.beta.
RUNNERS = {
    "readout_freq_optimization_TWPA": "readout_freq_optimization",
    "readout_amp_optimization_TWPA": "readout_amp_optimization",
    "readout_len_optimization_TWPA": "readout_len_optimization",
    "readout_weight_optimization_TWPA": "readout_weight_optimization",
    "DRAG_calibration_sched": "DRAG_calibration_sched",
}

# --------------------------------------------------------------------------
# Mock device (same values as qqea's tool)
# --------------------------------------------------------------------------

ELEMENT_PARAMS = {
    "qubit1": {
        "clock_freqs": {"f01": 5.00e9, "f12": 4.80e9, "readout": 7.00e9},
        "rxy": {"amp180": 0.30, "duration": 40e-9},
        "measure": {
            "pulse_amp": 0.10,
            "pulse_duration": 2.0e-6,
            "acq_delay": 120e-9,
            "integration_time": 1.8e-6,
            "acq_label": 0,
        },
        "reset": {"duration": 200e-6},
    },
    "qubit2": {
        "clock_freqs": {"f01": 5.26e9, "f12": 5.05e9, "readout": 7.10e9},
        "rxy": {"amp180": 0.32, "duration": 40e-9},
        "measure": {
            "pulse_amp": 0.12,
            "pulse_duration": 1.6e-6,
            "acq_delay": 120e-9,
            "integration_time": 1.4e-6,
            "acq_label": 1,
        },
        "reset": {"duration": 200e-6},
    },
}
EF_PARAMS, EF_QUBITS = _qqea_side.EF_PARAMS, _qqea_side.EF_QUBITS
EDGE_PARAMS = {
    "pulse_frequency": 259.8e6,
    "pulse_amp": 5.0,
    "pulse_duration": 400e-9,
    "ac_stark_phase_q1": 98.5,
    "ac_stark_phase_q2": -106.5,
}


def build_device(device_path=None):
    """The mock device (or the device JSON ``device_path``), set up as ``tools/qqea_side.py`` sets up qqea's.

    Run-time knobs back at their defaults, an e-f pulse (``rxy12``) with ``EF_PARAMS`` on qubit1 and qubit2, and
    the TWPA compile pass installed.
    """
    import contextlib
    import io

    from qsea.schedules import settings
    from qsea.schedules.elements import add_rxy12
    from qsea.schedules.twpa import install_twpa_measure

    settings.reset()
    if device_path:
        from qsea.device import load_quantum_device

        qd = load_quantum_device(device_path)
    else:
        from qblox_applications.qblox_scheduler.superconducting.transmon import BasicTransmonElement
        from qblox_scheduler import QuantumDevice

        from qsea.schedules.edges import CompositeiSWAPEdge

        qd = QuantumDevice(name="compare_device")
        for name, params in ELEMENT_PARAMS.items():
            q = BasicTransmonElement(name=name)
            for sub, values in params.items():
                for p, v in values.items():
                    setattr(getattr(q, sub), p, v)
            qd.add_element(q)
        edge = CompositeiSWAPEdge(parent_element_name="qubit1", child_element_name="qubit2")
        for p, v in EDGE_PARAMS.items():
            setattr(edge.iswap, p, v)
        qd.add_edge(edge)
    for name in EF_QUBITS:
        add_rxy12(name, quantum_device=qd, **EF_PARAMS)
    with contextlib.redirect_stdout(io.StringIO()):
        install_twpa_measure(qd)
    return qd, qd.get_element("qubit1"), qd.get_element("qubit2")


class FakeSource:
    """Stands in for a signal generator; records every call."""

    def __init__(self, name, log):
        self._name = name
        self._log = log

    def __getattr__(self, attr):
        def call(*args, **kwargs):
            self._log.append([self._name, attr, [_jsonable(a) for a in args], sorted(kwargs)])

        return call


class FakeAgent:
    """Stands in for the HardwareAgent: compiles what the runners run, keeps it in ``ic``."""

    def __init__(self, quantum_device, coordinator):
        self.quantum_device = quantum_device
        self.coordinator = coordinator

    def run(self, schedule, **kwargs):  # noqa: ARG002
        import xarray as xr
        from qblox_scheduler.backends import SerialCompiler

        self.coordinator.compiled.append(SerialCompiler(name="compare").compile(
            schedule=schedule, config=self.quantum_device.generate_compilation_config()
        ))
        return xr.Dataset()


def _runner_kwargs(kwargs, env):
    import numpy as np

    from qsea.device import drag_beta_from_motzoi

    kwargs = dict(kwargs)
    kwargs.pop("instrument_coordinator", None)
    kwargs.pop("quantum_device", None)
    kwargs["agent"] = env["agent"]
    if "motzoi_list" in kwargs:
        kwargs["beta_list"] = drag_beta_from_motzoi(
            np.asarray(kwargs.pop("motzoi_list")), kwargs["qubit"].rxy.duration
        )
    return kwargs


class FakeCoordinator:
    """Stands in for the InstrumentCoordinator; keeps the compiled schedules."""

    def __init__(self):
        self.compiled = []

    def prepare(self, compiled_schedule):
        self.compiled.append(compiled_schedule)

    def start(self):
        pass

    def wait_done(self, timeout_sec=None):
        pass

    def stop(self):
        pass

    def retrieve_acquisition(self):
        return getattr(self, "acq", None)


def _jsonable(x):
    import numpy as np

    if type(x).__name__ == "Dataset":  # xarray; its repr differs between versions
        return f"Dataset({sorted(map(str, x.data_vars))})"
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    return x if isinstance(x, (int, float, str, bool, type(None))) else repr(x)


# --------------------------------------------------------------------------
# Cases: (case name, module, function, kwargs builder), copied from qqea's tool
# --------------------------------------------------------------------------


def cases():
    import numpy as np

    lin = np.linspace
    times = np.array([100e-9, 1.1e-6, 2.1e-6])
    ro_freqs = lin(7.000e9, 7.002e9, 3)
    spec = dict(acquisition_delay=120e-9, integration_time=1.8e-6, port="qubit1:res", clock="qubit1.ro")

    sq, tq = "single_qubit", "two_qubit"
    c = [
        ("time_of_flight", sq, "time_of_flight_calibration", lambda e: dict(
            port="qubit1:res", clock="qubit1.ro", pulse_duration=1e-6, pulse_amp=0.1,
            acq_duration=2e-6, time_of_flight=200e-9, TWPA_delay=-36e-9)),
        ("time_of_flight_drag", sq, "time_of_flight_calibration", lambda e: dict(
            port="qubit1:res", clock="qubit1.ro", pulse_duration=1e-6, pulse_amp=0.1,
            acq_duration=2e-6, time_of_flight=200e-9, pulse_type="DRAG")),
        ("sweep_optimal", sq, "sweep_optimal_TWPA", lambda e: dict(
            TWPA_pump=e["pump"], TWPA_freq=8e9, TWPA_power=-5.0, pulse_amp=0.1,
            pulse_duration=2e-6, frequencies=ro_freqs, **spec)),
        ("heterodyne", sq, "heterodyne_spec_sched_nco", lambda e: dict(
            pulse_amp=0.1, pulse_duration=2e-6, frequencies=ro_freqs, **spec)),
        ("multiplexed_heterodyne", sq, "multiplexed_heterodyne_spec_sched_nco", lambda e: dict(
            pulse_amp=0.1, pulse_duration=2e-6, frequencies_qubit1=ro_freqs,
            frequencies_qubit2=lin(7.100e9, 7.102e9, 3), frequencies_idx=np.arange(3),
            acquisition_delay=120e-9, integration_time=1.8e-6,
            ports=["qubit1:res", "qubit2:res"], clocks=["qubit1.ro", "qubit2.ro"])),
        ("two_tone", sq, "two_tone_spec_sched_nco", lambda e: dict(
            spec_pulse_amp=0.05, spec_pulse_duration=10e-6, spec_pulse_port="qubit1:mw",
            spec_pulse_clock="qubit1.01", spec_pulse_frequencies=lin(4.99e9, 5.01e9, 3),
            ro_pulse_amp=0.1, ro_pulse_duration=2e-6, ro_pulse_delay=200e-9,
            ro_pulse_port="qubit1:res", ro_pulse_clock="qubit1.ro", ro_pulse_frequency=7e9,
            ro_acquisition_delay=120e-9, ro_integration_time=1.8e-6, init_duration=10e-6)),
        ("multiplexed_two_tone", sq, "multiplexed_two_tone_spec_sched_nco", lambda e: dict(
            qubits=[e["q1"], e["q2"]], pulse_amp=0.05, pulse_duration=10e-6,
            frequencies_qubit1=lin(4.99e9, 5.01e9, 3), frequencies_qubit2=lin(5.25e9, 5.27e9, 3),
            frequencies_idx=np.arange(3), ro_pulse_delay=200e-9)),
        ("rabi", sq, "rabi_sched", lambda e: dict(
            pulse_amp=lin(0, 0.5, 3), pulse_duration=40e-9, frequency=5e9, qubit=e["q1"])),
        ("rabi_amplification", sq, "rabi_amplification", lambda e: dict(
            pulse_amp=lin(0.25, 0.35, 3), pulse_duration=40e-9, pi_number=3, frequency=5e9,
            qubit=e["q1"])),
        ("ramsey", sq, "ramsey_sched", lambda e: dict(
            times=times, qubit=e["q1"], artificial_detuning=1e6)),
        ("stark_ramsey", sq, "stark_ramsey_sched", lambda e: dict(
            times=times, qubit=e["q1"], stark_amp=0.1, stark_freq=5.05e9)),
        ("coupled_ramsey", sq, "coupled_ramsey_sched", lambda e: dict(
            times=times, qubit=e["q1"], qubit_c=e["q2"])),
        ("coupled_phase_ramsey", sq, "coupled_phase_ramsey_sched", lambda e: dict(
            phases=lin(0, 360, 3), qubit=e["q1"], qubit_c=e["q2"])),
        ("echo", sq, "echo_sched", lambda e: dict(times=times, qubit=e["q1"])),
        ("t1", sq, "t1_sched", lambda e: dict(times=times, qubit=e["q1"])),
    ]
    for case in (1, 2, 3):
        c += [
            (f"t1_and_t2_case{case}", sq, "t1_and_t2", lambda e, case=case: dict(
                times=times, qubit=e["q1"], case=case, artificial_detuning=1e6)),
            (f"multi_qubit_t1_and_t2_case{case}", sq, "multi_qubit_t1_and_t2",
             lambda e, case=case: dict(times=times, qubit_specifier=[e["q1"], e["q2"]], case=case)),
        ]
    c += [
        ("multiplexed_readout_calibration", sq, "multiplexed_readout_calibration_sched",
         lambda e: dict(qubits=[e["q1"], e["q2"]], prepared_states=[0, 1])),
        ("readout_calibration", sq, "readout_calibration_sched", lambda e: dict(
            qubit=e["q1"], prepared_states=[0, 1, 2])),
        ("readout_freq_optimization", sq, "readout_freq_optimization_TWPA", lambda e: dict(
            qubit=e["q1"], frequencies=lin(7.000e9, 7.001e9, 2), instrument_coordinator=e["ic"],
            quantum_device=e["qd"])),
        ("readout_amp_optimization", sq, "readout_amp_optimization_TWPA", lambda e: dict(
            qubit=e["q1"], amps=[0.1, 0.2], instrument_coordinator=e["ic"], quantum_device=e["qd"])),
        ("readout_len_optimization", sq, "readout_len_optimization_TWPA", lambda e: dict(
            qubit=e["q1"], lens=[1e-6, 2e-6], instrument_coordinator=e["ic"], quantum_device=e["qd"])),
        ("readout_weight_optimization", sq, "readout_weight_optimization_TWPA", lambda e: dict(
            qubit=e["q1"], instrument_coordinator=e["ic"], quantum_device=e["qd"])),
        ("allxy", sq, "allxy_sched", lambda e: dict(qubit=e["q1"])),
        ("drag_calibration", sq, "DRAG_calibration_sched", lambda e: dict(
            qubit=e["q1"], motzoi_list=lin(-0.1, 0.1, 3), instrument_coordinator=e["ic"],
            quantum_device=e["qd"])),
        ("dressed_e_cavity", sq, "dressed_e_cavity", lambda e: dict(
            pulse_amp=0.1, pulse_duration=2e-6, frequencies=ro_freqs, qubit="qubit1", **spec)),
        ("f_state_spec", sq, "f_state_spec_sched_nco", lambda e: dict(
            spec_pulse_amp=0.05, spec_pulse_duration=10e-6, spec_pulse_port="qubit1:fs",
            spec_pulse_clock="qubit1.12", spec_pulse_frequencies=lin(4.79e9, 4.81e9, 3),
            qubit=e["q1"])),
        ("f_state_rabi", sq, "f_state_rabi_sched", lambda e: dict(
            pulse_amp=lin(0, 0.5, 3), pulse_duration=400e-9, frequency=4.8e9, qubit=e["q1"])),
        ("f_state_cavity", sq, "f_state_cavity", lambda e: dict(
            pulse_amp=0.1, pulse_duration=2e-6, frequencies=ro_freqs, qubit="qubit1", **spec)),
        ("f_state_t1_case1", sq, "f_state_t1", lambda e: dict(times=times, qubit=e["q1"], case=1)),
        ("f_state_t1_case2", sq, "f_state_t1", lambda e: dict(times=times, qubit=e["q1"], case=2)),
        ("multiplex_IQ", sq, "multiplex_IQ", lambda e: dict(
            qubit=e["q1"], prepared_states=[0, 1, 2], multiplexing_freq=[7.000e9, 7.001e9, 7.002e9])),
        ("RO_raw_trace", sq, "RO_raw_trace", lambda e: dict(
            qubit=e["q1"], trace_time=2e-6, prepared_states=[0, 1, 2],
            multiplexing_freq=[7.000e9, 7.001e9, 7.002e9])),
        ("rabi_population_case1", sq, "rabi_population", lambda e: dict(
            qubit=e["q1"], case=1, angles=lin(0, 180, 3))),
        ("rabi_population_case2", sq, "rabi_population", lambda e: dict(
            qubit=e["q1"], case=2, angles=lin(0, 180, 3))),
        ("snail_swap", sq, "SNAIL_swap_sched", lambda e: dict(
            pulse_frequency=6e9, pulse_amp=np.array([-10.0, -5.0]), pulse_duration=200e-9,
            snail_drive=e["snail"], qubit_specifier=[e["q1"], e["q2"]], qubit_e=[e["q1"]],
            swap_type="iSWAP")),
        ("snail_spec", sq, "SNAIL_spec_sched", lambda e: dict(
            spec_pulse_amp=-10.0, spec_pulse_duration=2e-6, spec_pulse_frequencies=lin(6e9, 6.01e9, 3),
            snail_drive=e["snail"], qubit=e["q1"], init_duration=10e-6)),
        ("pump_heterodyne", sq, "pump_heterodyne_spec_sched_nco", lambda e: dict(
            pump_frequency=6e9, pump_amp=-10.0, pump_duration=200e-9, snail_drive=e["snail"],
            pulse_amp=0.1, pulse_duration=2e-6, frequencies=ro_freqs, **spec)),
        ("pump_t1", sq, "pump_t1_sched", lambda e: dict(
            times=times, snail_drive=e["snail"], qubit_specifier=[e["q1"], e["q2"]], qubit_e=[e["q1"]])),
        ("pump_ramsey", sq, "pump_ramsey_sched", lambda e: dict(
            times=times, snail_drive=e["snail"], qubit_specifier=[e["q1"], e["q2"]], qubit_e=[e["q1"]])),
        ("pump_t1_and_t2_case1", sq, "pump_t1_and_t2_sched", lambda e: dict(
            times=times, snail_drive=e["snail"], qubit_specifier=[e["q1"], e["q2"]],
            qubit_e=[e["q1"]], case=1)),
        ("pump_RPM", sq, "pump_RPM", lambda e: dict(
            qubit=e["q1"], case=1, angles=lin(0, 180, 3), pump_frequency=6e9, pump_amp=-10.0,
            pump_duration=200e-9, snail_drive=e["snail"])),
        ("cavity_charging", sq, "cavity_charging", lambda e: dict(
            qubit=e["q1"], pulse_amp=[0.1, 0.2], frequency=7e9, port="qubit1:res", clock="qubit1.ro")),
    ]

    pair = lambda e: [e["q1"], e["q2"]]  # noqa: E731
    c += [
        ("rb_1q", tq, "randomized_benchmarking_schedule", lambda e: dict(
            qubit_specifier=e["q1"], lengths=[1, 3, 1, 1], seeds=[11, 12, 0, 0])),
        ("rb_2q", tq, "randomized_benchmarking_schedule", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 2, 1, 1], seeds=[11, 12, 0, 0])),
        ("simultaneous_rb", tq, "simultaneous_randomized_benchmarking_schedule", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 3, 1, 1], seeds=[11, 12, 0, 0])),
        ("iswap_pulsed_pump", tq, "iswap_pulsed_pump_schedule", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 3])),
        ("iswap_pulsed_pump_spaced", tq, "iswap_pulsed_pump_schedule", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 3], iswap_spacing=100e-9)),
        ("iswap_tail_1q", tq, "iswap_tail_1q_schedule", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 2], gap=40e-9)),
        ("pump_probe_ramsey", tq, "pump_probe_ramsey_schedule", lambda e: dict(
            qubit_specifier=pair(e), delays=[0.0, 40e-9])),
        ("pump_probe_swap", tq, "pump_probe_swap_schedule", lambda e: dict(
            qubit_specifier=pair(e), durations=[0.0, 200e-9])),
        ("iswap_virtual_z", tq, "iswap_virtual_z_schedule", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 2], angle=10.0, gate_idx=16)),
        ("iswap_RPE_f", tq, "iswap_RPE_f", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 2], quantum_device=e["qd"])),
        ("iswap_RPE_f_y", tq, "iswap_RPE_f", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 2], quantum_device=e["qd"], final_axis="y")),
        ("iswap_RPE_theta_sum", tq, "iswap_RPE_theta_sum", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 2], quantum_device=e["qd"])),
        ("iswap_RPE_d", tq, "iswap_RPE_d", lambda e: dict(
            qubit_specifier=pair(e), lengths=[1, 2], sqrt_iswap_duration=200e-9,
            quantum_device=e["qd"])),
        ("iswap_delay", tq, "iswap_delay_schedule", lambda e: dict(
            qubit_specifier=pair(e), gate_idx=16, delays=[0.0, 40e-9])),
        ("tomography_pre_build", tq, "tomography_pre_build", lambda e: dict(
            qubit_specifier=pair(e), operation_state_idx=5760, quantum_device=e["qd"])),
        ("tomography", tq, "tomography_schedule", lambda e: dict(
            qubit_specifier=pair(e), operation_state_idx=5760, instrument_coordinator=e["ic"],
            quantum_device=e["qd"], correction_phase=e["mod"].tomography_pre_build(
                pair(e), 5760, e["qd"]))),
        ("tomography_1q", tq, "tomography_schedule", lambda e: dict(
            qubit_specifier=e["q1"], operation_state_idx=16, instrument_coordinator=e["ic"],
            quantum_device=e["qd"])),
        ("process_tomography_pre_build", tq, "process_tomography_pre_build", lambda e: dict(
            qubit_specifier=pair(e), operation_state_idx=5760, experiment_list=[0, 7, 40],
            quantum_device=e["qd"])),
        ("process_tomography", tq, "process_tomography_schedule", lambda e: dict(
            qubit_specifier=pair(e), operation_state_idx=5760, experiment_list=[0, 7, 40],
            instrument_coordinator=e["ic"], quantum_device=e["qd"],
            correction_phase=e["mod"].process_tomography_pre_build(
                pair(e), 5760, [0, 7, 40], e["qd"]))),
        ("gst_pre_build", tq, "GST_pre_build", lambda e: dict(
            qubit_specifier=pair(e), experiment_list=_gst_circuits(), quantum_device=e["qd"])),
        ("gst", tq, "GST_schedule", lambda e: dict(
            qubit_specifier=pair(e), experiment_list=_gst_circuits(), instrument_coordinator=e["ic"],
            quantum_device=e["qd"], correction_phase=e["mod"].GST_pre_build(
                pair(e), _gst_circuits(), e["qd"]))),
    ]
    return c + v020_cases()


# Run-time knob values of the v0.2.0 cases (qsea.schedules.settings / qqea.schedules.settings)
DG645 = {"latency": 200e-9, "gap": 100e-9}  # "width": the edge's iswap.pulse_duration
CONTEXT_PHASE = {"max_gap": 200e-9, "train": [(5.0, -3.0), (7.0, -4.0)]}
ACTIVE_RESET = {"rounds": 2, "wait": 400e-9, "settle": 200e-9, "lead": 1e-6, "post": 1e-6}
BASIS_STATES = [(0, 0), (1, 0), (0, 1), (1, 1)]


def _package(e, module):
    """``<package>.schedules.<module>`` of the side being built (qsea or qqea)."""
    return importlib.import_module(e["mod"].__name__.rsplit(".", 1)[0] + "." + module)


def _knobs(e, **knobs):
    """Set run-time knobs for this case (build_device has reset them); returns ``e``."""
    settings = _package(e, "settings")
    if "ISWAP_DG645" in knobs:  # the train's pulses are iSWAPs of the edge's duration
        width = e["qd"].get_edge("qubit1_qubit2").iswap.pulse_duration
        knobs["ISWAP_DG645"] = dict(knobs["ISWAP_DG645"], width=width() if callable(width) else width)
    for k, v in knobs.items():
        setattr(settings, k, v)
    if "ACTIVE_RESET" in knobs:
        import xarray as xr

        e["ic"].acq = xr.Dataset()  # the quantify engine slices the returned dataset
    return e


def v020_cases():
    """Cases for what qqea v0.2.0 added: run-time knobs, DG645 pump trains, active reset, tomography designs."""
    sq, tq = "single_qubit", "two_qubit"
    pair = lambda e: [e["q1"], e["q2"]]  # noqa: E731

    def gst(e, **knobs):
        _knobs(e, **knobs)
        return dict(qubit_specifier=pair(e), experiment_list=_gst_circuits(), instrument_coordinator=e["ic"],
                    quantum_device=e["qd"], correction_phase=e["mod"].GST_pre_build(pair(e), _gst_circuits(), e["qd"]))

    def tomo(e, **knobs):
        _knobs(e, **knobs)
        return dict(qubit_specifier=pair(e), operation_state_idx=5760, instrument_coordinator=e["ic"],
                    quantum_device=e["qd"], correction_phase=e["mod"].tomography_pre_build(pair(e), 5760, e["qd"]))

    def qpt(e, design=None, **knobs):
        _knobs(e, **knobs)
        if design:
            design = _package(e, "tomo_design").TomoDesign.from_presets(**design)
        ref = design is not None and design.reference == "interleaved"
        return dict(qubit_specifier=pair(e), operation_state_idx=5760, experiment_list=[0, 7, 40],
                    instrument_coordinator=e["ic"], quantum_device=e["qd"], design=design, identity_reference=ref,
                    correction_phase=e["mod"].process_tomography_pre_build(
                        pair(e), 5760, [0, 7, 40], e["qd"], identity_reference=ref, design=design))

    return [
        ("v020_gst_lead_settle", tq, "GST_schedule", lambda e: gst(
            e, ISWAP_LEAD=16e-9, ISWAP_SETTLE=40e-9, ISWAP_CONSECUTIVE_GAP=0.0)),
        ("v020_gst_dg645", tq, "GST_schedule", lambda e: gst(e, ISWAP_DG645=DG645)),
        ("v020_gst_context_phase", tq, "GST_schedule", lambda e: gst(e, ISWAP_CONTEXT_PHASE=CONTEXT_PHASE)),
        ("v020_gst_active_reset", tq, "GST_schedule", lambda e: gst(e, ACTIVE_RESET=ACTIVE_RESET)),
        ("v020_tomography_active_reset", tq, "tomography_schedule", lambda e: tomo(e, ACTIVE_RESET=ACTIVE_RESET)),
        ("v020_tomography_dg645", tq, "tomography_schedule", lambda e: tomo(e, ISWAP_DG645=DG645)),
        ("v020_process_tomography_design", tq, "process_tomography_schedule", lambda e: qpt(
            e, design=dict(prep="tetra4", meas="pauli3", flip=(0, 1)))),
        ("v020_process_tomography_active_reset", tq, "process_tomography_schedule", lambda e: qpt(
            e, ACTIVE_RESET=ACTIVE_RESET)),
        ("v020_rb_2q_lead", tq, "randomized_benchmarking_schedule", lambda e: dict(
            qubit_specifier=pair(_knobs(e, ISWAP_LEAD=16e-9, ISWAP_SETTLE=40e-9)), lengths=[1, 2, 1, 1],
            seeds=[11, 12, 0, 0])),
        ("v020_iswap_RPE_f_dg645", tq, "iswap_RPE_f", lambda e: dict(
            qubit_specifier=pair(_knobs(e, ISWAP_DG645=DG645)), lengths=[1, 2], quantum_device=e["qd"])),
        ("v020_snail_swap_dg645", sq, "SNAIL_swap_dg645_sched", lambda e: dict(
            pump_duration=400e-9, qubit_specifier=pair(e), qubit_e=[e["q1"]])),
        ("v020_snail_swap_dg645_knob", sq, "SNAIL_swap_dg645_sched", lambda e: dict(
            pump_duration=900e-9, qubit_specifier=pair(_knobs(e, ISWAP_DG645=DG645)), qubit_e=[e["q1"]])),
        ("v020_snail_swap_dg645_bswap", sq, "SNAIL_swap_dg645_sched", lambda e: dict(
            pump_duration=400e-9, qubit_specifier=pair(e), qubit_e=[e["q1"]], swap_type="bSWAP")),
        ("v020_snail_swap_dg645_timing", sq, "SNAIL_swap_dg645_timing_sched", lambda e: dict(
            probe_time=-100e-9, qubit_specifier=pair(e), qubit_e=[e["q1"]])),
        ("v020_active_reset_test", sq, "active_reset_test_sched", lambda e: dict(
            qubits=pair(e), prepared_states=BASIS_STATES, rounds=2, wait=400e-9)),
    ]


def _gst_circuits():
    from pygsti.circuits import Circuit

    return [
        Circuit([("Gxpi2", 0), ("Gypi2", 1)], line_labels=(0, 1)),
        Circuit([("Gxpi2", 0), ("Giswap", 0, 1), ("Gympi2", 1)], line_labels=(0, 1)),
        Circuit([("Giswap", 0, 1), ("Giswap", 0, 1), ("Gx", 0)], line_labels=(0, 1)),
    ]


# --------------------------------------------------------------------------
# Build one side
# --------------------------------------------------------------------------


def _rows(schedule):
    table = schedule.timing_table.data
    rows = []
    for r in table.itertuples(index=False):
        rows.append([
            round(float(r.abs_time) * 1e12, 3),  # ps
            round(float(r.duration) * 1e12, 3),
            str(r.port),
            str(r.clock),
            bool(r.is_acquisition),
            str(r.operation),
        ])
    rows.sort(key=lambda row: (row[0], row[2] or "", row[3] or "", row[5]))
    return rows


def dump(only, device_path=None):
    from qblox_scheduler.backends import SerialCompiler
    from qblox_scheduler.schedules.schedule import TimeableScheduleBase

    results = {}
    for name, module, func, make_kwargs in cases():
        if only and not any(o in name for o in only):
            continue
        if name in PENDING:
            results[name] = {"status": "pending", "reason": PENDING[name]}
            continue
        qd, q1, q2 = build_device(device_path)
        log = []
        mod = importlib.import_module(f"qsea.schedules.{module}")
        env = {
            "qd": qd, "q1": q1, "q2": q2, "ic": FakeCoordinator(), "mod": mod,
            "pump": FakeSource("TWPA_pump", log), "snail": FakeSource("snail_drive", log),
        }
        env["agent"] = FakeAgent(qd, env["ic"])
        entry = {"function": f"{module}.{func}"}
        try:
            if func in RUNNERS:
                runners = importlib.import_module("qsea.experiments.runners")
                value = getattr(runners, RUNNERS[func])(**_runner_kwargs(make_kwargs(env), env))
                # the runners return acquisition datasets, which qqea's fake coordinator left as None
                value = [None] * len(value) if isinstance(value, tuple) else None
            else:
                value = getattr(mod, func)(**make_kwargs(env))
            schedules = list(env["ic"].compiled)
            if isinstance(value, TimeableScheduleBase):
                schedules.append(SerialCompiler(name="compare").compile(
                    schedule=value, config=qd.generate_compilation_config()
                ))
                entry["value"] = None
            else:
                entry["value"] = _jsonable(value)
            entry["schedules"] = [_rows(s) for s in schedules]
            entry["calls"] = log
            entry["status"] = "ok"
        except Exception as exc:  # noqa: BLE001  recorded and reported
            entry["status"] = "error"
            entry["error"] = f"{type(exc).__name__}: {exc}"
            entry["traceback"] = traceback.format_exc(limit=-4)
        results[name] = entry
    return results


# --------------------------------------------------------------------------
# Normalise and compare
# --------------------------------------------------------------------------

OP_RENAMES = {
    "SSBIntegrationComplex": "IQIntegration",
    "ThresholdedAcquisition": "ThresholdedIQIntegration",
}
ARG_RENAMES = {
    "amp": "amplitude", "G_amp": "amplitude", "D_amp": "beta", "acq_channel": "acq_label",
    "clock_freq_new": "frequency",
}
# Arguments compared besides timing, port and clock, with the value assumed when absent.
COMPARED_ARGS = {
    "amplitude": None, "beta": 0.0, "phase": 0.0, "theta": None, "phi": None,
    "frequency": None, "phase_shift": None, "acq_label": None, "average": True,
}
_ARG = re.compile(r"(\w+)=('[^']*'|[^,()]+)")
PREAMBLE_SHIFT_PS = 4000.0


def _parse_op(op):
    name = op.split("(", 1)[0]
    args = {}
    for key, raw in _ARG.findall(op[len(name):]):
        key = ARG_RENAMES.get(key, key)
        raw = raw.strip()
        if key == "bin_mode":
            key, value = "average", raw.strip("'") != "append"
        elif key == "average_segment_repetitions":
            key, value = "average", raw == "True"
        else:
            try:
                value = float(raw)
            except ValueError:
                value = raw.strip("'")
        if key in COMPARED_ARGS:
            args[key] = value
    return OP_RENAMES.get(name, name), args


def _round(value):
    return float(f"{value:.10g}") if isinstance(value, float) else value


def _norm_rows(rows, new_side):
    out = []
    if new_side:
        # drop the repetition-loop preamble: ResetClockPhase of every clock and an
        # IdlePulse(4 ns), all at t = 0
        body = []
        for r in rows:
            if r[0] == 0.0 and (r[5].startswith("ResetClockPhase(") and r[1] == 0.0
                                or r[5] == "IdlePulse(duration=4e-09)"):
                continue
            body.append([r[0] - PREAMBLE_SHIFT_PS, *r[1:]])
        # the 4 ns idle that ends the conditional X body of the active reset (qsea.schedules.active_reset
        # ._conditional_x_body, in place of the ConditionalOperation's own 4 ns buffer)
        x_ends = {r[0] + r[1] for r in body if r[5].startswith("X(")}
        rows = [r for r in body if not (r[5] == "IdlePulse(duration=4e-09)" and r[0] in x_ends)]
    for t, dur, port, clock, is_acq, op in rows:
        name, args = _parse_op(op)
        if name == "DRAGPulse" and not new_side and "beta" in args:
            args["beta"] = args["beta"] * dur * 1e-12 / 8  # D_amp -> beta
        if name in ("IdlePulse", "Reset") and clock == "cl0.baseband":
            if dur == 0.0:
                continue
            name = "Idle"
        full = {k: _round(args.get(k, d)) for k, d in COMPARED_ARGS.items()}
        out.append(json.dumps([t, dur, port, clock, is_acq, name, full], sort_keys=True))
    return sorted(out)


def _close(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
    return a == b


def compare(ref, new, verbose=False, limit=6):
    report, counts = [], {"same": 0, "different": 0, "error": 0, "pending": 0}
    for name, n in new.items():
        b = ref.get(name)
        if n["status"] == "pending":
            report.append(f"pending    {name}: {n['reason']}")
            counts["pending"] += 1
            continue
        if b["status"] == "error":
            if n["status"] == "error":
                report.append(f"same       {name} (fails on both sides: {n['error'][:90]})")
                counts["same"] += 1
            else:
                report.append(f"DIFFERENT  {name}: reference failed ({b['error'][:90]}), qsea did not")
                counts["different"] += 1
            continue
        if n["status"] == "error":
            report.append(f"ERROR      {name}: {n['error']}")
            if verbose:
                report.append(n["traceback"])
            counts["error"] += 1
            continue
        problems = []
        if len(b["schedules"]) != len(n["schedules"]):
            problems.append(f"    {len(b['schedules'])} vs {len(n['schedules'])} compiled schedules")
        else:
            for i, (rb, rn) in enumerate(zip(b["schedules"], n["schedules"])):
                sb, sn = _norm_rows(rb, False), _norm_rows(rn, True)
                if sb != sn:
                    problems.append(f"    schedule {i}: {len(sb)} vs {len(sn)} rows")
                    only_b, only_n = sorted(set(sb) - set(sn)), sorted(set(sn) - set(sb))
                    problems += [f"      - {r}" for r in only_b[:limit]]
                    problems += [f"      + {r}" for r in only_n[:limit]]
        if not _close(b["value"], n["value"]):
            problems.append(f"    return value {b['value']} vs {n['value']}")
        if b["calls"] != n["calls"]:
            problems.append(f"    instrument calls {b['calls']} vs {n['calls']}")
        if problems:
            report.append(f"DIFFERENT  {name}")
            report += problems
            counts["different"] += 1
        else:
            rows = sum(len(s) for s in b["schedules"])
            report.append(f"same       {name} ({rows} pulses/acquisitions)")
            counts["same"] += 1
    report.append("\n" + ", ".join(f"{v} {k}" for k, v in counts.items()))
    return "\n".join(report), counts


def dump_qqea(qqea, out, only=(), device_path=None):
    """Reference side (run in the qblox_env stack): qqea's own dump, set up by ``tools/qqea_side.py``."""
    import tempfile

    tool = _qqea_side.load_qqea_tool(qqea)
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = _qqea_side.write_snapshot(device_path, None, os.path.join(tmp, "snapshot.json")) if device_path else None
        tool.dump(os.path.join(qqea, "src"), out, snapshot, list(only))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default="", help="comma-separated substrings of case names")
    parser.add_argument("--verbose", action="store_true", help="show tracebacks of failing cases")
    parser.add_argument("--report", help="also write the report to this file")
    parser.add_argument("--device", help="QuantumDevice JSON to build with instead of the mock device")
    parser.add_argument("--reference", default=REFERENCE, help="reference dump (default %(default)s)")
    parser.add_argument("--dump-qqea", metavar="QQEA", help="make a reference instead: dump the qqea checkout QQEA "
                        "(in the qblox_env stack) to --out, with --device if given")
    parser.add_argument("--out", help="output of --dump-qqea")
    args = parser.parse_args()
    only = [o for o in args.only.split(",") if o]
    if args.dump_qqea:
        dump_qqea(args.dump_qqea, args.out, only, args.device)
        return

    with open(args.reference) as f:
        ref = json.load(f)
    report, counts = compare(ref, dump(only, args.device), verbose=args.verbose)
    print(report)
    if args.report:
        with open(args.report, "w") as f:
            f.write(report + "\n")
    sys.exit(1 if counts["different"] or counts["error"] else 0)


if __name__ == "__main__":
    main()
