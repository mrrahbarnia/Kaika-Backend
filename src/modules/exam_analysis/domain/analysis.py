from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import TypedDict
from uuid import UUID

from uuid6 import uuid7

from src.shared.const import AggregateRoot

from . import errors, events, types
from .report import generate_exam_report_data
from .scheduled_exam import (
    ScheduledExam,
    ScheduledExamSubject,
    format_exam_title,
    tehran_today,
)
from .scoring import NegativeMarkingScoringPolicy


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(kw_only=True)
class QuestionAnalysis:
    id: types.QuestionAnalysisId
    exam_subject_result_id: types.SubjectResultId
    scheduled_exam_subject_section_id: types.ScheduledExamSubjectSectionId
    section_id: types.SectionId
    question_number: int
    response_status: types.ResponseStatus
    reason: types.QuestionReason
    solution_understanding: types.SolutionUnderstanding
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        if self.question_number <= 0:
            raise errors.InvalidQuestionAnalysis(
                "question_number must be greater than zero"
            )


@dataclass(kw_only=True)
class SubjectResult:
    id: types.SubjectResultId
    exam_analysis_id: types.ExamAnalysisId
    scheduled_exam_subject_id: types.ScheduledExamSubjectId
    subject_id: types.SubjectId
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    created_at: datetime = field(default_factory=_now)
    updated_at: datetime = field(default_factory=_now)
    questions: dict[int, QuestionAnalysis] = field(default_factory=lambda: {})  # noqa

    def __post_init__(self) -> None:
        self.validate_counts(
            total_questions=self.total_questions,
            correct=self.correct,
            wrong=self.wrong,
            unanswered=self.unanswered,
            uncertain_correct=self.uncertain_correct,
        )

    @staticmethod
    def validate_counts(
        *,
        total_questions: int,
        correct: int,
        wrong: int,
        unanswered: int,
        uncertain_correct: int,
    ) -> None:
        if total_questions <= 0:
            raise errors.InvalidSubjectResult(
                "total_questions must be greater than zero"
            )
        if correct < 0 or wrong < 0 or unanswered < 0 or uncertain_correct < 0:
            raise errors.InvalidSubjectResult("question counts cannot be negative")
        if correct + wrong + unanswered != total_questions:
            raise errors.InvalidSubjectResult(
                f"correct ({correct}) + wrong ({wrong}) + unanswered ({unanswered}) "
                f"must equal total_questions ({total_questions})"
            )
        if uncertain_correct > correct:
            raise errors.InvalidSubjectResult(
                f"uncertain_correct ({uncertain_correct}) cannot exceed correct ({correct})"
            )

    def count_by_status(self, status: types.ResponseStatus) -> int:
        return sum(1 for q in self.questions.values() if q.response_status is status)

    @property
    def wrong_count(self) -> int:
        return self.count_by_status(types.ResponseStatus.WRONG)

    @property
    def unanswered_count(self) -> int:
        return self.count_by_status(types.ResponseStatus.UNANSWERED)

    @property
    def uncertain_correct_count(self) -> int:
        return self.count_by_status(types.ResponseStatus.CORRECT_UNCERTAIN)

    def check_draft_limits(
        self,
        *,
        proposed_wrong: int | None = None,
        proposed_unanswered: int | None = None,
        proposed_uncertain_correct: int | None = None,
    ) -> None:
        max_wrong = proposed_wrong if proposed_wrong is not None else self.wrong
        max_unanswered = (
            proposed_unanswered if proposed_unanswered is not None else self.unanswered
        )
        max_uncertain = (
            proposed_uncertain_correct
            if proposed_uncertain_correct is not None
            else self.uncertain_correct
        )

        if self.wrong_count > max_wrong:
            raise errors.TooManyQuestionAnalysesForResponseState(
                f"WRONG question analyses ({self.wrong_count}) exceed allowed count ({max_wrong})",
                details={
                    "subject_id": str(self.subject_id),
                    "response_status": types.ResponseStatus.WRONG.value,
                    "max_allowed": max_wrong,
                    "actual": self.wrong_count,
                },
            )
        if self.unanswered_count > max_unanswered:
            raise errors.TooManyQuestionAnalysesForResponseState(
                f"UNANSWERED question analyses ({self.unanswered_count}) exceed allowed count ({max_unanswered})",
                details={
                    "subject_id": str(self.subject_id),
                    "response_status": types.ResponseStatus.UNANSWERED.value,
                    "max_allowed": max_unanswered,
                    "actual": self.unanswered_count,
                },
            )
        if self.uncertain_correct_count > max_uncertain:
            raise errors.TooManyQuestionAnalysesForResponseState(
                f"CORRECT_UNCERTAIN question analyses ({self.uncertain_correct_count}) exceed allowed count ({max_uncertain})",
                details={
                    "subject_id": str(self.subject_id),
                    "response_status": types.ResponseStatus.CORRECT_UNCERTAIN.value,
                    "max_allowed": max_uncertain,
                    "actual": self.uncertain_correct_count,
                },
            )

    def check_completed_equality(self) -> list[types.QuestionCountMismatchDict]:
        missing_details: list[types.QuestionCountMismatchDict] = []

        if self.wrong_count != self.wrong:
            missing_details.append(
                {
                    "subject_id": str(self.subject_id),
                    "response_status": types.ResponseStatus.WRONG.value,
                    "expected": self.wrong,
                    "actual": self.wrong_count,
                    "missing": self.wrong - self.wrong_count,
                }
            )
        if self.unanswered_count != self.unanswered:
            missing_details.append(
                {
                    "subject_id": str(self.subject_id),
                    "response_status": types.ResponseStatus.UNANSWERED.value,
                    "expected": self.unanswered,
                    "actual": self.unanswered_count,
                    "missing": self.unanswered - self.unanswered_count,
                }
            )
        if self.uncertain_correct_count != self.uncertain_correct:
            missing_details.append(
                {
                    "subject_id": str(self.subject_id),
                    "response_status": types.ResponseStatus.CORRECT_UNCERTAIN.value,
                    "expected": self.uncertain_correct,
                    "actual": self.uncertain_correct_count,
                    "missing": self.uncertain_correct - self.uncertain_correct_count,
                }
            )
        return missing_details


