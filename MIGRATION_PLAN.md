# Migration plan: qqea (quantify-scheduler) to qblox-scheduler

Source: [qblox-quantify-experiment-analysis](https://github.com/SssZKing/qblox-quantify-experiment-analysis) (`qqea`, 17.5k lines).
Target: this repo, running in a new standalone env `qbs_env`. The lab PC `qblox_env` stays as it is.

Status: phases 1 to 4 done, and qsea now tracks **qqea v0.2.0** (section 7). `qsea` has `fitting/`, `tomography/`, `schedules/`, the example device in `examples/device/` (real devices live outside this repository, `QSEA_DEVICE_DIR`), and the calibration nodes and runners on `HardwareAgent` (`experiments/`). Against qqea v0.2.0 with quantify-scheduler: all 83 schedule cases give the same timing tables on the mock device, every buildable case compiles to the same cluster instructions with the example device, and all 19 calibration nodes give the same result, device updates and datasets on a dummy cluster with simulated data; the same checks run with a real device when `QSEA_DEVICE_DIR` points to it. Tests pass on the `qbs_env` pins. Section 8 lists what the lab side (device bridge, notebook, configs) has to change. Everything marked *verified* in sections 1 to 6 was run when phases 1 to 4 were done (Linux, Python 3.12, and Python 3.9 for the `qblox_env` read check).

## 1. Decisions

| Question | Decision | Why |
| --- | --- | --- |
| One env or two? | Two: `qblox_env` (old, frozen) and `qbs_env` (new) | The stacks can't share an env: `qblox_env` is Python 3.9 / numpy 1.26 / qblox-instruments 0.16, while qblox-scheduler needs Python ≥ 3.10 and qblox-instruments ≥ 1.0. |
| Analysis library in `qbs_env` | Keep `quantify-core` 0.9.1 | *Verified* to work with qblox-scheduler 1.0.1 once qcodes and xarray are capped (section 2). The old fitting and tomography tests pass unchanged. |
| Unified `quantify` (26.x)? | Not needed, not used | Its `quantify[qblox-scheduler]` extra pins `qblox-scheduler>=1.0.0b6,<1.0.0b7`, and 1.0.0b6 is not available on PyPI, so the extra can't be installed. Without the extra it does import next to qblox-scheduler 1.0.1, but it brings its own copy of the scheduler API plus the Orange QS "juice" stack (bokeh, panel, influxdb), and it needs Python ≥ 3.11 and qcodes 0.56.x. It adds nothing we need. |
| Long term | **Deferred**: decide during the actual migration | Candidates are `qblox_applications.qblox_scheduler.analysis` (reads `HardwareAgent` data directly but expects fixed names: `acq_label="S_21"`, coords `amplitude`/`tau`/`frequency`; early stage, git-only, no tests or docs) and unified `quantify` (near drop-in for `quantify_core.analysis`, mature, but needs `x0`/`y0` data and adds ~45 packages incl. Orange QS's own framework (`orangeqs-juice-core`) and a qcodes 0.56.x pin). Either one removes the reliance on an archived package; qblox-applications also removes the qcodes/xarray caps. |

## 2. Package versions

`qbs_env` pins come from `requirements/qbs_env.in`. The full Windows lock (`requirements/qbs_env-win-py312.txt`) is what `environment.yml` installs.

| Package | `qblox_env` (current, lab PC) | `qbs_env` (new) | Notes |
| --- | --- | --- | --- |
| Python | 3.9.18 | **3.12** | qblox-scheduler ≥ 3.10, qutip 5.3 ≥ 3.11 |
| quantify-scheduler | 0.23.1 | — | replaced by qblox-scheduler. End of life since July 2026 |
| **qblox-scheduler** | — | **1.0.1** (+ `[cli]`) | released October 2026; `[cli]` adds the migration tool |
| **qblox-applications** | — | **git @ `771b6c4`** (October 2026) | Not on PyPI. Install from GitLab, which needs `git`. Provides `BasicTransmonElement`, `CompositeSquareEdge` and the analysis classes |
| qblox-instruments | 0.16.0 | **1.4.1** | cluster firmware: see section 3 |
| quantify-core | 0.9.1 | 0.9.1 | **end of life**: its README says it is archived and everything moved to unified `quantify`. Last release 2025-08, no commits since 2025-11. Kept for now; long-term replacement deferred (section 1) |
| qcodes | 0.46.0 | **0.56.0 (cap)** | 0.57 removed `qcodes.utils.helpers`, which quantify-core imports (*verified*: 0.52–0.56 OK, 0.57+ fail). qblox-instruments 1.4.1 needs ≥ 0.52 |
| xarray | 2024.2.0 | **2025.8.0 (cap)** | 2025.9+ makes `Dataset.update` return `None`, which breaks quantify-core's `to_gridded_dataset` (`ReadoutCalibrationAnalysis` fails with `KeyError: 'fid_est_0'`; found by the node comparison in phase 4, *verified*). 2026.4+ also raises `TypeError` in `write_dataset`, in quantify-core **and in qblox-scheduler 1.0.1's own `AdapterH5NetCDF`** (*verified*), so a cap is needed even without quantify-core |
| numpy | 1.26.4 | 2.5.4 | numpy 2: check our own code for removed aliases (`np.float_`, `np.complex_`, …) |
| scipy | 1.12.0 | 1.18.1 | |
| pandas | 2.2.1 | 3.0.6 | |
| matplotlib | 3.8.3 | 3.11.2 | |
| lmfit | 1.2.2 | 1.3.4 | uncertainties 3.2.2 (quantify-core needs < 3.2.3) |
| pydantic | 2.6.3 | 2.13.5 | qblox-scheduler needs 2.12–2.13.5 |
| qutip | 5.0.2 | 5.3.1 | |
| pygsti | 0.9.14.3 | 0.10.2 | |
| scikit-rf | 0.32.0 | 2.2.0 | |
| h5netcdf / h5py / netcdf4 | 1.3.0 / 3.10.0 / 1.7.2 | 1.8.1 / 3.16.0 / 1.7.1.post2 | |
| PyQt5 / pyqt5-qt5 | 5.15.10 / 5.15.2 | 5.15.11 / 5.15.2 | quantify-core needs PyQt5; qblox-scheduler caps pyqt5-qt5 ≤ 5.15.2 on Windows |
| jupyterlab | 4.4.1 | 4.6.4 | |

Not carried over from `qblox_env` (unused by qqea): zhinst*, scqubits, spirack (still pulled in by qblox-instruments), broadbean (still pulled in by qcodes), stim (still pulled in by pygsti).

### What was verified in this env

- `uv pip compile` resolves for Windows and Linux on Python 3.12 (the two locks differ only in the Linux-only `pexpect`/`ptyprocess`, Windows-only `pywinpty`, and `pyqt5-qt5`).
- Old repo `tests/test_fitting.py`, `tests/test_iswap_exchange.py`, `tests/tomography/`: **58 passed, 1 skipped** against numpy 2.5.4, pandas 3.0.6, pygsti 0.10.2, qutip 5.3.1, lmfit 1.3.4.
- `quantify_core` `RabiAnalysis`, `CosineAnalysis`, `T1Analysis` run end to end, and `write_dataset`/`load_dataset` work.
- `HardwareAgent(..., create_dummy_connections=True).run(schedule)` with a `Schedule.loop` sweep works on a dummy cluster. It saves `datadir/YYYYMMDD/<TUID>/dataset.hdf5` + `snapshot.json`, the same layout as quantify-core. `quantify_core.data.handling.load_dataset(tuid)` reads it.
- A complex-valued dataset written by qblox-scheduler in `qbs_env` loads with `quantify_core.load_dataset` in **Python 3.9 with `qblox_env`'s pins**, and the values match. Old notebooks in `qblox_env` can analyse new data.

## 3. Hardware constraint: cluster firmware

| | qblox-instruments | Cluster firmware |
| --- | --- | --- |
| `qblox_env` | 0.16.0 | **0.11.0 exactly** |
| `qbs_env` | 1.4.1 (qblox-scheduler 1.x) | **≥ 0.17.0, < 2.0.0** |

One cluster can't run both. After the firmware upgrade, `qblox_env` can no longer drive the hardware. It stays useful for old notebooks, dry runs and analysis of any data (old or new, see above). Consequences:

1. Before the upgrade, record reference data in `qblox_env`: resonator spectroscopy, Rabi, T1/T2/Ramsey, readout fidelity, single-qubit RB, iSWAP chevron and RB. Also save the full device snapshot. These are the baselines for checking `qbs_env` on hardware.
2. The upgrade is the cutover point: do it only after phases 1–5 pass dry runs.
3. Optional fallback if a hardware-capable old stack is needed after the upgrade: a third "bridge" env with quantify-scheduler 0.28.1 + qblox-instruments 1.4.1 + quantify-core 0.9.1 on Python 3.10/3.11. It resolves (*verified*, qcodes 0.52.0) but is untested on hardware, and it is a second migration of qqea (0.23 to 0.28), so only build it if needed.

## 4. What changes in the code (quantify-scheduler 0.23 to qblox-scheduler 1.0)

The official tool, `qblox-scheduler migrate-scripts <path>`, was run on a scratch copy of `qqea/src`. It rewrote 16 of 50 files (+128/−160 lines): imports, renamed kwargs, acquisition classes, DRAG beta. Afterwards 8 modules still failed to import. What's left is manual:

| Change | Where in qqea | Size | Handling |
| --- | --- | --- | --- |
| `ScheduleGettable` and `MeasurementControl` removed. Sweeps become `Schedule.loop(linspace(...))` run by `HardwareAgent.run(schedule)`, which returns and saves the dataset | `experiments/nodes/_base.py`, `nodes/*`, `calibration_nodes.py`, `runners.py`, `dry_run.py`, `saving.py`, `simulated_data.py`, `schedules/iswap.py` (10 files, ~50 sites) | **largest** | Rewrite the node base class around `HardwareAgent`. `InstrumentCoordinator`/`ClusterComponent`/`Cluster` setup moves into the agent (hardware config + device config). Dry runs use `create_dummy_connections=True`. `saving.py` mostly goes away (the agent saves) |
| Device elements are pydantic models, not qcodes instruments: `q.clock_freqs.f01(5e9)` becomes `q.clock_freqs.f01 = 5e9` | ~70 calls in `schedules/single_qubit.py`, `nodes/readout.py`, `nodes/single_qubit.py`, `runners.py`, `gst.py`, `tomography.py`, `fitting/readout.py` | medium | The tool only rewrites module-level instances. Calls on function arguments (most of ours) are manual |
| `BasicTransmonElement` moved to `qblox_applications.qblox_scheduler.superconducting.transmon` and must be imported before a device config is loaded (that import registers the element type) | 5 files | small | one import module in the new package |
| Custom per-qubit TWPA flag via `element.add_parameter(...)` (impossible on pydantic models) | `schedules/twpa.py` | small | **done**: `set_twpa_pump`/`twpa_pump_enabled` keep their API and store the flag by element name in `qsea.schedules.twpa` (`twpa_pump_settings()` for snapshots); the device config stays standard. Alternative if wanted: a `BasicTransmonElement` subclass with a `twpa_pump` field |
| `CompositeiSWAPEdge` (qcodes `InstrumentChannel` + `ManualParameter`s) | `schedules/edges.py` | small–medium | Rewrite as a pydantic `Edge` with an `iSWAP(SchedulerSubmodule)` block, copying `CompositeSquareEdge`/`CZ` in qblox-applications |
| Old `Schedule` is now `qblox_scheduler.schedules.schedule.TimeableSchedule`. The new top-level `qblox_scheduler.Schedule` supports loops. The tool's `...schedule import Schedule` rewrite fails to import | ~9 imports | small | use `qblox_scheduler.Schedule` for new loop-based builders and `TimeableSchedule` where explicit timing is needed |
| `bin_mode` removed (dropped silently by the tool). Single-shot data uses `average_segment_repetitions=False` | 35 sites | medium | check every single-shot readout path (g/e discrimination, readout optimisation, tomography, GST) |
| **DRAG: `D_amp` became `beta`, and the derivative scales as `beta/sigma²` instead of `D_amp/sigma`**, so `beta = D_amp·sigma` | 29 sites + **stored calibration values** | small code, **high risk** | The tool rewrites call sites but not saved `rxy.beta`/DRAG values in device JSON or notebooks. Recalibrate DRAG or convert saved values explicitly |
| `amp` → `amplitude`, `G_amp` → `amplitude`, `acq_channel` → `acq_label`, `SSBIntegrationComplex` → `IQIntegration`, `ThresholdedAcquisition` → `ThresholdedIQIntegration`, `t0` removed (use `rel_time`) | throughout `schedules/` | done by tool | review the diff |
| `qcodes.instrument.parameter` → `qcodes.parameters`, `qcodes.instrument.base` deprecated | `edges.py`, `hp83732b.py` | small | HP83732B driver otherwise fine with qcodes 0.56 |
| Device/hardware JSON configs | device configs | small | `qblox-scheduler migrate-configs <dir>` |
| New dataset layout: dims `acq_index_<n>`, variables named by `acq_label` (`"0"`, …), sweep values as named coords, instead of quantify's `x0…/y0…` | every `quantify_core.analysis` call and every fit that reads `ds.x0`/`ds.y0` | medium | Phase 5 adapter (below) |
| **Found in phase 2:** every sub-schedule's timing is normalised so nothing in it starts before its start (qblox-scheduler `compilation.py`; quantify-scheduler did this only for the top level). The iSWAP pump marker starts `iSWAP_DELAY − 26 ns` before its slot, inside the gate sub-schedule, so every iSWAP slipped by 94 ns (and the tomography/GST phase corrections moved by ~6.8°) | `gates.index_to_operation`, `gst.pygsti_circuit_to_operation` and all their callers | medium | **done**: `add_clifford` / `add_pygsti_circuit` add the gate layers straight into the caller's schedule (`gates.add_layers`); `index_to_operation` stays for old code |
| **Found in phase 2:** `repetitions` became a loop whose body starts with a `ResetClockPhase` of every used clock and a 4 ns idle | every schedule | none | expected; each shot is 4 ns longer |
| **Found in phase 2:** `acq_index` removed: bins follow the acquisition order; `HardwareAgent.run` averages acquisitions with equal `coords` | ~60 sites | small | **done**: `acq_index=i` → `coords={"acq_index": i}`; old `acq_protocol`/`bin_mode` values still accepted (`qsea.schedules.acquisition`) |
| **Found in phase 2:** `SetClockFrequency(clock_freq_new=)` → `frequency=`; `Operation._update()` gone (custom `iSWAP` gate) | 9 + 1 sites | small | **done** |
| **Found in phase 2:** qqea's Clifford lookups hash `ptm.astype(int)`, which matches the stored tables only where `int` is 32-bit (Windows + numpy 1.x). With numpy 2 on the lab PC every RB/iSWAP/tomography/GST builder would fail | `schedules/clifford/clifford_group.py` | tiny | **done** in qsea (`np.int32`); the same latent bug is in qqea |

Unchanged: `fitting/` and `tomography/` have no quantify-scheduler imports and pass their tests in `qbs_env`. `schedules/clifford/` (PycQED) is pure Python.

## 5. Phases

Each phase ends with tests green in `qbs_env`. Phases 1–5 need no hardware.

0. **Environment.** `conda env create -f environment.yml` on the lab PC. Run `pip check`, then an import smoke test of `qblox_scheduler`, `qblox_applications`, `quantify_core.analysis`, `pygsti`, `qutip`. Commit the frozen `conda env export` next to the lock.
1. **Scaffold and analysis port.** Package `qsea` (qblox-scheduler-experiment-analysis) in this repo, same layout as `qqea`. Copy `fitting/` and `tomography/` with their tests unchanged. Add CI-style `pytest` (fast tests only).
2. **Schedules (done).** `schedules/` ported 1:1 to `TimeableSchedule`. Checked against reference timing tables from qqea (`tests/schedules/reference/`, built in a Linux copy of `qblox_env`) with `tools/compare_schedules.py`, which also runs as `tests/schedules/test_reference_schedules.py`: 63 cases identical at the time; the 5 runner cases followed in phase 4, so all 68 now match. Every DRAG pulse in the builders has `D_amp=0`, so the beta scaling does not change them; the DRAG calibration runner (phase 4) is where it matters. Turning sweeps into `Schedule.loop` is left to phase 4, when the nodes move to `HardwareAgent` and loops pay off; the 1:1 port keeps the builders comparable with qqea.
3. **Device and configs (done).** `qsea.device` converts a qqea dataset snapshot: elements to qblox-applications `BasicTransmonElement` (`rxy.motzoi` → `rxy.beta = motzoi·duration/8`, identical DRAG samples; `acq_channel` → `acq_label`), the iSWAP edge to `CompositeiSWAPEdge`, and the hardware config (`config_type` only; same as `qblox-scheduler migrate-configs`). The converted device and hardware config live in a device folder outside this repository (`qsea.device.device_dir()`, `QSEA_DEVICE_DIR`; the raw snapshot is never committed: it has the instruments' IP addresses). Checked against qqea built with the same device: timing tables (`tools/compare_schedules.py --device ...`) and cluster instructions per module/sequencer: LO/NCO frequencies, attenuation, calibration, integration/threshold settings, waveform and weight samples (`tools/compare_hardware.py`). Differences found: qblox-scheduler leaves the mixer phase/gain corrections unset instead of writing 0/1 (auto sideband calibration is on, so no effect), and it refuses an NCO frequency beyond ±500 MHz at compile time where quantify-scheduler only failed on upload. `examples/device/` holds an example device with made-up values (`tools/make_example_device.py`) so these checks also run without a real device.
4. **Execution layer (done).** `qsea.experiments.make_agent()` builds the `HardwareAgent` from the device folder (`QSEA_DEVICE_DIR`; cluster address from `cluster_ip=` or `QBLOX_CLUSTER_IP`, never stored; `dummy=True` for a dummy cluster, with the example device if no folder is set). The nodes still use quantify-core's `MeasurementControl`, with qsea's own `ScheduleGettable` (`experiments/gettable.py`, same interface as quantify-scheduler's): it runs the schedule with `HardwareAgent.run(..., save_to_experiment=False)` and processes the data with qblox-scheduler's port of quantify-scheduler's `_process_acquired_data`, so datasets keep their quantify layout and TUID folders. `HardwareAgent`'s own saving is not used: its snapshot has no device or instrument settings, it writes no experiment name, and in 1.0.1 `ExperimentDataContainer.get_latest_tuid` always raises. Instead `make_agent` adds qcodes instruments that only exist to be snapshotted: `quantum_device` (the full `QuantumDevice`, the hardware config without the address, TWPA settings) and one per element/edge in qqea's layout (`instruments.qubit1.submodules.clock_freqs.parameters.f01.value`), so `MeasurementControl` snapshots and code that reads them keep working. `run_and_save(agent, schedule, name)` does the same for one-off schedules (`<date>/<TUID>-<name>/`). `set_datadir` points quantify-core and qblox-scheduler at the same folder. The runners return raw data in quantify-scheduler's `retrieve_acquisition()` layout (single shots as `(repetition, acq_index)`). The DRAG node calibrates `rxy.beta` (it still takes `motzoi_list`). Checked with `tools/compare_nodes.py` (also run by the tests): every node runs in both stacks on a dummy cluster with the same device and the same simulated data, and the results, device updates and saved datasets match (`tests/experiments/reference/`). Found on the way: xarray 2025.9+ breaks quantify-core's `to_gridded_dataset`, hence the 2025.8.0 cap (section 2); and the RB node crashed when `RBAnalysis` could not fit (identical seeds), it now counts that as a failed fit. **Not done yet (phase 4b):** sweeps as hardware loops (`Schedule.loop`) run by `HardwareAgent` directly; the faithful port comes first so the nodes stay comparable with qqea.
5. **Analysis bridge.** A small adapter: qblox-scheduler dataset (acq_index dims, acq_label vars, named coords) to quantify dataset v2 (`x0…`, `y0…` with `units`/`long_name`, `tuid`). Existing quantify-core analyses and `fitting/` keep working through it. Test it against `simulated_data.py`. The adapter stays in place until the long-term analysis library is chosen (section 1, deferred).
6. **Hardware cutover.** Record baselines in `qblox_env` (section 3), upgrade the cluster firmware to ≥ 0.17 (match qblox-instruments 1.4.1), then repeat the baselines in `qbs_env` and compare. Keep `qblox_env` for legacy notebooks and analysis.

## 6. Open questions

Decided:
- Package name `qsea`.
- Keep `quantify-core` 0.9.1 for analysis for now (long-term library deferred).
- Sweeps: hardware loops (`Schedule.loop`) wherever the swept quantity is a schedule parameter; `SetParameter`/`Callback` software loops only for external instruments (HP83732B, LOs).
- Clifford lookups keep the stored hash tables and hash `ptm.astype(np.int32)` explicitly (no int64 tables, no table-free lookup).
- No qua-libs attribution notice is needed.

Still open:

- **How sweeps run (verified on a dummy cluster, for reference)**: inside `Schedule.loop`, a body of only pulses and acquisitions compiles to one real-time loop on the cluster. A body containing `SetParameter(qcodes_param, var)` or `Callback(fn, var)` runs as a Python loop: one parameter set and one compiled sub-schedule per point, with any inner pulse-only loop still real-time. The result is one flat dataset (`acq_index_0`) with the swept values as coords; reshape it with `qblox_applications...analysis.helpers.acq_coords_to_dims`. `Callback` needs a module-level function (it is stored by import path; lambdas and closures fail).
- **qblox-applications**: not on PyPI, no tags yet. It is pinned to a commit; switch to a PyPI release once one exists.
- **Firmware upgrade timing**: who does it, and when the reference data from `qblox_env` gets taken.
- **Python 3.12 on the lab PC**: confirm conda can install it there (any Python ≥ 3.11 works with these pins).

## 7. qqea v0.2.0

qqea v0.2.0 (commit `92d198f`) added run-time knobs (`schedules/settings.py`), active reset (`active_reset.py`, `active_reset_blocks.py`), DG645-gated pump trains, iSWAP context phases, tomography designs (`tomo_design.py`), the e-f pulse on the element (`elements.py`), the TWPA marker as a compile pass (`twpa.py`), the `compat.rb_utils` module, and the GST/QPT/QST analysis subpackages. All of it is ported to qsea; the port was a three-way merge of qqea 4de2850..v0.2.0 (both run through `qblox-scheduler migrate-scripts` and the phase 2 rewrites) into qsea.

### What breaks, and the replacement

| qqea v0.2.0 (quantify-scheduler 0.23) | qblox-scheduler 1.0.1 / qsea |
| --- | --- |
| `schedules/*` builders: `Schedule`, element getters `q.rxy.amp180()`, `acq_index=`, `bin_mode=`, `acq_channel`, `G_amp`/`amp`/`D_amp`, `SSBIntegrationComplex`, `ThresholdedAcquisition` | as in section 4: `TimeableSchedule`, attributes, `coords={"acq_index": i}`, `average_segment_repetitions`, `acq_label`, `amplitude`/`beta`, `IQIntegration`, `ThresholdedIQIntegration`. Clifford gates through `gates.add_clifford` (no sub-schedules). The builders keep their names and arguments |
| `schedules/elements.py`: `rxy12` added as a qcodes submodule to any `BasicTransmonElement` (`add_rxy12(q, amp180=..., motzoi=...)`) | pydantic elements have fixed fields: `TransmonElementEF` (element type `"TransmonElementEF"`, a `BasicTransmonElement` with `rxy12`). `add_rxy12(name, quantum_device=qd, ...)` replaces a plain element of the device by an equal `TransmonElementEF`; `motzoi` is still accepted and converted to `beta`. `element_rxy12("qubit1")` finds the element by name, as qqea did through qcodes. `qsea.device.quantum_device_from_snapshot` converts a v0.2.0 snapshot with `rxy12` |
| `schedules/twpa.py`: `install_twpa_measure(qd)` replaces `qd.generate_device_config` (a qcodes attribute) to add the `add_twpa_markers` pass | same pass (`SimpleNodeConfig`), installed on the pydantic `QuantumDevice` with `object.__setattr__` (not saved in the device JSON, kept by `deepcopy`); `make_agent()` installs it by default (`twpa_markers=False` to leave it out). The marker timing equals the hand-written markers of earlier versions (test) |
| `active_reset.py`, "quantify" engine: `ConditionalOperation` from `quantify_scheduler.operations.control_flow_library` | `qblox_scheduler.operations.control_flow_library.ConditionalOperation`. Its body is the X plus a 4 ns idle with `hardware_buffer_time=0` (same length and placement as before): with a bare X, qblox-scheduler 1.0.1 fails to compile to the cluster when an `Rz` is the last operation on that sequencer before the conditional, which is the case in every GST/tomography block after an iSWAP circuit. The interleaved layout (one open conditional acquisition at a time) is kept |
| `active_reset.py`, "q1asm" engine: `InlineQ1ASM` from `quantify_scheduler.operations.inline_q1asm`, templates read from quantify's compiled Q1ASM, `run_with_feedback` reads the hardware config dict | `qblox_scheduler.operations.hardware_operations.inline_q1asm.InlineQ1ASM`. The readout template is read from qblox-scheduler's program (it writes the acquisition delay as `upd_param <delay>` where quantify wrote `upd_param 4` + `wait`). `run_with_feedback` reads the `QbloxHardwareCompilationConfig` object (connectivity is an undirected graph). The trigger-network parameters (`thresholded_acq_trigger_*`, `trigger<N>_count_threshold`, `trigger<N>_threshold_invert`) are the same in qblox-instruments 1.4.1 |
| `active_reset_blocks.py`: template cache keyed on `rxy.motzoi` | keyed on `rxy.beta` |
| Runners and builders that run (`tomography_schedule`, `process_tomography_schedule`, `GST_schedule`, `run_schedule_direct`, `run_with_feedback`) take an `InstrumentCoordinator` and call `stop()`/`prepare()`/... | unchanged: qblox-scheduler's `InstrumentCoordinator` has the same methods. With a `HardwareAgent`, pass `agent.instrument_coordinator` (and `agent.get_clusters()["cluster0"]` as the cluster) |
| Calibration nodes, `ScheduleGettable`, readout/DRAG runners | as in phase 4: `CalibrationNodes(agent, meas_ctrl, ACQ_DELAY)`, `qsea.experiments.gettable.ScheduleGettable(agent, ...)`, runners take the agent |
| Hardware config | `config_type` becomes the bare class name (`qblox-scheduler migrate-configs`, or `qsea.device.load_hardware_config`); the rest is unchanged |
| `compat/rb_utils.py` | ported; its `Schedule` is `TimeableSchedule` |
| `experiments/dg645.py`, `hp83732b.py` | qcodes drivers, unchanged |

Minimum versions are those of section 2: Python ≥ 3.10 (3.12 used), qblox-scheduler 1.0.1, qblox-applications at `771b6c4`, qblox-instruments 1.4.1 with cluster firmware ≥ 0.17, qcodes ≤ 0.56, xarray ≤ 2025.8.0, quantify-core 0.9.1, numpy 2.x, pygsti 0.10.2.

### How it was checked

The comparison tools take their reference from qqea v0.2.0 itself, in the Linux copy of `qblox_env` (`tools/qqea_side.py`; `tests/schedules/reference/README.md`). Both sides get the same device, the same e-f pulse and the TWPA pass. A device with a hardware config (the example device, or a real one) is given to qqea as its qsea device JSON turned back into a snapshot (`qqea_side.snapshot_from_configs`); qqea 4de2850 built that way reproduces references made from the original dataset snapshot exactly, so the raw snapshot is not needed.

| Check | Result |
| --- | --- |
| Timing tables, mock device (`tools/compare_schedules.py`): qqea's 68 cases and 15 for v0.2.0 (knobs, DG645 trains, context phases, active reset in GST/tomography/QPT, tomography designs, DG645 and active-reset test builders) | 83 / 83 same |
| Cluster instructions, example device (`tools/compare_hardware.py`) | every buildable case the same, `RO_raw_trace` aside (below); pre-build helpers compile nothing and are skipped |
| Calibration nodes, example device (`tools/compare_nodes.py`) | 19 / 19 same |
| The same three checks with a real device (`QSEA_DEVICE_DIR`, references in its `reference/` folder) | run by the tests when the folder is set |
| q1asm active-reset engine (GST with active reset, offline with a fake coordinator and cluster) | same conditional blocks, inline waveforms, trigger-network settings and scratch acquisitions as qqea; inline readouts equivalent in timing |
| v0.2.0's own tests (DG645, rxy12, settings/compat, tomography design, block correlation, GST/QPT/QST analysis), ported | pass; the two numerical QPT tests that depend on the numpy/scipy build are marked `xfail` (they also fail in qqea on Linux) |

### Where it is not exactly equivalent

- Q1ASM programs are not identical (not compared): qblox-scheduler wraps every schedule in its repetition loop (a `ResetClockPhase` of every clock and 4 ns at the start of each shot), merges consecutive waits (including the trailing wait of an inline block), and allocates sequencers only to port-clocks that are used, so a qubit's readout can sit on another sequencer index than in quantify. `run_with_feedback` finds the sequencers from the compiled program, so the trigger settings follow.
- The conditional X of the "quantify" engine carries its 4 ns buffer as an idle inside its body (above); same timing, one extra row in the timing table.
- Mixer corrections left unset instead of 0/1, and NCO frequencies beyond ±500 MHz refused at compile time (section 5, phase 3).
- `RO_raw_trace` with more than one prepared state does not compile: qblox-scheduler allows one `Trace` per `acq_label`, and the cluster's scope holds one trace (quantify-scheduler compiled it into bins of one channel). Run it once per prepared state. Found with the example device (with a device whose `f12` is unset, both sides fail on it).
- In a tomography design that reproduces the legacy Clifford set, the iSWAP corrections equal the legacy ones to ~1e-10 deg instead of bit for bit (the legacy blocks go through `add_layers`' anchors, which sums the times in another order).
- Not run on hardware: the active-reset engines and the DG645 path are checked offline only (compilation, programs, cluster settings).
- Kept as in v0.2.0: `pump_t1_and_t2_sched(case=2)` raises `NameError`, and two-qubit RB with two or fewer lengths fails.

## 8. Lab side: what has to change

For the device bridge, the notebook and the device configs when moving from qqea v0.2.0 to qsea:

1. **Environment and firmware.** Install `qbs_env` (`environment.yml`; `qblox_env` stays). qblox-instruments 1.4.1 needs cluster firmware ≥ 0.17, which ends hardware use of `qblox_env` (section 3).
2. **Device.** Convert the current device once: `qsea.device.quantum_device_from_snapshot(snapshot)` and `hardware_config_from_snapshot(snapshot)`, saved with `save_quantum_device` / `save_hardware_config` as `quantum_device.json` / `hardware_config.json` in a device folder outside this repository, and set `QSEA_DEVICE_DIR` to that folder. It turns `rxy.motzoi` (and `rxy12.motzoi`) into `beta`, `acq_channel` into `acq_label`, elements with `rxy12` into `TransmonElementEF`, and the hardware config's `config_type`. Load with `load_quantum_device` / `load_hardware_config`.
3. **Instruments.** Replace the cluster / `InstrumentCoordinator` / `ClusterComponent` setup with `agent = make_agent(cluster_ip=...)` (or `QBLOX_CLUSTER_IP`; `dummy=True` for a dry run). Use `agent.quantum_device`, `agent.instrument_coordinator` and `agent.get_clusters()["cluster0"]` where the bridge passed the device, the coordinator or the cluster. The DG645 and HP83732B drivers are unchanged.
4. **TWPA pass.** `make_agent` installs it; remove the bridge's own `install_twpa_measure` call (calling it again is harmless).
5. **Knobs.** `from qsea.schedules import settings` (or `import qsea.compat.rb_utils as _gu` for scripts written against the lab `utils.py`). For the q1asm engine: `ACTIVE_RESET["quantum_device"] = agent.quantum_device`, `ACTIVE_RESET["cluster"] = agent.get_clusters()["cluster0"]`, and the runs get `instrument_coordinator=agent.instrument_coordinator`.
6. **Notebook code.** Element parameters are attributes (`q.rxy.amp180 = 0.5`, not `q.rxy.amp180(0.5)`); `rxy.beta` replaces `rxy.motzoi` (`drag_calibration` still takes `motzoi_list` and writes `beta`); e-f amplitudes are `add_rxy12(name, quantum_device=agent.quantum_device, amp180=..., duration=...)`; `CalibrationNodes(agent, meas_ctrl, ACQ_DELAY)`; `ScheduleGettable(agent, ...)` from `qsea.experiments.gettable`; `qblox_scheduler.schedules.schedule.TimeableSchedule` for hand-built schedules. The builders keep their names and accept the old `acq_protocol`/`bin_mode`/`acq_index` values.
7. **Data.** Datasets keep quantify's layout and TUID folders and the snapshot keeps qqea's per-element layout, so analyses and old notebooks read them; `qblox_env` can analyse new data.
