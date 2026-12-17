"""Everything the user chose in the web app, as one plain object that converts
to core types and round-trips through a compact URL parameter.

Kept free of Streamlit so it can be tested on its own.
"""
from __future__ import annotations

import base64
import json
import zlib
from dataclasses import asdict, dataclass, field, replace

from .models import BlockedSlot, Constraints, CourseRequest

STATE_VERSION = 1


@dataclass
class CoursePick:
    course_id: str
    required: bool = True
    pinned: list[str] = field(default_factory=list)


@dataclass
class UIState:
    semester: str | None = None
    courses: list[CoursePick] = field(default_factory=list)
    min_credits: int = 14
    max_credits: int = 20
    blocked: list[tuple[int, int, int]] = field(default_factory=list)  # (dotw, start, end)
    # Classes of the schedule being shown, with the user's edits; empty = none yet.
    chosen: list[str] = field(default_factory=list)

    # --- to core types ---------------------------------------------------------

    def constraints(self) -> Constraints:
        return Constraints(
            min_credits=self.min_credits,
            max_credits=self.max_credits,
            blocked=tuple(BlockedSlot(*b) for b in self.blocked),
        )

    def requests(self) -> list[CourseRequest]:
        return [CourseRequest(c.course_id, c.required, tuple(c.pinned)) for c in self.courses]

    # --- serialisation ---------------------------------------------------------

    def to_dict(self) -> dict:
        """Only fields that differ from the defaults, to keep shared links short."""
        defaults = asdict(UIState())
        d = {k: v for k, v in asdict(self).items() if v != defaults[k]}
        d["v"] = STATE_VERSION
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "UIState":
        """Lenient: unknown keys are dropped, bad values fall back to defaults."""
        base = cls()
        try:
            courses = [CoursePick(str(c["course_id"]), bool(c.get("required", True)),
                                  [str(p) for p in c.get("pinned", [])])
                       for c in d.get("courses", [])]
        except (TypeError, KeyError, AttributeError):
            courses = []
        fields = {k: v for k, v in d.items() if k in base.__dataclass_fields__ and k != "courses"}
        try:
            state = replace(base, courses=courses, **fields)
            state.blocked = [tuple(int(x) for x in b) for b in state.blocked]
            state.chosen = [str(c) for c in state.chosen]
            return state
        except (TypeError, ValueError):
            return replace(base, courses=courses)


def encode(state: UIState) -> str:
    raw = json.dumps(state.to_dict(), separators=(",", ":"), ensure_ascii=False).encode()
    return base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")


def decode(token: str) -> UIState | None:
    """None if the token is missing or unreadable (e.g. a mangled link)."""
    if not token:
        return None
    try:
        raw = zlib.decompress(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None
        return UIState.from_dict(data)
    except (ValueError, zlib.error):
        return None
