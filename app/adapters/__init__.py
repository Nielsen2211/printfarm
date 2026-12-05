"""Printer connections. To add a new brand: subclass PrinterAdapter and register it here."""
from .anycubic import AnycubicAdapter
from .bambu import BambuAdapter
from .creality import CrealityAdapter
from .elegoo import ElegooAdapter
from .base import PrinterAdapter
from .moonraker import MoonrakerAdapter
from .octoprint import OctoPrintAdapter
from .prusalink import PrusaLinkAdapter
from .simulator import SimulatorAdapter

ADAPTERS: dict[str, type[PrinterAdapter]] = {
    a.kind: a for a in (BambuAdapter, PrusaLinkAdapter, ElegooAdapter, CrealityAdapter, AnycubicAdapter,
                    MoonrakerAdapter, OctoPrintAdapter, SimulatorAdapter)
}

__all__ = ["ADAPTERS", "PrinterAdapter"]
