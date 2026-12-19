"""Perception layer with bounded frame queue and change detection.

Frames are stamped at capture time. When inference runs late, stale frames are
dropped rather than queued, so the model never acts on a screen state that no
longer exists.
"""
from __future__ import annotations

import time
from collections import deque
from typing import Callable, Optional

from .models import UIFrame


class FrameQueue:
    """Keep at most `maxlen` frames; always read the newest."""

    def __init__(self, maxlen: int = 4):
        self._q: deque[UIFrame] = deque(maxlen=maxlen)
        self._last_fingerprint: Optional[str] = None
        self._frame_counter = 0

    def push(self, frame: UIFrame) -> bool:
        """Returns True if the frame represents a visible change.

        The version only advances when the screen actually changes. Re-observing
        an unchanged screen must not invalidate an action planned from it.
        """
        changed = frame.fingerprint != self._last_fingerprint
        if changed:
            self._frame_counter += 1
            self._last_fingerprint = frame.fingerprint
        frame.frame_id = self._frame_counter
        self._q.append(frame)
        return changed

    def newest(self) -> Optional[UIFrame]:
        return self._q[-1] if self._q else None

    def clear(self) -> None:
        self._q.clear()
        self._last_fingerprint = None

    @property
    def version(self) -> int:
        return self._frame_counter


class Perception:
    """Polls a screen source, stamps frames, and exposes the freshest one."""

    def __init__(self, screen_source: Callable[[], UIFrame], maxlen: int = 4):
        self.source = screen_source
        self.queue = FrameQueue(maxlen=maxlen)
        self.observations = 0

    def observe(self) -> tuple[UIFrame, bool]:
        frame = self.source()
        if not frame.captured_at_ms:
            frame.captured_at_ms = int(time.time() * 1000)
        changed = self.queue.push(frame)
        if changed:
            self.observations += 1
        return frame, changed

    def current(self) -> Optional[UIFrame]:
        return self.queue.newest()

    @property
    def version(self) -> int:
        return self.queue.version
