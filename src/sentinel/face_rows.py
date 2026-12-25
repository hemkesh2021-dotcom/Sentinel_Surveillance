"""The order of the Recognition panel's rows (beta.2, demo finding F2): known people first.

A row is one current track's recognition state as the runtime reports it in its status (DemoRuntime._face_rows:
``state``, ``basis`` and, in a track-retention run, ``association``). Its group is decided exactly as the dashboard
decides the row's badge (status_page._person), so the order follows what is displayed, expiry, ambiguity and stream
changes included (each of those changes the state the runtime reports):

1. ``current``: "Known · current match" (the raw state is known on a fresh basis, and no retained association stands);
2. ``retained``: "Known — retained from an earlier match" (a retained association) or "Known · retained" (the raw state
   is known on a retained basis);
3. ``other``: everyone else (unknown, uncertain, not recognized), tentative tracks included.

Within a group the rows keep the order of their stream epoch and track number, which a track keeps for its whole life,
so a row moves only when its group changes, never from one poll to the next on its own. The runtime orders before it
bounds the rows it lists in full (MAX_FACE_ROWS), so a known person is never the one left out; the page orders again,
the same way, whatever it is given. Standard library only; reads fixed labels, never an identity ID.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

GROUPS = ("current", "retained", "other")


def group(row: Mapping[str, Any]) -> str:
    association = row.get("association")
    if isinstance(association, Mapping) and association.get("state") == "retained":
        return "retained"
    if row.get("state") == "known":
        return "current" if row.get("basis") == "fresh" else "retained"
    return "other"


def _number(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else -1


def order(row: Mapping[str, Any]) -> tuple[int, int, int]:
    """The row's place: its group, then its stream epoch and track number."""
    return GROUPS.index(group(row)), _number(row.get("stream_epoch")), _number(row.get("track_id"))
