"""Repository hygiene: this public repository holds code, generic docs and the example device only, no device data.

Checked in the package sources, tests, tools, examples and top-level project files:

* no device folder or device reference in the repository (``configs/``, ``*-lab*.json``): a real device lives outside
  it, in the folder named by ``QSEA_DEVICE_DIR`` (see ``qsea.device``);
* no local user paths (``C:\\Users\\...``, ``/home/...``, cloud-drive folders) and no private network addresses;
* no calendar dates (dated lab notes belong with the device, not here);
* no word from ``QSEA_FORBIDDEN_WORDS`` (``;``-separated, set on the device side: device names, user names, ...), so
  this public test does not have to name them.

Vendored third-party code (``src/qsea/schedules/clifford``) is skipped. Ported from qqea's test of the same name.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCAN = [ROOT / "src", ROOT / "tests", ROOT / "tools", ROOT / "examples", ROOT / "requirements", ROOT / "README.md",
        ROOT / "MIGRATION_PLAN.md", ROOT / "pyproject.toml", ROOT / "environment.yml"]
SKIP = [ROOT / "src" / "qsea" / "schedules" / "clifford", Path(__file__).resolve()]
SUFFIXES = {".py", ".md", ".toml", ".yml", ".yaml", ".json", ".txt", ".cfg", ".ini", ".sh", ".in"}

MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*"
PATTERNS = {
    "local user path": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]|/home/[A-Za-z0-9_.-]+/|Google Drive|OneDrive|Dropbox", re.I),
    "private network address": re.compile(
        r"(?<![\d.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}(?![\d.])"),
    "calendar date": re.compile(rf"\b20\d\d-[01]\d-[0-3]\d\b|\b[0-3]?\d {MONTH} 20\d\d\b|\b{MONTH} [0-3]?\d,? 20\d\d\b"),
}


def _tracked():
    """The files git tracks (None outside a git checkout)."""
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return {ROOT / p for p in out.stdout.decode().split("\0") if p}


def _files():
    tracked = _tracked()
    for base in SCAN:
        paths = [base] if base.is_file() else sorted(base.rglob("*")) if base.exists() else []
        for p in paths:
            if (p.is_file() and p.suffix in SUFFIXES and "__pycache__" not in p.parts
                    and (tracked is None or p in tracked) and not any(p == s or s in p.parents for s in SKIP)):
                yield p


def _hits(pattern):
    out = []
    for p in _files():
        for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if pattern.search(line):
                out.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()[:120]}")
    return out


def test_no_device_folder_or_device_reference():
    tracked = _tracked()
    files = tracked if tracked is not None else {p for p in ROOT.rglob("*") if ".git" not in p.parts}
    hits = sorted(str(p.relative_to(ROOT)) for p in files
                  if p.relative_to(ROOT).parts[0] == "configs" or re.search(r"-lab[-.]", p.name))
    assert not hits, "device data in the repository:\n" + "\n".join(hits)


@pytest.mark.parametrize("kind", list(PATTERNS))
def test_no_device_data(kind):
    hits = _hits(PATTERNS[kind])
    assert not hits, f"{kind} found:\n" + "\n".join(hits[:20])


def test_no_forbidden_words():
    words = [w.strip() for w in os.environ.get("QSEA_FORBIDDEN_WORDS", "").split(";") if w.strip()]
    if not words:
        pytest.skip("QSEA_FORBIDDEN_WORDS not set")
    hits = _hits(re.compile("|".join(re.escape(w) for w in words), re.I))
    assert not hits, "forbidden words found:\n" + "\n".join(hits[:20])
