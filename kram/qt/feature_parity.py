"""What the Qt front end has no marker or no test for, and why (docs/PARITY.md, "Markers"). Read from the source by
tests/parity_scan.py, not imported."""
from ..app.parity import Feature

UNTESTED = {
    Feature.DIALOG_APPLY_CANNOT_APPLY: "the buttons are not tested",
}
