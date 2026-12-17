"""Everything the user chose in the web app, as one plain object that converts
to core types and round-trips through a compact URL parameter.

Kept free of Streamlit so it can be tested on its own.
"""
from __future__ import annotations

import base64
import json
import zlib
from dataclasses import asdict, dataclass, field, replace

from .models import BlockedSlot, Constraints, CourseRequest, Preferences, SolverSettings

STATE_VERSION = 1

# How much a preference matters. Index into LEVEL_MULTIPLIERS; "Vừa" = the
# default weight, "Không" switches the penalty off.
LEVELS = ("Không", "Ít", "Vừa", "Nhiều")
LEVEL_MULTIPLIERS = (0.0, 0.5, 1.0, 2.0)
DEFAULT_LEVEL = 2

_DEFAULT = Preferences()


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

    early_threshold: int = _DEFAULT.early_morning_threshold
    early_level: int = DEFAULT_LEVEL
    late_threshold: int = _DEFAULT.late_afternoon_threshold
    late_level: int = DEFAULT_LEVEL
    days_level: int = DEFAULT_LEVEL
    gap_level: int = DEFAULT_LEVEL

    target_count: int = 10
    diversity_ratio: float = 0.3
    custom_weights: dict[str, int] | None = None  # Advanced: overrides the levels

    # --- to core types ---------------------------------------------------------

    def level_weights(self) -> dict[str, int]:
        def w(default, level):
            return round(default * LEVEL_MULTIPLIERS[level])
        return {
            "early_morning_weight": w(_DEFAULT.early_morning_weight, self.early_level),
            "late_afternoon_weight": w(_DEFAULT.late_afternoon_weight, self.late_level),
            "unique_day_weight": w(_DEFAULT.unique_day_weight, self.days_level),
            "gap_day_weight": w(_DEFAULT.gap_day_weight, self.gap_level),
        }

    def preferences(self) -> Preferences:
        weights = self.custom_weights if self.custom_weights is not None else self.level_weights()
        return Preferences(
            early_morning_threshold=self.early_threshold,
            late_afternoon_threshold=self.late_threshold,
            **weights,
        )

    def constraints(self) -> Constraints:
        return Constraints(
            min_credits=self.min_credits,
            max_credits=self.max_credits,
            blocked=tuple(BlockedSlot(*b) for b in self.blocked),
        )

    def requests(self) -> list[CourseRequest]:
        return [CourseRequest(c.course_id, c.required, tuple(c.pinned)) for c in self.courses]

    def solver_settings(self, max_time_per_round: float | None = None) -> SolverSettings:
        return SolverSettings(
            target_count=self.target_count,
            diversity_ratio=self.diversity_ratio,
            max_time_per_round=max_time_per_round,
        )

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
            for name in ("early_level", "late_level", "days_level", "gap_level"):
                if getattr(state, name) not in range(len(LEVELS)):
                    setattr(state, name, DEFAULT_LEVEL)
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
