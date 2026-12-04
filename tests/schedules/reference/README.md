# Reference schedules from qqea

The references are dumps of [qqea](https://github.com/SssZKing/qblox-quantify-experiment-analysis)
v0.2.0 (commit `92d198f`) with quantify-scheduler, made by `tools/qqea_side.py` through qqea's own
`tools/compare_schedules.py`. The ported `qsea.schedules` builders are checked against them.

- `qqea-v0.2.0.json`: the compiled timing table (start time, duration, port, clock, acquisition
  flag, operation) of 83 cases on qqea's mock two-qubit device: qqea's 68 cases and 15 for what
  v0.2.0 added (`compare_schedules.v020_cases`: iSWAP timing knobs, DG645 pump trains, context
  phases, active reset, tomography designs, the DG645 and active-reset test builders).
- `qqea-v0.2.0-example-hardware.json`: what each cluster module and sequencer is told to do (LO/NCO
  frequencies, attenuation, calibration, integration and thresholding settings, waveform and
  weight samples) for every case, compiled with the example device of `examples/device/`
  (`tools/compare_hardware.py dump-qqea`).

Both sides are set up alike: run-time knobs (`schedules.settings`) at their defaults, an e-f
pulse (`rxy12`, with the amplitude and duration that were qqea's module defaults before v0.2.0)
on both qubits, and the TWPA compile pass installed. A device with a hardware config is given to
qqea as its qsea device JSON turned back into a dataset snapshot (`qqea_side.snapshot_from_configs`:
`acq_label` -> `acq_channel`, `beta` -> `motzoi`, the reverse of `qsea.device`); built that way,
qqea at `4de2850` reproduces references made from the original dataset snapshot exactly.

References for a real device are kept with that device, outside this repository, in the
`reference/` folder of its device folder (`QSEA_DEVICE_DIR`): `qqea-v0.2.0-lab.json` (timing
tables) and `qqea-v0.2.0-lab-hardware.json` (cluster instructions). The tests use them when
`QSEA_DEVICE_DIR` is set.

How they were made:

- A Linux copy of `qblox_env`: Python 3.9 with the exact pins from qqea's
  `environment.yml` (`qblox_env-linux-constraints.txt`; the Windows-only packages, PyQt5
  and zhinst are left out), quantify-scheduler 0.23.1, quantify-core 0.9.1,
  qblox-instruments 0.16.0.
- qqea at `92d198f` with one change: the Clifford lookups in
  `schedules/clifford/clifford_group.py` hash `ptm.astype(np.int32)` instead of
  `ptm.astype(int)`. The stored hash tables were built with 32-bit ints, which is what
  `int` means on Windows with numpy 1.x. On Linux, and on Windows with numpy 2,
  `int` is 64-bit and every lookup fails, so without this change the RB, iSWAP and
  tomography cases cannot be built here. The patched hash gives the same results as
  Windows with numpy 1.x.

```
python tools/compare_schedules.py --dump-qqea <qqea checkout> --out qqea-v0.2.0.json
python tools/compare_hardware.py dump-qqea --qqea <qqea checkout> --out qqea-v0.2.0-example-hardware.json
# a real device:
python tools/compare_schedules.py --dump-qqea <qqea checkout> --device <device folder>/quantum_device.json \
    --out <device folder>/reference/qqea-v0.2.0-lab.json
python tools/compare_hardware.py dump-qqea --qqea <qqea checkout> --device-dir <device folder> \
    --out <device folder>/reference/qqea-v0.2.0-lab-hardware.json
```

Tracebacks are removed from the dumps (they hold local paths); the comparison uses only the
error messages.
