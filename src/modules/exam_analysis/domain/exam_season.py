from datetime import datetime

from src.shared.const import AggregateRoot

from . import errors, types
from .scheduled_exam import to_persian_digits

MIN_JALALI_YEAR = 1400
MAX_JALALI_YEAR = 1500


def format_exam_season_title(kind: types.ExamSeasonKind, jalali_year: int) -> str:
    """Formats the canonical Persian exam season title (e.g. 'سال تحصیلی ۱۴۰۵-۱۴۰۶' or 'تابستان ۱۴۰۶')."""
    if kind is types.ExamSeasonKind.ACADEMIC_YEAR:
        start_label = to_persian_digits(jalali_year)
        end_label = to_persian_digits(jalali_year + 1)
        return f"سال تحصیلی {start_label}-{end_label}"
    if kind is types.ExamSeasonKind.SUMMER:
        return f"تابستان {to_persian_digits(jalali_year)}"
    raise errors.InvalidExamSeason(f"unsupported exam season kind: {kind}")


class ExamSeason(AggregateRoot):
    def __init__(
        self,
        *,
        id: types.ExamSeasonId,
        kind: types.ExamSeasonKind,
        jalali_year: int,
        is_active: bool,
        created_at: datetime,
        updated_at: datetime,
    ) -> None:
        super().__init__()
        if not MIN_JALALI_YEAR <= jalali_year <= MAX_JALALI_YEAR:
            raise errors.InvalidExamSeason(
                f"jalali_year must be between {MIN_JALALI_YEAR} and {MAX_JALALI_YEAR}"
            )

        self.id = id
        self.kind = kind
        self.jalali_year = jalali_year
        self.is_active = is_active
        self.created_at = created_at
        self.updated_at = updated_at

    @classmethod
    def create(
        cls,
        *,
        id: types.ExamSeasonId,
        kind: types.ExamSeasonKind,
        jalali_year: int,
        is_active: bool,
        at: datetime,
    ) -> "ExamSeason":
        return cls(
            id=id,
            kind=kind,
            jalali_year=jalali_year,
            is_active=is_active,
            created_at=at,
            updated_at=at,
        )

    @property
    def title(self) -> str:
        return format_exam_season_title(self.kind, self.jalali_year)

    def assert_deletable(self) -> None:
        if self.is_active:
            raise errors.ExamSeasonCannotBeDeleted(
                "cannot delete the currently active exam season"
            )
