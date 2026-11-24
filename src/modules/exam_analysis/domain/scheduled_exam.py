from dataclasses import dataclass
from datetime import date, datetime

from src.shared.const import AggregateRoot

from . import errors, types

_PERSIAN_DIGITS: dict[int, int] = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

_JALALI_MONTH_NAMES: tuple[str, ...] = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)

_PROVIDER_DISPLAY_NAMES: dict[types.ExamProvider, str] = {
    types.ExamProvider.MAZE: "ماز",
    types.ExamProvider.GHALAMCHI: "قلم‌چی",
}


def gregorian_to_jalali(g_date: date) -> tuple[int, int, int]:
    """Converts a Gregorian date to a Jalali (year, month, day) tuple."""
    gy = g_date.year
    gm = g_date.month
    gd = g_date.day
    g_d_m: tuple[int, ...] = (
        0,
        31,
        59,
        90,
        120,
        151,
        181,
        212,
        243,
        273,
        304,
        334,
    )
    gy2 = gy + 1 if gm > 2 else gy
    days = (
        355666
        + (365 * gy)
        + ((gy2 + 3) // 4)
        - ((gy2 + 99) // 100)
        + ((gy2 + 399) // 400)
        + gd
        + g_d_m[gm - 1]
    )
    jy = -1595 + (33 * (days // 12053))
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)

    return jy, jm, jd


def to_persian_digits(value: int) -> str:
    """Formats an integer using Persian digits."""
    return str(value).translate(_PERSIAN_DIGITS)


def format_exam_title(provider: types.ExamProvider, exam_date: date) -> str:
    """Formats the canonical Persian exam title from provider and date (e.g. 'ماز ۱۷ مهر')."""
    _, jalali_month, jalali_day = gregorian_to_jalali(exam_date)
    provider_label = _PROVIDER_DISPLAY_NAMES[provider]
    day_label = to_persian_digits(jalali_day)
    month_label = _JALALI_MONTH_NAMES[jalali_month - 1]

    return f"{provider_label} {day_label} {month_label}"


def tehran_today(at: datetime) -> date:
    """Returns the calendar date in Asia/Tehran for a timezone-aware datetime."""
    return at.astimezone(types.TEHRAN).date()


@dataclass(frozen=True, kw_only=True)
class ScheduledExamSubjectSection:
    id: types.ScheduledExamSubjectSectionId
    scheduled_exam_subject_id: types.ScheduledExamSubjectId
    section_id: types.SectionId


@dataclass(frozen=True, kw_only=True)
class ScheduledExamSubject:
    id: types.ScheduledExamSubjectId
    scheduled_exam_id: types.ScheduledExamId
    subject_id: types.SubjectId
    total_questions: int
    display_order: int
    sections: tuple[ScheduledExamSubjectSection, ...]

    def __post_init__(self) -> None:
        if self.total_questions <= 0:
            raise errors.InvalidScheduledExam(
                "scheduled exam subject total_questions must be positive"
            )

        if self.display_order < 0:
            raise errors.InvalidScheduledExam(
                "scheduled exam subject display_order must be non-negative"
            )

        if not self.sections:
            raise errors.InvalidScheduledExam(
                "each scheduled exam subject must include at least one section"
            )

        seen_section_ids: set[types.SectionId] = set()
        for entry in self.sections:
            if entry.scheduled_exam_subject_id != self.id:
                raise errors.InvalidScheduledExam(
                    "scheduled exam section must reference its owning scheduled exam subject"
                )

            if entry.section_id in seen_section_ids:
                raise errors.InvalidScheduledExam(
                    f"duplicate section {entry.section_id} in scheduled exam subject"
                )

            seen_section_ids.add(entry.section_id)

    def section_mapping(
        self,
    ) -> dict[types.SectionId, types.ScheduledExamSubjectSectionId]:
        return {entry.section_id: entry.id for entry in self.sections}


class ScheduledExam(AggregateRoot):
    def __init__(
        self,
        *,
        id: types.ScheduledExamId,
        provider: types.ExamProvider,
        curriculum_id: types.CurriculumId,
        exam_season_id: types.ExamSeasonId,
        exam_date: date,
        subjects: tuple[ScheduledExamSubject, ...],
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        super().__init__()
        self.id = id
        self.provider = provider
        self.curriculum_id = curriculum_id
        self.exam_season_id = exam_season_id
        self.exam_date = exam_date
        self.subjects = self._validate_subjects(id, subjects)
        self.created_at = created_at
        self.updated_at = updated_at

    @classmethod
    def create(
        cls,
        *,
        id: types.ScheduledExamId,
        provider: types.ExamProvider,
        curriculum_id: types.CurriculumId,
        exam_season_id: types.ExamSeasonId,
        exam_date: date,
        subjects: tuple[ScheduledExamSubject, ...],
        at: datetime,
    ) -> "ScheduledExam":
        return cls(
            id=id,
            provider=provider,
            curriculum_id=curriculum_id,
            exam_season_id=exam_season_id,
            exam_date=exam_date,
            subjects=subjects,
            created_at=at,
            updated_at=at,
        )

    @staticmethod
    def _validate_subjects(
        scheduled_exam_id: types.ScheduledExamId,
        subjects: tuple[ScheduledExamSubject, ...],
    ) -> tuple[ScheduledExamSubject, ...]:
        if not subjects:
            raise errors.InvalidScheduledExam(
                "scheduled exam must contain at least one subject"
            )
        seen_subject_ids: set[types.SubjectId] = set()
        seen_orders: set[int] = set()
        for subject in subjects:
            if subject.scheduled_exam_id != scheduled_exam_id:
                raise errors.InvalidScheduledExam(
                    "scheduled exam subject must reference its owning scheduled exam"
                )
            if subject.subject_id in seen_subject_ids:
                raise errors.InvalidScheduledExam(
                    f"duplicate subject {subject.subject_id} in scheduled exam"
                )
            if subject.display_order in seen_orders:
                raise errors.InvalidScheduledExam(
                    f"duplicate display_order {subject.display_order} in scheduled exam"
                )
            seen_subject_ids.add(subject.subject_id)
            seen_orders.add(subject.display_order)

        return tuple(sorted(subjects, key=lambda item: item.display_order))

    @property
    def title(self) -> str:
        return format_exam_title(self.provider, self.exam_date)

    def assert_mutable(self, *, today: date) -> None:
        if self.exam_date <= today:
            raise errors.ScheduledExamImmutable(
                f"scheduled exam on {self.exam_date} can no longer be modified or deleted"
            )

    def assert_available_for_student(
        self,
        *,
        season_is_active: bool,
        today: date,
    ) -> None:
        if not season_is_active:
            raise errors.ScheduledExamSeasonInactive(
                "exam analysis can only be created for the currently active exam season"
            )

        if self.exam_date > today:
            raise errors.ScheduledExamNotYetAvailable(
                f"scheduled exam on {self.exam_date} is not yet available"
            )

    def update(
        self,
        *,
        provider: types.ExamProvider,
        curriculum_id: types.CurriculumId,
        exam_season_id: types.ExamSeasonId,
        exam_date: date,
        subjects: tuple[ScheduledExamSubject, ...],
        today: date,
        at: datetime,
    ) -> None:
        self.assert_mutable(today=today)
        self.subjects = self._validate_subjects(self.id, subjects)
        self.provider = provider
        self.curriculum_id = curriculum_id
        self.exam_season_id = exam_season_id
        self.exam_date = exam_date
        self.updated_at = at

    def get_subject(self, subject_id: types.SubjectId) -> ScheduledExamSubject | None:
        for subject in self.subjects:
            if subject.subject_id == subject_id:
                return subject

        return None
