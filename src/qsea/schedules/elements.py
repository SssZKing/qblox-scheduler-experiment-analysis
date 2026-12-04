"""Calibration parameters of a transmon that qblox-applications' ``BasicTransmonElement`` does not have.

The e-f (1-2) pi pulse lives on the element, as ``rxy12``, next to the element's own ``rxy`` (0-1) and ``clock_freqs.f12``:
a Gaussian DRAG pulse played on ``<element>:fs`` with clock ``<element>.12``. As an element field it is part of the
device JSON (so every dataset snapshot records it) and is restored with the element's other parameters; each qubit has
its own value.

qblox-scheduler elements are pydantic models with a fixed set of fields, so a submodule cannot be attached to an
existing ``BasicTransmonElement`` as in qqea. Instead:

* :class:`TransmonElementEF` is a ``BasicTransmonElement`` with the ``rxy12`` field (element type
  ``"TransmonElementEF"``, so ``QuantumDevice`` JSON round trips keep it);
* :func:`add_rxy12` sets values on an element that has it, or, given the ``QuantumDevice``, replaces a
  ``BasicTransmonElement`` of that device with an equal :class:`TransmonElementEF` and returns its ``rxy12``.

Changes from qqea: the DRAG coefficient is ``beta`` (as for ``rxy``) instead of ``motzoi``; :func:`add_rxy12` still
accepts ``motzoi`` and converts it (:func:`qsea.device.drag_beta_from_motzoi`).

The e-f builders of :mod:`qsea.schedules.single_qubit` take an explicit ``e2f_amp`` / ``e2f_duration`` first, then the
element's ``rxy12`` (:func:`element_rxy12`).
"""

from __future__ import annotations

import math
import weakref
from typing import Literal

from qblox_applications.qblox_scheduler.superconducting.transmon import BasicTransmonElement
from qblox_applications.qblox_scheduler.superconducting.transmon.device_element.transmon_element import RxyDRAG
from qblox_scheduler.structure.model import Numbers, Parameter

RXY12_DEFAULT_DURATION = 400e-9     # default e-f pulse length (a pulse-shape choice, not a calibration)


class Rxy12(RxyDRAG):
    """Parameters of the e-f (1-2) pi pulse: ``amp180`` (NaN until calibrated), ``beta``, ``duration``."""

    duration: float = Parameter(
        initial_value=RXY12_DEFAULT_DURATION,
        unit="s",
        vals=Numbers(min_value=0, max_value=1),
    )
    """Duration of the e-f pulse."""


class TransmonElementEF(BasicTransmonElement):
    """``BasicTransmonElement`` with the e-f pulse submodule ``rxy12`` (:class:`Rxy12`)."""

    element_type: Literal["TransmonElementEF"] = "TransmonElementEF"  # type: ignore[assignment]

    rxy12: Rxy12

    def model_post_init(self, context, /) -> None:
        super().model_post_init(context)
        _ELEMENTS[self.name] = self


# The TransmonElementEF objects of this process by name (the latest of a name wins), so that builders that take a
# qubit by name find its rxy12 as qqea did through qcodes' instrument registry.
_ELEMENTS: weakref.WeakValueDictionary[str, TransmonElementEF] = weakref.WeakValueDictionary()


def _set_values(sub: Rxy12, values: dict) -> Rxy12:
    values = dict(values)
    if "motzoi" in values:
        from qsea.device import drag_beta_from_motzoi

        duration = values.get("duration", sub.duration)
        values.setdefault("beta", drag_beta_from_motzoi(values.pop("motzoi"), duration))
    for par, value in values.items():
        setattr(sub, par, value)
    return sub


def add_rxy12(element, quantum_device=None, **values) -> Rxy12:
    """The ``rxy12`` submodule of ``element``, with the given parameter values set.

    ``element`` is an element or its name. If it is a plain ``BasicTransmonElement``, ``quantum_device`` is needed: the
    element is replaced in that device by an equal :class:`TransmonElementEF` (same name and values). Code holding the
    old element object keeps the old object, so look the element up again (``quantum_device.get_element(name)``).
    """
    name = getattr(element, "name", element)
    if quantum_device is not None:
        element = quantum_device.get_element(name)
    if isinstance(element, str):
        raise TypeError(f"add_rxy12({name!r}) needs the element or the quantum_device")
    if not isinstance(element, TransmonElementEF):
        if quantum_device is None:
            raise TypeError(
                f"{name} is a {type(element).__name__}, which has no rxy12 field; pass quantum_device= to "
                "replace it with a TransmonElementEF, or create the element as TransmonElementEF."
            )
        data = element.model_dump()
        data["element_type"] = "TransmonElementEF"
        new = TransmonElementEF.model_validate(data)
        quantum_device.remove_element(name)
        quantum_device.add_element(new)
        element = new
    return _set_values(element.rxy12, values)


def element_rxy12(qubit, quantum_device=None) -> Rxy12 | None:
    """The ``rxy12`` submodule of ``qubit``, or None.

    ``qubit`` is an element or the name of one: of ``quantum_device`` if given, else the last
    :class:`TransmonElementEF` of that name created in this process.
    """
    element = qubit
    if isinstance(qubit, str):
        if quantum_device is None:
            element = _ELEMENTS.get(qubit)
        else:
            try:
                element = quantum_device.get_element(qubit)
            except (KeyError, ValueError):
                return None
    return getattr(element, "rxy12", None)


def rxy12_is_calibrated(sub: Rxy12 | None) -> bool:
    """Whether ``sub`` holds a calibrated e-f amplitude."""
    return sub is not None and math.isfinite(sub.amp180)
