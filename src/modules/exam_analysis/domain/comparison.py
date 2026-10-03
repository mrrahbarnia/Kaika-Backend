from dataclasses import dataclass

from . import errors, types


@dataclass(frozen=True, kw_only=True)
class ExamComparisonCandidate:
    exam_analysis_id: types.ExamAnalysisId
    student_id: types.UserId
    status: types.ExamAnalysisStatus
    subject_ids: frozenset[types.SubjectId]


def validate_exam_comparison(
    exams: tuple[ExamComparisonCandidate, ...],
    subject_ids: tuple[types.SubjectId, ...],
) -> None:
    if not 2 <= len(exams) <= 5:
        raise errors.InvalidExamComparison(
            "between two and five exam analyses must be selected"
        )
    if len({exam.exam_analysis_id for exam in exams}) != len(exams):
        raise errors.InvalidExamComparison("exam analysis IDs must be distinct")
    if len(subject_ids) < 2:
        raise errors.InvalidExamComparison("at least two subjects must be selected")
    if len(set(subject_ids)) != len(subject_ids):
        raise errors.InvalidExamComparison("subject IDs must be distinct")
    if len({exam.student_id for exam in exams}) != 1:
        raise errors.InvalidExamComparison(
            "all compared exam analyses must belong to one student"
        )
    if any(
        exam.status is not types.ExamAnalysisStatus.COMPLETED for exam in exams
    ):
        raise errors.ExamComparisonRequiresCompletedAnalyses()

    selected_subject_ids = frozenset(subject_ids)
    if any(
        not selected_subject_ids.issubset(exam.subject_ids) for exam in exams
    ):
        raise errors.InvalidExamComparison(
            "every selected subject must be present in every compared exam analysis"
        )
