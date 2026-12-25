"""Everything the user chose in the web app, as one plain object that converts
to core types and round-trips through a compact URL parameter.

Kept free of Streamlit so it can be tested on its own.
"""
from __future__ import annotations

import base64
import json
import zlib
from dataclasses import asdict, dataclass, field, replace

from .models import AFTERNOON, MORNING, SAME, BlockedSlot, Constraints, CourseRequest, Preferences

STATE_VERSION = 1

# Tùy chọn xếp lịch. Times are where HUST's periods start (morning) and end
# (afternoon): 07:30 08:25 09:20 10:15 / 14:55 15:50 16:45 17:30.
EARLY_CHOICES = (450, 505, 560, 615)
LATE_CHOICES = (895, 950, 1005, 1050)
FEW, SPREAD, ANY = "few", "spread", "any"
DAYS_CHOICES = (FEW, SPREAD, ANY)
SESSION_CHOICES = (ANY, MORNING, AFTERNOON, SAME)
DAYS = range(2, 9)  # Thứ 2 ... Chủ nhật

# Weights of the rules that are off in Preferences() (internal, never shown).
SPREAD_FULL_DAY_WEIGHT = 150  # per day with classes in both sessions
SPREAD_BUSIEST_WEIGHT = 1     # per minute of the busiest day
LONG_SESSION_WEIGHT = 2       # per minute beyond 4 hours in one session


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
    # Tùy chọn xếp lịch: what to aim for, never a hard rule.
    days: str = FEW               # DAYS_CHOICES
    session: str = ANY            # SESSION_CHOICES
    early: int | None = 505       # avoid classes starting before; None = don't mind
    late: int | None = 950        # avoid classes ending after; None = don't mind
    lunch: bool = True            # a lunch break of an hour
    idle: bool = True             # few idle hours between classes
    long_block: bool = False      # no more than 4 hours of class in one session
    pe: bool = True               # PE classes in one session
    free_days: list[int] = field(default_factory=list)  # days to keep free if possible

    # --- to core types ---------------------------------------------------------

    def constraints(self) -> Constraints:
        return Constraints(
            min_credits=self.min_credits,
            max_credits=self.max_credits,
            blocked=tuple(BlockedSlot(*b) for b in self.blocked),
        )

    def requests(self) -> list[CourseRequest]:
        return [CourseRequest(c.course_id, c.required, tuple(c.pinned)) for c in self.courses]

    def preferences(self) -> Preferences:
        """The one place where the Tùy chọn choices turn into weights."""
        p = Preferences()
        few, spread = self.days == FEW, self.days == SPREAD
        return replace(
            p,
            early_morning_threshold=self.early or p.early_morning_threshold,
            early_morning_weight=p.early_morning_weight if self.early else 0,
            late_afternoon_threshold=self.late or p.late_afternoon_threshold,
            late_afternoon_weight=p.late_afternoon_weight if self.late else 0,
            unique_day_weight=p.unique_day_weight if few else 0,
            gap_day_weight=p.gap_day_weight if few else 0,
            full_day_weight=SPREAD_FULL_DAY_WEIGHT if spread else 0,
            busiest_day_weight=SPREAD_BUSIEST_WEIGHT if spread else 0,
            session="" if self.session == ANY else self.session,
            lunch_weight=p.lunch_weight if self.lunch else 0,
            idle_weight=p.idle_weight if self.idle else 0,
            long_session_weight=LONG_SESSION_WEIGHT if self.long_block else 0,
            pe_weight=p.pe_weight if self.pe else 0,
            free_days=tuple(self.free_days),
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
            state.chosen = [str(c) for c in state.chosen]
        except (TypeError, ValueError):
            return replace(base, courses=courses)
        return _checked(state)


def _checked(state: UIState) -> UIState:
    """Tùy chọn values that aren't one of the choices fall back to the default."""
    base = UIState()
    allowed = {"days": DAYS_CHOICES, "session": SESSION_CHOICES,
               "early": (None, *EARLY_CHOICES), "late": (None, *LATE_CHOICES)}
    for name, choices in allowed.items():
        if getattr(state, name) not in choices:
            setattr(state, name, getattr(base, name))
    for name in ("lunch", "idle", "long_block", "pe"):
        if not isinstance(getattr(state, name), bool):
            setattr(state, name, getattr(base, name))
    days = state.free_days if isinstance(state.free_days, list) else []
    state.free_days = sorted({d for d in days if isinstance(d, int) and d in DAYS})
    return state


def to_json(state: UIState) -> str:
    """The same choices as the link, as a readable file."""
    return json.dumps(state.to_dict(), ensure_ascii=False, indent=2)


def from_json(text: str | bytes) -> UIState | None:
    """None if the file isn't one of ours."""
    try:
        data = json.loads(text)
    except (ValueError, UnicodeDecodeError):
        return None
    return UIState.from_dict(data) if isinstance(data, dict) else None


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
