from datetime import datetime
from enum import StrEnum, auto

from . import errors, types


# TODO - I will change this later
class LessonKey(StrEnum):
    MATHEMATICS = auto()
    PHYSICS = auto()
    CHEMISTRY = auto()
    BIOLOGY = auto()
    LITERATURE = auto()
    HISTORY = auto()
    GEOGRAPHY = auto()
    COMPUTER_SCIENCE = auto()
    LANGUAGE = auto()
    ART = auto()
    OTHER = auto()


class SubjectKey(StrEnum):
    ALGEBRA = auto()
    GEOMETRY = auto()
    TRIGONOMETRY = auto()
    CALCULUS = auto()
    INTEGRAL = auto()
    MECHANICS = auto()
    THERMODYNAMICS = auto()
    ELECTRICITY = auto()
    OPTICS = auto()
    ORGANIC_CHEMISTRY = auto()
    INORGANIC_CHEMISTRY = auto()
    PHYSICAL_CHEMISTRY = auto()
    CELL_BIOLOGY = auto()
    GENETICS = auto()
    ECOLOGY = auto()
    READING = auto()
    GRAMMAR = auto()
    WRITING = auto()
    ANCIENT_HISTORY = auto()
    MODERN_HISTORY = auto()
    WORLD_HISTORY = auto()
    PHYSICAL_GEOGRAPHY = auto()
    HUMAN_GEOGRAPHY = auto()
    CARTOGRAPHY = auto()
    PROGRAMMING = auto()
    ALGORITHMS = auto()
    DATABASES = auto()
    VOCABULARY = auto()
    CONVERSATION = auto()
    DRAWING = auto()
    MUSIC = auto()
    DESIGN = auto()


LESSON_SUBJECTS: dict[LessonKey, frozenset[SubjectKey]] = {
    LessonKey.MATHEMATICS: frozenset(
        {
            SubjectKey.ALGEBRA,
            SubjectKey.GEOMETRY,
            SubjectKey.TRIGONOMETRY,
            SubjectKey.CALCULUS,
            SubjectKey.INTEGRAL,
        }
    ),
    LessonKey.PHYSICS: frozenset(
        {
            SubjectKey.MECHANICS,
            SubjectKey.THERMODYNAMICS,
            SubjectKey.ELECTRICITY,
            SubjectKey.OPTICS,
        }
    ),
    LessonKey.CHEMISTRY: frozenset(
        {
            SubjectKey.ORGANIC_CHEMISTRY,
            SubjectKey.INORGANIC_CHEMISTRY,
            SubjectKey.PHYSICAL_CHEMISTRY,
        }
    ),
    LessonKey.BIOLOGY: frozenset(
        {SubjectKey.CELL_BIOLOGY, SubjectKey.GENETICS, SubjectKey.ECOLOGY}
    ),
    LessonKey.LITERATURE: frozenset(
        {SubjectKey.READING, SubjectKey.GRAMMAR, SubjectKey.WRITING}
    ),
    LessonKey.HISTORY: frozenset(
        {
            SubjectKey.ANCIENT_HISTORY,
            SubjectKey.MODERN_HISTORY,
            SubjectKey.WORLD_HISTORY,
        }
    ),
    LessonKey.GEOGRAPHY: frozenset(
        {
            SubjectKey.PHYSICAL_GEOGRAPHY,
            SubjectKey.HUMAN_GEOGRAPHY,
            SubjectKey.CARTOGRAPHY,
        }
    ),
    LessonKey.COMPUTER_SCIENCE: frozenset(
        {SubjectKey.PROGRAMMING, SubjectKey.ALGORITHMS, SubjectKey.DATABASES}
    ),
    LessonKey.LANGUAGE: frozenset(
        {SubjectKey.VOCABULARY, SubjectKey.GRAMMAR, SubjectKey.CONVERSATION}
    ),
    LessonKey.ART: frozenset({SubjectKey.DRAWING, SubjectKey.MUSIC, SubjectKey.DESIGN}),
    LessonKey.OTHER: frozenset(),
}


class ReflectionQuestionKey(StrEnum):
    MOOD_AFTER_STUDY = auto()
    ENERGY_AFTER_STUDY = auto()


QUESTION_ANSWER_KEYS: dict[ReflectionQuestionKey, frozenset[str]] = {
    ReflectionQuestionKey.MOOD_AFTER_STUDY: frozenset(
        {"very_high", "high", "medium", "low"}
    ),
    ReflectionQuestionKey.ENERGY_AFTER_STUDY: frozenset(
        {"energized", "steady", "tired", "exhausted"}
    ),
}