class _SectionAggregationDict(TypedDict):
    wrong_count: int
    unanswered_count: int
    uncertain_correct_count: int
    reasons_count: dict[types.QuestionReason, int]
    solution_understanding_counts: dict[types.SolutionUnderstanding, int]


def _build_subject_section_payloads(
    subject: SubjectResult,
) -> tuple[events.ExamSectionReasonsPayload, ...]:
    sections_map: dict[types.SectionId, _SectionAggregationDict] = {}
    for q in subject.questions.values():
        if q.section_id not in sections_map:
            initial_entry: _SectionAggregationDict = {
                "wrong_count": 0,
                "unanswered_count": 0,
                "uncertain_correct_count": 0,
                "reasons_count": {},
                "solution_understanding_counts": {},
            }
            sections_map[q.section_id] = initial_entry

        entry: _SectionAggregationDict = sections_map[q.section_id]
        if q.response_status is types.ResponseStatus.WRONG:
            entry["wrong_count"] += 1
        elif q.response_status is types.ResponseStatus.UNANSWERED:
            entry["unanswered_count"] += 1
        elif q.response_status is types.ResponseStatus.CORRECT_UNCERTAIN:
            entry["uncertain_correct_count"] += 1

        current_reason_count: int = entry["reasons_count"].get(q.reason, 0)
        entry["reasons_count"][q.reason] = current_reason_count + 1

        current_understanding_count: int = entry["solution_understanding_counts"].get(
            q.solution_understanding, 0
        )
        entry["solution_understanding_counts"][q.solution_understanding] = (
            current_understanding_count + 1
        )

    section_payloads: list[events.ExamSectionReasonsPayload] = [
        events.ExamSectionReasonsPayload(
            section_id=s_id,
            wrong_count=agg["wrong_count"],
            unanswered_count=agg["unanswered_count"],
            uncertain_correct_count=agg["uncertain_correct_count"],
            reasons_count=dict(agg["reasons_count"]),
            solution_understanding_counts=dict(agg["solution_understanding_counts"]),
        )
        for s_id, agg in sorted(sections_map.items(), key=lambda item: str(item[0]))
    ]

    return tuple(section_payloads)


@dataclass(frozen=True, kw_only=True)
class IncomingQuestionAnalysis:
    question_number: int
    section_id: types.SectionId
    response_status: types.ResponseStatus
    reason: types.QuestionReason
    solution_understanding: types.SolutionUnderstanding


