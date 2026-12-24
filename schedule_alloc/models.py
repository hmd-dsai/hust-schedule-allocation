"""Plain data types shared by every layer. No I/O, no pandas, no OR-Tools."""
from __future__ import annotations

from dataclasses import dataclass, field

# Credits HUST lets a student register for in one semester.
MIN_CREDITS, MAX_CREDITS = 8, 24

MINUTES_PER_DAY = 1440
MINUTES_PER_WEEK = 7 * MINUTES_PER_DAY

# Class types as they appear in the timetable's 'Loại_lớp' column.
LT = "LT"          # lecture, attached to one or more BT sections
BT = "BT"          # exercise section; selecting one implies its LT
LT_BT = "LT+BT"    # combined lecture + exercise, selected on its own
TN = "TN"          # lab/practicum: a separate lab next to LT/BT/LT+BT, else
                   # registered on its own (see Course.lab_sections)
TH = "TH"          # workshop practice
# Anything else (ĐA, ĐATN, TT, TTTN, KLTN...: projects, internships, theses) is
# registered on its own, like LT+BT.

# Types that meet at set times. The others are mostly arranged with the
# lecturer, so having no time is normal for them.
TIMED_TYPES = (LT, BT, LT_BT, TN, TH)


@dataclass(frozen=True)
class Interval:
    """One weekly meeting of a section. A section may have several (different
    days, or the same slot in a different room for some weeks)."""
    dotw: int            # HUST day numbering: 2 = Monday ... 8 = Sunday
    day_start: int       # minutes since midnight
    day_end: int
    room: str
    weeks: tuple[int, ...]  # weeks this meeting happens (timetable numbering)

    @property
    def abs_start(self) -> int:
        """Minutes since 00:00 Monday."""
        return (self.dotw - 2) * MINUTES_PER_DAY + self.day_start

    @property
    def abs_end(self) -> int:
        return (self.dotw - 2) * MINUTES_PER_DAY + self.day_end


@dataclass(frozen=True)
class Section:
    """A registrable class (one 'Mã_lớp')."""
    class_id: str
    type: str | None
    attached_class_id: str | None
    intervals: tuple[Interval, ...]
    note: str = ""          # 'Ghi_chú' - informational only, doesn't restrict registration
    closed: bool = False    # 'Trạng_thái' = 'Kết thúc ĐK': registration is over
    untimed: bool = False   # some or all meetings have no time yet
    unclear_weeks: str = ""  # parts of 'Tuần' that make no sense, e.g. '39-30'
    needs_lab: bool = False  # 'Cần_TN' is set
    lecture_missing: bool = False  # attached to an LT that isn't in the timetable


@dataclass(frozen=True)
class Course:
    course_id: str
    name: str
    name_en: str
    credits: int
    sections: tuple[Section, ...]

    @property
    def lab_sections(self) -> tuple[Section, ...]:
        """TN classes taken next to a lecture or exercise class. In a course with
        no LT / BT / LT+BT (labs only, or a lab or a project as in MS4312), TN
        classes are the course's own classes instead."""
        if not any(s.type in (LT, BT, LT_BT) for s in self.sections):
            return ()
        return tuple(s for s in self.sections if s.type == TN)

    @property
    def reg_sections(self) -> tuple[Section, ...]:
        """Everything that isn't a lab."""
        labs = self.lab_sections
        return tuple(s for s in self.sections if s not in labs)

    @property
    def needs_lab(self) -> bool:
        """A lab is required: some class has 'Cần_TN' set. Otherwise the course's
        labs are left out unless one is pinned (BF3525 in 20262)."""
        return any(s.needs_lab for s in self.sections)


@dataclass(frozen=True)
class Issue:
    """Something about the timetable data the user or maintainer should know.
    validation.describe() turns it into text."""
    code: str
    course_id: str | None = None
    class_ids: tuple[str, ...] = ()
    detail: str = ""


@dataclass(frozen=True)
class Timetable:
    semester: str
    courses: dict[str, Course]  # keyed by course_id, in file order
    issues: tuple[Issue, ...] = ()  # rows that were repaired or left out

    def excluded(self, course_id: str) -> dict[str, str]:
        """Classes of a course left out of the timetable: class ID -> reason
        ('cancelled' or 'bad_time')."""
        return {cid: i.code for i in self.issues
                if i.course_id == course_id and i.code in ("cancelled", "bad_time")
                for cid in i.class_ids}