class SessionReflection:
    def __init__(
        self,
        *,
        reflection_id: types.ReflectionId,
        session_id: types.SessionId,
        user_id: types.UserId,
        lesson_key: LessonKey,
        subject_keys: frozenset[SubjectKey],
        custom_lesson: str | None,
        question_key: ReflectionQuestionKey,
        created_at: datetime,
    ) -> None:
        custom_lesson = self._validate_lesson(
            lesson_key=lesson_key,
            subject_keys=subject_keys,
            custom_lesson=custom_lesson,
        )
        self._validate_timestamp(created_at)

        self.reflection_id = reflection_id
        self.session_id = session_id
        self.user_id = user_id
        self.lesson_key = lesson_key
        self.subject_keys = subject_keys
        self.custom_lesson = custom_lesson
        self.question_key = question_key
        self.answer_key: str | None = None
        self.created_at = created_at
        self.answered_at: datetime | None = None

    @classmethod
    def rehydrate(
        cls,
        *,
        reflection_id: types.ReflectionId,
        session_id: types.SessionId,
        user_id: types.UserId,
        lesson_key: LessonKey,
        subject_keys: frozenset[SubjectKey],
        custom_lesson: str | None,
        question_key: ReflectionQuestionKey,
        answer_key: str | None,
        created_at: datetime,
        answered_at: datetime | None,
    ) -> "SessionReflection":
        instance = cls(
            reflection_id=reflection_id,
            session_id=session_id,
            user_id=user_id,
            lesson_key=lesson_key,
            subject_keys=subject_keys,
            custom_lesson=custom_lesson,
            question_key=question_key,
            created_at=created_at,
        )
        if (answer_key is None) is not (answered_at is None):
            raise ValueError("reflection answer and answer timestamp must coexist")
        if (
            answer_key is not None
            and answer_key not in QUESTION_ANSWER_KEYS[question_key]
        ):
            raise ValueError("stored reflection answer is not valid for its question")
        if answered_at is not None:
            cls._validate_timestamp(answered_at)
            if answered_at < created_at:
                raise ValueError("reflection answer cannot precede reflection creation")
        instance.answer_key = answer_key
        instance.answered_at = answered_at
        return instance

    @property
    def lesson_context(self) -> str:
        if self.lesson_key is LessonKey.OTHER:
            assert self.custom_lesson is not None
            return f"other:{self.custom_lesson.casefold()}"
        return self.lesson_key.value

    @classmethod
    def lesson_context_for(
        cls,
        *,
        lesson_key: LessonKey,
        subject_keys: frozenset[SubjectKey],
        custom_lesson: str | None,
    ) -> str:
        normalized_custom = cls._validate_lesson(
            lesson_key=lesson_key,
            subject_keys=subject_keys,
            custom_lesson=custom_lesson,
        )
        if lesson_key is LessonKey.OTHER:
            assert normalized_custom is not None
            return f"other:{normalized_custom.casefold()}"
        return lesson_key.value

    def matches_lesson_submission(
        self,
        *,
        lesson_key: LessonKey,
        subject_keys: frozenset[SubjectKey],
        custom_lesson: str | None,
    ) -> bool:
        normalized_custom = custom_lesson.strip() if custom_lesson is not None else None
        return (
            self.lesson_key is lesson_key
            and self.subject_keys == subject_keys
            and self.custom_lesson == normalized_custom
        )

    def answer(self, *, answer_key: str, at: datetime) -> None:
        normalized_answer = answer_key.strip()
        self._validate_timestamp(at)
        if not normalized_answer or len(normalized_answer) > 100:
            raise errors.InvalidSessionReflection("invalid reflection answer key")
        if normalized_answer not in QUESTION_ANSWER_KEYS[self.question_key]:
            raise errors.InvalidSessionReflection(
                "answer is not valid for the assigned reflection question"
            )
        if self.answer_key is not None:
            if self.answer_key == normalized_answer:
                return
            raise errors.SessionReflectionAlreadyAnswered()
        if at < self.created_at:
            raise errors.InvalidSessionReflection(
                "reflection answer cannot precede reflection creation"
            )
        self.answer_key = normalized_answer
        self.answered_at = at

    @staticmethod
    def _validate_lesson(
        *,
        lesson_key: LessonKey,
        subject_keys: frozenset[SubjectKey],
        custom_lesson: str | None,
    ) -> str | None:
        normalized_custom = custom_lesson.strip() if custom_lesson is not None else None
        if lesson_key is LessonKey.OTHER:
            if not normalized_custom or len(normalized_custom) > 255:
                raise errors.InvalidSessionReflection(
                    "other lesson requires custom lesson text"
                )
            if subject_keys:
                raise errors.InvalidSessionReflection(
                    "other lesson cannot contain fixed subjects"
                )
            return normalized_custom

        if normalized_custom is not None:
            raise errors.InvalidSessionReflection(
                "fixed lessons cannot contain custom lesson text"
            )
        if not subject_keys:
            raise errors.InvalidSessionReflection(
                "fixed lesson requires at least one subject"
            )
        if not subject_keys <= LESSON_SUBJECTS[lesson_key]:
            raise errors.InvalidSessionReflection(
                "one or more subjects do not belong to the selected lesson"
            )
        return None

    @staticmethod
    def _validate_timestamp(value: datetime) -> None:
        offset = value.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("reflection timestamps must be timezone-aware UTC")
