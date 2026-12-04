"""Helpers to compare compiled schedules down to the Q1ASM programs (from qqea's live-equivalence tests)."""

from __future__ import annotations

import re

import numpy as np


class FakeIC:
    """Instrument coordinator stand-in: records the calls and the compiled schedule, returns fake acquisitions."""

    def __init__(self):
        self.calls, self.compiled = [], None

    def stop(self):
        self.calls.append("stop")

    def prepare(self, compiled):
        self.calls.append("prepare")
        self.compiled = compiled

    def start(self):
        self.calls.append("start")

    def wait_done(self, timeout_sec):
        self.calls.append(("wait_done", timeout_sec))

    def retrieve_acquisition(self):
        import xarray as xr

        self.calls.append("retrieve_acquisition")
        table = self.compiled.timing_table.data
        acq = table[table["is_acquisition"]]
        data = {}
        for ch, port in enumerate(("qubit1:res", "qubit2:res")):
            n = int((acq["port"] == port).sum())
            data[ch] = xr.DataArray(np.arange(n) + 1000 * ch, dims=[f"acq_index_{ch}"])
        return xr.Dataset(data, attrs={"source": "FakeIC"})


def compile_(sched, qd):
    from qblox_scheduler.backends import SerialCompiler

    return SerialCompiler(name="equivalence").compile(schedule=sched, config=qd.generate_compilation_config())


_LOOP_VARIABLE = re.compile(r"\bVar[0-9a-f]{32}\b")


def timing_rows(compiled):
    """Rows of the timing table: (abs_time, operation, duration, port, clock, is_acquisition, operation_hash).

    operation_hash is computed from the full operation data, so it also catches parameter differences the rounded repr
    in the "operation" column hides (e.g. an Rz angle 1e-9 deg off). Differences of no consequence are taken out:
    zero-length ``IdlePulse`` rows (anchors of ``qsea.schedules.gates.add_layers``) are dropped, and the name of the
    repetition-loop variable (a random id per schedule) is blanked, with the hash of the rows that contain it.
    """
    df = compiled.timing_table.data
    rows = []
    for r in df.itertuples():
        op = str(r.operation)
        if op == "IdlePulse(duration=0.0)":
            continue
        op, n_var = _LOOP_VARIABLE.subn("Var", op)
        rows.append((round(float(r.abs_time), 15), op, round(float(r.duration), 15), str(r.port), str(r.clock),
                     bool(r.is_acquisition), None if n_var else int(r.operation_hash)))
    return sorted(rows, key=repr)


def sequencer_programs(compiled):
    out = {}
    for cluster, cdata in compiled.compiled_instructions.items():
        if not isinstance(cdata, dict):
            continue
        for module, mdata in cdata.items():
            if not isinstance(mdata, dict) or "sequencers" not in mdata:
                continue
            for seq_name, seq in mdata["sequencers"].items():
                s = seq.sequence
                out[(cluster, module, seq_name)] = (
                    s["program"],
                    sorted((k, v["index"], list(v["data"])) for k, v in s["waveforms"].items()),
                    sorted((k, v["index"], v["num_bins"]) for k, v in s.get("acquisitions", {}).items()),
                )
    return out


def assert_same_compiled(a, b):
    ta, tb = timing_rows(a), timing_rows(b)
    assert len(ta) == len(tb), (len(ta), len(tb))
    bad = [(x, y) for x, y in zip(ta, tb) if x != y]
    assert not bad, bad[:3]
    pa, pb = sequencer_programs(a), sequencer_programs(b)
    assert pa.keys() == pb.keys()
    for key in pa:
        assert pa[key] == pb[key], key


class FakeSequencer:
    def __init__(self, log, name):
        self._log, self._name, self._values = log, name, {}
        self.parameters = {"thresholded_acq_trigger_en": None}

    def __getattr__(self, attr):
        if attr.startswith("_"):
            raise AttributeError(attr)

        def call(*args):
            self._log.append((self._name, attr, args))
            if args:
                self._values[attr] = args[0]
                return None
            return self._values.get(attr, False)

        return call

    def get_sequencer_status(self):
        import types

        return types.SimpleNamespace(state="IDLE")


class FakeCluster:
    """Cluster stand-in for active_reset.run_with_feedback: modules 1 to 20 with six logging sequencers each."""

    def __init__(self):
        import types

        self.log = []
        self.modules = []
        for slot in range(1, 21):
            mod = types.SimpleNamespace(short_name=f"module{slot}", present=lambda: True)
            mod.sequencers = [FakeSequencer(self.log, f"module{slot}.seq{i}") for i in range(6)]
            self.modules.append(mod)
