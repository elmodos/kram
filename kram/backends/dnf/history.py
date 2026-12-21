"""dnf's transaction history (`dnf5 history`), read through libdnf5; what is shown of it: kram.core.history.

The history lives in /usr/lib/sysimage/libdnf5/transaction_history.sqlite, readable without root. Reading the
transactions alone takes milliseconds; their packages take ~5 ms per transaction (a thousand transactions: seconds),
so they are read in chunks, see `read_items`."""
import os
import sqlite3

from ...core.history import HistoryItem, HistoryTransaction
from ...core.model import ENVIRONMENT_PREFIX, Reason

# libdnf5.transaction.TransactionItemAction_* -> HistoryItem.action
ITEM_ACTIONS = {1: "install", 2: "upgrade", 3: "downgrade", 4: "reinstall", 5: "remove", 6: "replaced", 7: "reason"}
# libdnf5.transaction.TransactionItemReason_* -> Reason (0 none, 3 clean: no reason to show)
ITEM_REASONS = {1: Reason.DEPENDENCY, 2: Reason.USER, 4: Reason.WEAK, 5: Reason.GROUP, 6: Reason.EXTERNAL}
STATE_OK = 2  # libdnf5.transaction.TransactionState_OK


def _evr(p) -> str:
    epoch = p.get_epoch()
    return f"{epoch + ':' if epoch and epoch != '0' else ''}{p.get_version()}-{p.get_release()}"


def _history(base):
    import libdnf5
    return libdnf5.transaction.TransactionHistory(base)


def read_transactions(base) -> list[HistoryTransaction]:
    """Every transaction, the newest first, without their packages."""
    return sorted((HistoryTransaction(t.get_id(), t.get_dt_start(), t.get_user_id(), t.get_description() or "",
                                      t.get_comment() or "", t.get_state() == STATE_OK)
                   for t in _history(base).list_all_transactions()), key=lambda t: t.id, reverse=True)


def read_items(base, ids: list[int]) -> dict[int, tuple[HistoryItem, ...]]:
    """The packages of the transactions with these ids."""
    if not ids:
        return {}
    wanted = set(ids)
    found = {}
    # list_transactions(first, last) takes a range; the ids of a chunk are close together
    for t in _history(base).list_transactions(min(ids), max(ids)):
        if t.get_id() in wanted:
            found[t.get_id()] = tuple(
                HistoryItem(p.get_name(), p.get_arch(), _evr(p), ITEM_ACTIONS.get(p.get_action(), "other"),
                            ITEM_REASONS.get(p.get_reason()), p.get_repoid())
                for p in t.get_packages())
    comps = read_comps(base, ids)
    for tid in ids:
        if comps is None:  # a row of its own, so that the history and undo can say so
            marker = HistoryItem("", "", "", UNREADABLE_ACTION, None, "", comps="unreadable")
            found[tid] = found.get(tid, ()) + (marker,)
        else:
            found[tid] = found.get(tid, ()) + comps.get(tid, ())
    return found


UNREADABLE_ACTION = "unreadable"


def read_comps(base, ids: list[int]) -> dict[int, tuple[HistoryItem, ...]] | None:
    """The comps groups and environments of these transactions, from dnf's history database: libdnf5's Python
    bindings return them as an unusable SWIG pointer. Read-only. None when the database cannot be read: an empty
    result would look like a transaction without groups."""
    path = os.path.join(base.get_config().transaction_history_dir, "transaction_history.sqlite")
    marks = ",".join("?" * len(ids))
    query = f"""
        SELECT ti.trans_id, ti.action_id, ti.reason_id, 'group', g.groupid, g.name, g.translated_name
          FROM trans_item ti JOIN comps_group g ON g.item_id = ti.item_id WHERE ti.trans_id IN ({marks})
        UNION ALL
        SELECT ti.trans_id, ti.action_id, ti.reason_id, 'environment', e.environmentid, e.name, e.translated_name
          FROM trans_item ti JOIN comps_environment e ON e.item_id = ti.item_id WHERE ti.trans_id IN ({marks})"""
    found: dict[int, tuple[HistoryItem, ...]] = {}
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            rows = db.execute(query, [*ids, *ids]).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    for tid, action, reason, kind, cid, name, translated in rows:
        item = HistoryItem(translated or name, cid, "", ITEM_ACTIONS.get(action, "other"), ITEM_REASONS.get(reason),
                           "", comps=kind)
        found[tid] = found.get(tid, ()) + (item,)
    return found


def comps_install_times(base) -> dict[str, int]:
    """When each comps group and environment was last installed (GroupInfo.key -> seconds since the epoch), by a
    transaction that finished; from dnf's history database, {} when it cannot be read."""
    path = os.path.join(base.get_config().transaction_history_dir, "transaction_history.sqlite")
    query = f"""
        SELECT g.groupid, MAX(t.dt_begin) FROM trans t JOIN trans_item ti ON ti.trans_id = t.id
          JOIN comps_group g ON g.item_id = ti.item_id WHERE ti.action_id = 1 AND t.state_id = {STATE_OK}
         GROUP BY g.groupid
        UNION ALL
        SELECT '{ENVIRONMENT_PREFIX}' || e.environmentid, MAX(t.dt_begin) FROM trans t
          JOIN trans_item ti ON ti.trans_id = t.id JOIN comps_environment e ON e.item_id = ti.item_id
         WHERE ti.action_id = 1 AND t.state_id = {STATE_OK} GROUP BY e.environmentid"""
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return dict(db.execute(query).fetchall())
        finally:
            db.close()
    except sqlite3.Error:
        return {}
