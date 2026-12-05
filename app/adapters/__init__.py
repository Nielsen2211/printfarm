"""Printer connections. To add a new brand: subclass PrinterAdapter and register it here."""
from .bambu import BambuAdapter
from .base import PrinterAdapter
from .moonraker import MoonrakerAdapter
from .octoprint import OctoPrintAdapter
from .simulator import SimulatorAdapter

ADAPTERS: dict[str, type[PrinterAdapter]] = {
    a.kind: a for a in (BambuAdapter, MoonrakerAdapter, OctoPrintAdapter, SimulatorAdapter)
}

__all__ = ["ADAPTERS", "PrinterAdapter"]
