"""RPM version ordering."""
import rpm


def split_evr(evr: str) -> tuple[str, str, str]:
    """'1:2.3-4.fc44' -> ('1', '2.3', '4.fc44'); epoch defaults to '0'."""
    epoch, sep, rest = evr.partition(":")
    if not sep:
        epoch, rest = "0", evr
    version, _, release = rest.rpartition("-")
    if not version:  # no release part
        version, release = release, ""
    return epoch, version, release


def evr_cmp(a: str, b: str) -> int:
    return rpm.labelCompare(split_evr(a), split_evr(b))
