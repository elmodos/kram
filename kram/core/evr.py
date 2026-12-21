"""Version order for sorting table columns; the backend compares two versions (compare_versions)."""
import functools
from collections.abc import Callable, Iterable


def evr_ranks(evrs: Iterable[str], compare: Callable[[str, str], int]) -> dict[str, int]:
    """Map each version to its position in the order of `compare`. Sorting ~20k unique versions once is far cheaper
    than comparing them inside every table sort."""
    unique = sorted(set(evrs) - {""})
    unique.sort(key=functools.cmp_to_key(compare))
    return {evr: i for i, evr in enumerate(unique)}