@dataclass(frozen=True)
class CourseRequest:
    """What the user asked for: one course, and optionally the exact sections."""
    course_id: str
    required: bool = True
    pinned_class_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class SelectedCourse:
    """A requested course narrowed down to the sections the solver may pick."""
    course: Course
    required: bool
    sections: tuple[Section, ...]
    # What `sections` was before pins narrowed it (None = every section).
    candidates: tuple[Section, ...] | None = None

    @property
    def reg_sections(self) -> tuple[Section, ...]:
        labs = self.course.lab_sections
        return tuple(s for s in self.sections if s not in labs)

    @property
    def lab_sections(self) -> tuple[Section, ...]:
        labs = self.course.lab_sections
        return tuple(s for s in self.sections if s in labs)


@dataclass(frozen=True)
class BlockedSlot:
    """A weekly time the user can't attend (job, club...): no class may overlap it."""
    dotw: int    # HUST day numbering: 2 = Monday ... 8 = Sunday
    start: int   # minutes since midnight
    end: int

    def overlaps(self, iv: Interval) -> bool:
        return iv.dotw == self.dotw and iv.day_start < self.end and self.start < iv.day_end


@dataclass(frozen=True)
class Constraints:
    """Hard rules: a schedule that breaks one is never returned."""
    min_credits: int = 14
    max_credits: int = 20
    blocked: tuple[BlockedSlot, ...] = ()


NOON = 720  # a meeting starting before 12:00 is in the morning session, else the afternoon


def is_pe(course_id: str) -> bool:
    """Physical education (Giáo dục thể chất): PE1010Q, PE2101..."""
    return course_id.startswith("PE")


MORNING, AFTERNOON, SAME = "morning", "afternoon", "same"  # Preferences.session


@dataclass(frozen=True)
class Preferences:
    """What makes one timetable nicer than another: each adds penalty points per
    week, and the solver minimizes the total. A weight of 0 turns a rule off.
    Internal - users never see points. The defaults are the web app's defaults."""
    early_morning_threshold: int = 505   # 08:25
    early_morning_weight: int = 100      # per meeting starting before the threshold
    late_afternoon_threshold: int = 950  # 15:50
    late_afternoon_weight: int = 50      # per meeting ending after the threshold
    unique_day_weight: int = 300         # per campus day
    gap_day_weight: int = 50             # per empty weekday between campus days
    full_day_weight: int = 0             # per day with classes in both sessions
    busiest_day_weight: int = 0          # per minute of class on the week's busiest day
    session: str = ""                    # MORNING / AFTERNOON: the one to keep to; SAME: either, every day
    session_weight: int = 3              # per minute in the other session (for SAME: in the smaller one)
    lunch_minutes: int = 60
    lunch_weight: int = 150              # per day whose lunch break is shorter than lunch_minutes
    idle_weight: int = 60                # per full hour without class before a class (see
    idle_hours_cap: int = 4              # scoring.idle_hours), up to idle_hours_cap per wait
    long_session_minutes: int = 240
    long_session_weight: int = 0         # per minute of class beyond long_session_minutes in one session
    pe_weight: int = 150                 # per session with a PE class, beyond the first of the week
    free_days: tuple[int, ...] = ()      # days to keep free if possible (HUST numbering)
    free_day_weight: int = 400           # per week one of them has a class


@dataclass(frozen=True)
class Schedule:
    class_ids: tuple[str, ...]  # including the LT a chosen BT is attached to


@dataclass(frozen=True)
class Conflict:
    """One of the user's choices that, together with the others in the same
    explanation, makes every schedule impossible."""
    kind: str                     # 'required' | 'pinned' | 'blocked' | 'min_credits' | 'max_credits'
    course_id: str | None = None  # for 'required' / 'pinned'
    slot: BlockedSlot | None = None


@dataclass
class SolveResult:
    schedule: Schedule | None = None
    warnings: list[Issue] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)  # set when no schedule exists
