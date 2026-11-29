"""What the GTK front end has no marker or no test for, and why (docs/PARITY.md, "Markers"). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

UNTESTED = {
    Feature.DIALOG_APPLY_CANNOT_APPLY: "the buttons are not tested",
    Feature.DIALOG_APPLY_FREE_SPACE: "not tested in GTK",
    Feature.DIALOG_APPLY_SKIPPED: "not tested in GTK",
}