class ExamAnalysis(AggregateRoot):
    def __init__(
        self,
        *,
        id: types.ExamAnalysisId,
        student_id: types.UserId,
        scheduled_exam_id: types.ScheduledExamId,
        provider: types.ExamProvider,
        exam_date: date,
        status: types.ExamAnalysisStatus = types.ExamAnalysisStatus.DRAFT,
        version: int = 1,
        completed_at: datetime | None = None,
        counselor_read_at: datetime | None = None,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
        subjects: dict[types.SubjectId, SubjectResult] | None = None,
    ) -> None:
        super().__init__()
        self.id = id
        self.student_id = student_id
        self.scheduled_exam_id = scheduled_exam_id
        self.provider = provider
        self.exam_date = exam_date
        self.status = status
        self.version = version
        self.completed_at = completed_at
        self.counselor_read_at = counselor_read_at
        self.created_at = created_at or _now()
        self.updated_at = updated_at or _now()
        self.subjects: dict[types.SubjectId, SubjectResult] = (
            subjects if subjects is not None else {}
        )

    @property
    def title(self) -> str:
        return format_exam_title(self.provider, self.exam_date)

    @classmethod
    def create_draft(
        cls,
        *,
        id: types.ExamAnalysisId,
        student_id: types.UserId,
        scheduled_exam: ScheduledExam,
        season_is_active: bool,
        at: datetime,
    ) -> "ExamAnalysis":
        scheduled_exam.assert_available_for_student(
            season_is_active=season_is_active,
            today=tehran_today(at),
        )
        return cls(
            id=id,
            student_id=student_id,
            scheduled_exam_id=scheduled_exam.id,
            provider=scheduled_exam.provider,
            exam_date=scheduled_exam.exam_date,
            status=types.ExamAnalysisStatus.DRAFT,
            version=1,
            completed_at=None,
            counselor_read_at=None,
            created_at=at,
            updated_at=at,
            subjects={},
        )

    def assert_can_delete(self) -> None:
        if self.status is not types.ExamAnalysisStatus.DRAFT:
            raise errors.ExamAnalysisCannotBeModified(
                "only draft exam analyses can be deleted"
            )

    def assert_can_complete(self) -> None:
        if self.status is types.ExamAnalysisStatus.COMPLETED:
            raise errors.ExamAnalysisAlreadyCompleted(
                "exam analysis is already completed"
            )

        if self.status is not types.ExamAnalysisStatus.DRAFT:
            raise errors.ExamAnalysisCannotBeModified(
                "only draft exam analyses can be completed"
            )

    def mark_read_by_counselor(self, *, at: datetime | None = None) -> bool:
        if self.status is not types.ExamAnalysisStatus.COMPLETED:
            raise errors.ExamAnalysisCannotBeModified(
                "only completed exam analyses can be marked as read"
            )

        if self.counselor_read_at is not None:
            return False

        now = at or _now()
        self.counselor_read_at = now
        # TODO - Later I will implement event recording for this action. For now, it's commented out.
        # self._record(
        #     events.ExamAnalysisReadByCounselor(
        #         exam_analysis_id=self.id,
        #         occurred_at=now,
        #     )
        # )
        return True

    def upsert_subject(
        self,
        *,
        scheduled_subject: ScheduledExamSubject,
        correct: int,
        wrong: int,
        unanswered: int,
        uncertain_correct: int,
        at: datetime,
    ) -> SubjectResult:
        if self.status is not types.ExamAnalysisStatus.DRAFT:
            raise errors.ExamAnalysisCannotBeModified(
                "only draft exam analyses can be updated"
            )
        if scheduled_subject.scheduled_exam_id != self.scheduled_exam_id:
            raise errors.SubjectNotInScheduledExam(
                f"subject {scheduled_subject.subject_id} does not belong to scheduled exam {self.scheduled_exam_id}"
            )

        total_questions = scheduled_subject.total_questions
        SubjectResult.validate_counts(
            total_questions=total_questions,
            correct=correct,
            wrong=wrong,
            unanswered=unanswered,
            uncertain_correct=uncertain_correct,
        )

        existing_subject = self.subjects.get(scheduled_subject.subject_id)
        if existing_subject is not None:
            for q_num in existing_subject.questions:
                if q_num > total_questions:
                    raise errors.InvalidSubjectResult(
                        f"Existing question #{q_num} exceeds total_questions ({total_questions})"
                    )

            existing_subject.check_draft_limits(
                proposed_wrong=wrong,
                proposed_unanswered=unanswered,
                proposed_uncertain_correct=uncertain_correct,
            )

            existing_subject.total_questions = total_questions
            existing_subject.correct = correct
            existing_subject.wrong = wrong
            existing_subject.unanswered = unanswered
            existing_subject.uncertain_correct = uncertain_correct
            existing_subject.updated_at = at
            subject = existing_subject
        else:
            subject = SubjectResult(
                id=types.SubjectResultId(uuid7()),
                exam_analysis_id=self.id,
                scheduled_exam_subject_id=scheduled_subject.id,
                subject_id=scheduled_subject.subject_id,
                total_questions=total_questions,
                correct=correct,
                wrong=wrong,
                unanswered=unanswered,
                uncertain_correct=uncertain_correct,
                created_at=at,
                updated_at=at,
                questions={},
            )
            self.subjects[scheduled_subject.subject_id] = subject

        self.version += 1
        self.updated_at = at

        return subject

    def remove_subject(
        self,
        *,
        subject_id: types.SubjectId,
        at: datetime,
    ) -> SubjectResult | None:
        if self.status is not types.ExamAnalysisStatus.DRAFT:
            raise errors.ExamAnalysisCannotBeModified(
                "only draft exam analyses can be updated"
            )

        subject = self.subjects.pop(subject_id, None)
        if subject is None:
            return None

        self.version += 1
        self.updated_at = at
        return subject

    def upsert_questions(
        self,
        *,
        subject_id: types.SubjectId,
        incoming_questions: list[IncomingQuestionAnalysis],
        allowed_sections: Mapping[types.SectionId, types.ScheduledExamSubjectSectionId],
        at: datetime,
    ) -> list[QuestionAnalysis]:
        if self.status is not types.ExamAnalysisStatus.DRAFT:
            raise errors.ExamAnalysisCannotBeModified(
                "only draft exam analyses can be updated"
            )
        subject = self.subjects.get(subject_id)
        if subject is None:
            raise errors.InvalidSubjectResult(
                f"Subject {subject_id} does not exist in this exam analysis"
            )

        seen_numbers: set[int] = set()
        resolved_pairs: list[
            tuple[IncomingQuestionAnalysis, types.ScheduledExamSubjectSectionId]
        ] = []
        for q in incoming_questions:
            if q.question_number <= 0:
                raise errors.InvalidQuestionAnalysis(
                    "question_number must be greater than zero"
                )
            if q.question_number in seen_numbers:
                raise errors.InvalidQuestionAnalysis(
                    f"Duplicate question number {q.question_number} in request"
                )
            seen_numbers.add(q.question_number)

            if q.question_number > subject.total_questions:
                raise errors.InvalidQuestionAnalysis(
                    f"Question #{q.question_number} exceeds total_questions ({subject.total_questions})"
                )

            scheduled_section_id = allowed_sections.get(q.section_id)
            if scheduled_section_id is None:
                raise errors.SectionNotInScheduledExam(
                    f"Section {q.section_id} is not configured for subject {subject_id} in this scheduled exam"
                )
            resolved_pairs.append((q, scheduled_section_id))

        simulated_questions: dict[int, QuestionAnalysis] = dict(subject.questions)
        for q, scheduled_section_id in resolved_pairs:
            existing_q = simulated_questions.get(q.question_number)
            if existing_q is not None:
                simulated_questions[q.question_number] = QuestionAnalysis(
                    id=existing_q.id,
                    exam_subject_result_id=subject.id,
                    scheduled_exam_subject_section_id=scheduled_section_id,
                    section_id=q.section_id,
                    question_number=q.question_number,
                    response_status=q.response_status,
                    reason=q.reason,
                    solution_understanding=q.solution_understanding,
                    created_at=existing_q.created_at,
                    updated_at=at,
                )
            else:
                simulated_questions[q.question_number] = QuestionAnalysis(
                    id=types.QuestionAnalysisId(uuid7()),
                    exam_subject_result_id=subject.id,
                    scheduled_exam_subject_section_id=scheduled_section_id,
                    section_id=q.section_id,
                    question_number=q.question_number,
                    response_status=q.response_status,
                    reason=q.reason,
                    solution_understanding=q.solution_understanding,
                    created_at=at,
                    updated_at=at,
                )

        sim_wrong = sum(
            1
            for sq in simulated_questions.values()
            if sq.response_status is types.ResponseStatus.WRONG
        )
        sim_unanswered = sum(
            1
            for sq in simulated_questions.values()
            if sq.response_status is types.ResponseStatus.UNANSWERED
        )
        sim_uncertain = sum(
            1
            for sq in simulated_questions.values()
            if sq.response_status is types.ResponseStatus.CORRECT_UNCERTAIN
        )

        if sim_wrong > subject.wrong:
            raise errors.TooManyQuestionAnalysesForResponseState(
                f"WRONG analyses ({sim_wrong}) exceed subject total ({subject.wrong})",
                details={
                    "subject_id": str(subject_id),
                    "response_status": types.ResponseStatus.WRONG.value,
                    "max_allowed": subject.wrong,
                    "actual": sim_wrong,
                },
            )
        if sim_unanswered > subject.unanswered:
            raise errors.TooManyQuestionAnalysesForResponseState(
                f"UNANSWERED analyses ({sim_unanswered}) exceed subject total ({subject.unanswered})",
                details={
                    "subject_id": str(subject_id),
                    "response_status": types.ResponseStatus.UNANSWERED.value,
                    "max_allowed": subject.unanswered,
                    "actual": sim_unanswered,
                },
            )
        if sim_uncertain > subject.uncertain_correct:
            raise errors.TooManyQuestionAnalysesForResponseState(
                f"CORRECT_UNCERTAIN analyses ({sim_uncertain}) exceed subject total ({subject.uncertain_correct})",
                details={
                    "subject_id": str(subject_id),
                    "response_status": types.ResponseStatus.CORRECT_UNCERTAIN.value,
                    "max_allowed": subject.uncertain_correct,
                    "actual": sim_uncertain,
                },
            )

        subject.questions = simulated_questions
        subject.updated_at = at
        self.version += 1
        self.updated_at = at

        return [subject.questions[q.question_number] for q in incoming_questions]

    def complete(
        self,
        scoring_policy: NegativeMarkingScoringPolicy | None = None,
        *,
        scheduled_exam: ScheduledExam,
        at: datetime | None = None,
    ) -> types.ExamReportDataDict:
        now = at or _now()
        self.assert_can_complete()

        if scheduled_exam.id != self.scheduled_exam_id:
            raise errors.InvalidScheduledExam(
                f"scheduled exam {scheduled_exam.id} does not match exam analysis {self.scheduled_exam_id}"
            )

        if not self.subjects:
            raise errors.ExamAnalysisIncomplete(
                "at least one subject result is required to complete exam analysis"
            )

        all_missing: list[types.QuestionCountMismatchDict] = []
        for subj in self.subjects.values():
            mismatches = subj.check_completed_equality()
            all_missing.extend(mismatches)

        if all_missing:
            raise errors.ExamAnalysisIncomplete(
                "exam analysis is incomplete: subject question analyses counts do not match subject totals",
                details=all_missing,
            )

        report = generate_exam_report_data(self, scoring_policy)
        self.status = types.ExamAnalysisStatus.COMPLETED
        self.completed_at = now
        self.version += 1
        self.updated_at = now

        subj_by_id: dict[str, SubjectResult] = {
            str(subj.subject_id): subj for subj in self.subjects.values()
        }
        tested_sections_by_subject_id: dict[str, tuple[types.SectionId, ...]] = {
            str(scheduled_subj.subject_id): tuple(
                sorted(
                    (sec.section_id for sec in scheduled_subj.sections),
                    key=str,
                )
            )
            for scheduled_subj in scheduled_exam.subjects
        }
        subjects_payload: list[events.ExamSubjectScorePayload] = [
            events.ExamSubjectScorePayload(
                subject_id=types.SubjectId(UUID(s["subject_id"])),
                score_percentage=s["percentage"],
                total_questions=s["total_questions"],
                correct_count=s["correct"],
                wrong_count=s["wrong"],
                unanswered_count=s["unanswered"],
                reasons_count=dict(s["reason_distribution"]),
                tested_section_ids=tested_sections_by_subject_id.get(
                    s["subject_id"], ()
                ),
                sections=(
                    _build_subject_section_payloads(subj_by_id[s["subject_id"]])
                    if s["subject_id"] in subj_by_id
                    else ()
                ),
            )
            for s in report["subjects"]
        ]

        self._record(
            events.ExamAnalysisCompleted(
                exam_analysis_id=self.id,
                student_id=self.student_id,
                scheduled_exam_id=scheduled_exam.id,
                provider=scheduled_exam.provider,
                curriculum_id=scheduled_exam.curriculum_id,
                exam_season_id=scheduled_exam.exam_season_id,
                exam_title=self.title,
                exam_date=self.exam_date,
                subjects=tuple(subjects_payload),
            )
        )
        return report
