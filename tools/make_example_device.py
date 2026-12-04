"""Write the example device in ``examples/device/``: made-up values, not a real chip.

qsea holds no device data. The example device lets the tests, the dry runs and the comparison tools compile
schedules down to cluster instructions without one: the same elements and ports as the two-qubit + SNAIL layout the
builders expect (``qubit1``, ``qubit2``, ``snail``, the ``qubit1_qubit2`` iSWAP edge, a cluster with two QCM-RF and
one QRM-RF), with the mock parameters of ``tools/compare_schedules.py`` (readout timing aside) and round LO frequencies.

A real device lives outside this repository; point ``QSEA_DEVICE_DIR`` at its folder (see ``qsea.device``).

    python tools/make_example_device.py          # rewrites examples/device/*.json
"""

from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from compare_schedules import EDGE_PARAMS, ELEMENT_PARAMS  # noqa: E402

from qsea.device import EXAMPLE_DEVICE_DIR, save_hardware_config, save_quantum_device  # noqa: E402

# readout: the acquisition ends after the readout pulse, as on a real device (a schedule that ends with the pulse's
# trailing parameter update does not compile in quantify-scheduler)
MEASURE_PARAMS = {"qubit1": {"acq_delay": 200e-9, "integration_time": 2.0e-6},
                  "qubit2": {"acq_delay": 200e-9, "integration_time": 1.6e-6}}
SNAIL_PARAMS = {
    "measure": {"pulse_amp": 0.2, "pulse_duration": 400e-9, "integration_time": 1e-6, "acq_label": 0},
    "rxy": {"duration": 20e-9},
}
# LO frequencies: every clock of the example device within +-500 MHz of its LO
LO = {
    "qubit1:res-qubit1.ro": 7.05e9, "qubit1:mw-qubit1.01": 5.1e9, "qubit1:fs-qubit1.12": 5.1e9,
    "qubit1:mw-qubit1.stark": 5.1e9,
    "qubit1:res-qubit1.dres_g": 7.05e9, "qubit1:res-qubit1.dres_e": 7.05e9, "qubit1:res-qubit1.dres_f": 7.05e9,
    "qubit2:res-qubit2.ro": 7.05e9, "qubit2:mw-qubit2.01": 5.36e9, "qubit2:fs-qubit2.12": 5.36e9,
    "qubit2:mw-qubit2.stark": 5.36e9,
    "snail:res-snail.ro": 9.0e9, "snail:mw-snail.01": 7.0e9,
}
QCM_Q1, QCM_Q2, QRM = "cluster0.module1", "cluster0.module2", "cluster0.module3"
CONNECTIVITY = [
    (f"{QCM_Q1}.complex_output_0", "qubit1:mw"), (f"{QCM_Q1}.complex_output_0", "qubit1:fs"),
    (f"{QRM}.complex_output_0", "qubit1:res"), (f"{QRM}.digital_output_0", "qubit1:switch"),
    (f"{QCM_Q2}.complex_output_0", "qubit2:mw"), (f"{QCM_Q2}.complex_output_0", "qubit2:fs"),
    (f"{QRM}.complex_output_0", "qubit2:res"), (f"{QRM}.digital_output_0", "qubit2:switch"),
    (f"{QCM_Q2}.complex_output_1", "snail:mw"), (f"{QRM}.complex_output_0", "snail:res"),
    (f"{QCM_Q2}.digital_output_1", "snail:switch"),
]


def example_quantum_device():
    from qblox_applications.qblox_scheduler.superconducting.transmon import BasicTransmonElement
    from qblox_scheduler import QuantumDevice

    from qsea.schedules.edges import CompositeiSWAPEdge

    qd = QuantumDevice(name="quantum_device")
    params_of = {name: {**params, "measure": {**params["measure"], **MEASURE_PARAMS[name]}}
                 for name, params in ELEMENT_PARAMS.items()}
    for name, params in {**params_of, "snail": SNAIL_PARAMS}.items():
        q = BasicTransmonElement(name=name)
        for sub, values in params.items():
            for p, v in values.items():
                setattr(getattr(q, sub), p, v)
        qd.add_element(q)
    edge = CompositeiSWAPEdge(parent_element_name="qubit1", child_element_name="qubit2")
    for p, v in EDGE_PARAMS.items():
        setattr(edge.iswap, p, v)
    qd.add_edge(edge)
    return qd


def example_hardware_config() -> dict:
    auto = {"auto_lo_cal": "on_lo_interm_freq_change", "auto_sideband_cal": "on_interm_freq_change"}
    return {
        "config_type": "QbloxHardwareCompilationConfig",
        "hardware_description": {
            "cluster0": {
                "instrument_type": "Cluster",
                "ref": "internal",
                "modules": {"1": {"instrument_type": "QCM_RF"}, "2": {"instrument_type": "QCM_RF"},
                            "3": {"instrument_type": "QRM_RF"}},
            }
        },
        "hardware_options": {
            "modulation_frequencies": {pc: {"lo_freq": f} for pc, f in LO.items()},
            "mixer_corrections": {pc: dict(auto) for pc in LO},
        },
        "connectivity": {"graph": [[out, [port]] for out, port in CONNECTIVITY]},
    }


def main():
    os.makedirs(EXAMPLE_DEVICE_DIR, exist_ok=True)
    save_quantum_device(example_quantum_device(), EXAMPLE_DEVICE_DIR / "quantum_device.json")
    save_hardware_config(example_hardware_config(), EXAMPLE_DEVICE_DIR / "hardware_config.json")
    print(f"wrote {EXAMPLE_DEVICE_DIR}")


if __name__ == "__main__":
    main()
