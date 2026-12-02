"""A stand-in for what the tracker published, for the tests of the zones the dashboard shows (beta.2 S3).

The real core (EdgeCore, with the zone rules' opt-in trace) is given the test's person boxes on each frame the live
view makes a picture of. The page's marks come from the real ``zone_overlay.ZoneView``; the rule's own decisions on the
same frame are kept beside them (``decisions``), as the oracle: the point the rule tested, whether it was in the zone,
and what the rule did with the detection. Synthetic boxes only; no camera, no model.
"""

from __future__ import annotations

import base64
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from sentinel.config import SentinelConfig
from sentinel.contracts import FrameRef, NormalizedBox, TrackObservation, TrackStatus
from sentinel.rules.zones import ZoneDecision
from sentinel.runtime import EdgeCore
from sentinel.zone_overlay import ZoneView, frame_token

# A 640x480 JPEG of one flat grey (made in Chromium: a canvas filled with #808080, quality 0.5): a real 4:3 picture
# for the browser to decode, whose own pixels are told apart from the black bars beside it in a screenshot.
PICTURE_4X3 = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/4gHYSUNDX1BST0ZJTEUAAQEAAAHIAAAAAAQwAABtbnRyUkdCIFhZWiAH4AABAAEAAAAAAABhY3NwAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAQAA9tYAAQAAAADTLQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAlk"
    "ZXNjAAAA8AAAACRyWFlaAAABFAAAABRnWFlaAAABKAAAABRiWFlaAAABPAAAABR3dHB0AAABUAAAABRyVFJDAAABZAAAAChnVFJDAAABZAAAAChiVF"
    "JDAAABZAAAAChjcHJ0AAABjAAAADxtbHVjAAAAAAAAAAEAAAAMZW5VUwAAAAgAAAAcAHMAUgBHAEJYWVogAAAAAAAAb6IAADj1AAADkFhZWiAAAAAA"
    "AABimQAAt4UAABjaWFlaIAAAAAAAACSgAAAPhAAAts9YWVogAAAAAAAA9tYAAQAAAADTLXBhcmEAAAAAAAQAAAACZmYAAPKnAAANWQAAE9AAAApbAA"
    "AAAAAAAABtbHVjAAAAAAAAAAEAAAAMZW5VUwAAACAAAAAcAEcAbwBvAGcAbABlACAASQBuAGMALgAgADIAMAAxADb/2wBDABALDA4MChAODQ4SERAT"
    "GCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/2wBDARESEhgVGC8aGi9jQjhCY2NjY2NjY2NjY2NjY2NjY2"
    "NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2P/wAARCAHgAoADASIAAhEBAxEB/8QAFAABAAAAAAAAAAAAAAAAAAAAAP/EABQQAQAAAAAA"
    "AAAAAAAAAAAAAAD/xAAUAQEAAAAAAAAAAAAAAAAAAAAA/8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAwDAQACEQMRAD8AAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA/9k="
)
People = dict[int, tuple[NormalizedBox, TrackStatus]]


def box_at(x: float, y: float, width: float = 0.1, height: float = 0.5) -> NormalizedBox:
    """A person's box whose bottom centre (the zone rule's default point, the foot point) is (x, y)."""
    return NormalizedBox(x1=max(0.0, x - width / 2), y1=max(0.0, y - height), x2=min(1.0, x + width / 2), y2=y)


class Tracked:
    """The zone source a StatusServer is given (``zones=lambda: tracked``): ``saved`` and ``marks`` as the runtime's
    ZoneView gives them, for the people the test placed: a dictionary (track ID -> (box, status)), or a function of
    the frame that returns one, so that every frame can have its own numbers. A track that was placed and is then
    left out stays current in the core until it expires, as one the detector missed.

    ``late``: as in a run, where the live view takes a frame before the tracker has processed it: a picture's
    request is answered from what was recorded before its own frame (an earlier frame's marks, named as such), and
    its own frame is processed only afterwards. Otherwise its own frame is processed first."""

    def __init__(self, config: SentinelConfig, camera: Any, *, kept: int = 256) -> None:
        self.view = ZoneView(config.zones)
        self.decisions: OrderedDict[str, tuple[ZoneDecision, ...]] = OrderedDict()  # by the frame's token
        self.late = False
        self._people: People | Callable[[FrameRef], People] = {}
        self._core = EdgeCore(config, camera.clock, None, zone_trace=True)
        self._camera = camera
        self._kept = kept
        self._lock = threading.Lock()
        self._newest: tuple[int, int] = (-1, -1)

    def place(self, people: People | Callable[[FrameRef], People]) -> None:
        with self._lock:
            self._people = people if callable(people) else dict(people)

    def saved(self) -> list[dict[str, Any]]:
        return self.view.saved()

    def _process(self, frame: FrameRef) -> None:
        if (frame.stream_epoch, frame.frame_seq) <= self._newest:
            return
        self._newest = (frame.stream_epoch, frame.frame_seq)
        people = self._people(frame) if callable(self._people) else self._people
        persons = [TrackObservation.detected(frame, track_id=track, box=box, confidence=0.9, status=status)
                   for track, (box, status) in sorted(people.items())]
        output = self._core.on_frame(frame, persons, self._camera.stamper.current_stream)
        self.view.record(frame, output.state.people, frozenset(people))
        self.decisions[frame_token(frame)] = tuple(output.zone_trace)
        while len(self.decisions) > self._kept:
            self.decisions.popitem(last=False)

    def marks(self, frame: FrameRef | None = None, *, wait_s: float = 0.0, zones: Any = None) -> dict[str, Any] | None:
        """``zones``: the editor's draft, tested in place of the run's zones (ZoneView.marks)."""
        with self._lock:
            if frame is None or not self.late:
                if frame is not None:
                    self._process(frame)
                return self.view.marks(frame, zones=zones)
            marks = self.view.marks(frame, zones=zones)  # what a request finds before the frame's own step has run
            self._process(frame)
            return marks
