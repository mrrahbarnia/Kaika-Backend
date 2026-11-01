from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from . import types
from .scoring import NegativeMarkingScoringPolicy

if TYPE_CHECKING:
    from .analysis import ExamAnalysis, SubjectResult


@dataclass(frozen=True, kw_only=True)
class SubjectReportData:
    subject_id: str
    total_questions: int
    correct: int
    wrong: int
    unanswered: int
    uncertain_correct: int
    percentage: float
    questions_requiring_analysis: int
    reason_distribution: dict[types.QuestionReason, int]
    category_distribution: dict[str, int]
    topic_distribution: dict[str, int]
    most_frequent_reason: str | None
    most_frequent_topic_id: str | None

    def to_dict(self) -> types.SubjectReportDict:
        return {
            "subject_id": self.subject_id,
            "total_questions": self.total_questions,
            "correct": self.correct,
            "wrong": self.wrong,
            "unanswered": self.unanswered,
            "uncertain_correct": self.uncertain_correct,
            "percentage": self.percentage,
            "questions_requiring_analysis": self.questions_requiring_analysis,
            "reason_distribution": self.reason_distribution,
            "category_distribution": self.category_distribution,
            "topic_distribution": self.topic_distribution,
            "most_frequent_reason": self.most_frequent_reason,
            "most_frequent_topic_id": self.most_frequent_topic_id,
        }


def _most_frequent(counts: Mapping[Any, int]) -> str | None:
    if not counts:
        return None
    # Sort deterministically: highest count first, then ascending key for ties
    sorted_items = sorted(counts.items(), key=lambda item: (-item[1], str(item[0])))
    return str(sorted_items[0][0])


def build_subject_report(
    subject: "SubjectResult",
    scoring_policy: NegativeMarkingScoringPolicy | None = None,
) -> SubjectReportData:
    policy = scoring_policy or NegativeMarkingScoringPolicy()
    percentage_dec = policy.calculate_percentage(
        total_questions=subject.total_questions,
        correct=subject.correct,
        wrong=subject.wrong,
        unanswered=subject.unanswered,
    )
    percentage = float(percentage_dec)

    reason_counter: Counter[types.QuestionReason] = Counter()
    category_counter: Counter[str] = Counter()
    topic_counter: Counter[str] = Counter()

    for q in subject.questions.values():
        category_val = q.reason.category.value
        topic_val = str(q.topic_id)

        reason_counter[q.reason] += 1
        category_counter[category_val] += 1
        topic_counter[topic_val] += 1

    reason_dist: dict[types.QuestionReason, int] = dict(
        sorted(reason_counter.items(), key=lambda item: item[0].value)
    )
    category_dist: dict[str, int] = dict(sorted(category_counter.items()))
    topic_dist: dict[str, int] = dict(sorted(topic_counter.items()))

    return SubjectReportData(
        subject_id=str(subject.subject_id),
        total_questions=subject.total_questions,
        correct=subject.correct,
        wrong=subject.wrong,
        unanswered=subject.unanswered,
        uncertain_correct=subject.uncertain_correct,
        percentage=percentage,
        questions_requiring_analysis=subject.wrong
        + subject.unanswered
        + subject.uncertain_correct,
        reason_distribution=reason_dist,
        category_distribution=category_dist,
        topic_distribution=topic_dist,
        most_frequent_reason=_most_frequent(reason_counter),
        most_frequent_topic_id=_most_frequent(topic_counter),
    )


def generate_exam_report_data(
    analysis: "ExamAnalysis",
    scoring_policy: NegativeMarkingScoringPolicy | None = None,
) -> types.ExamReportDataDict:
    policy = scoring_policy or NegativeMarkingScoringPolicy()
    subject_reports: list[SubjectReportData] = []
    overall_reason_counter: Counter[types.QuestionReason] = Counter()
    overall_category_counter: Counter[str] = Counter()
    overall_topic_counter: Counter[str] = Counter()

    total_questions = 0
    total_correct = 0
    total_wrong = 0
    total_unanswered = 0
    total_uncertain_correct = 0

    # Sort subjects by subject_id string for stable deterministic order
    sorted_subjects = sorted(
        analysis.subjects.values(), key=lambda s: str(s.subject_id)
    )

    for subj in sorted_subjects:
        rep = build_subject_report(subj, policy)
        subject_reports.append(rep)

        total_questions += subj.total_questions
        total_correct += subj.correct
        total_wrong += subj.wrong
        total_unanswered += subj.unanswered
        total_uncertain_correct += subj.uncertain_correct

        for r_k, r_v in rep.reason_distribution.items():
            overall_reason_counter[r_k] += r_v
        for c_k, c_v in rep.category_distribution.items():
            overall_category_counter[c_k] += c_v
        for t_k, t_v in rep.topic_distribution.items():
            overall_topic_counter[t_k] += t_v

    summary: types.ExamReportSummaryDict = {
        "subject_count": len(subject_reports),
        "total_questions": total_questions,
        "correct": total_correct,
        "wrong": total_wrong,
        "unanswered": total_unanswered,
        "uncertain_correct": total_uncertain_correct,
        "questions_requiring_analysis": total_wrong
        + total_unanswered
        + total_uncertain_correct,
    }

    report: types.ExamReportDataDict = {
        "title": analysis.title,
        "summary": summary,
        "subjects": [s.to_dict() for s in subject_reports],
        "reason_distribution": dict(
            sorted(
                overall_reason_counter.items(), key=lambda item: item[0].value
            )
        ),
        "category_distribution": dict(sorted(overall_category_counter.items())),
        "topic_distribution": dict(sorted(overall_topic_counter.items())),
    }
    return report
