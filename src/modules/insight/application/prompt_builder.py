"""Builds structured user prompt payload for LLM report narrative synthesis."""

import json
from collections.abc import Mapping
from datetime import date

from .. import domain
from .prompts import EMPTY_REPORT_EXAMPLE, PATTERN_EXAMPLES, SYSTEM_PROMPT

__all__ = [
    "SYSTEM_PROMPT",
]


def build_narrative_user_prompt(
    *,
    student_name: str,
    period_start: date,
    period_end: date,
    sections: tuple[domain.InsightReportSection, ...],
    has_habit_telemetry: bool,
    exam_titles: tuple[str, ...] = (),
    catalog_names: (Mapping[domain.CatalogId, tuple[str, str | None]] | None) = None,
) -> str:
    """Builds structured JSON user prompt payload for LLM narrative synthesis."""
    active_patterns = {s.pattern_type for s in sections}
    targeted_examples: list[dict[str, object]] = []
    for p in active_patterns:
        ex = PATTERN_EXAMPLES.get(p)
        if ex is not None:
            targeted_examples.append(ex)

    if not sections:
        targeted_examples.append(EMPTY_REPORT_EXAMPLE)

    primary_exam = exam_titles[0] if exam_titles else None

    sections_data: list[dict[str, object]] = []
    for s in sections:
        facts: dict[str, object] = {
            "student_value": s.evidence.chart.student_value,
            "recommended_value": s.evidence.chart.recommended_value,
            "unit": s.evidence.chart.unit,
            "mark_impact": s.evidence.metrics.mark_impact,
            "historical_comparison": s.evidence.historical_comparison,
        }
        for k, v in s.evidence.metrics.diagnostic_facts.items():
            facts[k] = v

        is_recurring = (
            s.recommendation.confidence_level is domain.ConfidenceLevel.CONFIRMED
            or s.recommendation.repetition_count > 1
        )
        proven_exams = (
            list(exam_titles) if (is_recurring and len(exam_titles) > 1) else []
        )

        cat_info = catalog_names.get(s.catalog_id) if catalog_names else None
        subject_name = cat_info[0] if cat_info else None
        topic_name = cat_info[1] if cat_info else None

        sec_metrics = s.evidence.metrics
        stability = sec_metrics.stability.value
        triggered_exams: list[str] = (
            list(sec_metrics.triggered_exams)
            if sec_metrics.triggered_exams
            else (
                proven_exams
                if proven_exams
                else ([primary_exam] if primary_exam else [])
            )
        )
        clean_exams: list[str] = list(sec_metrics.clean_exams)

        sec_entry: dict[str, object] = {
            "section_id": s.section_id,
            "category": s.category.value,
            "pattern_type": s.pattern_type.value,
            "subject_name": subject_name,
            "topic_name": topic_name,
            "headline": s.headline,
            "confidence_level": s.recommendation.confidence_level.value,
            "repetition_count": s.recommendation.repetition_count,
            "stability": stability,
            "prescription_type": (
                s.recommendation.prescription_type.value
                if s.recommendation.prescription_type is not None
                else None
            ),
            "triggered_in_exams": triggered_exams,
            "clean_in_exams": clean_exams,
            "behavioral_facts": facts,
            "action_prescription": s.recommendation.action_text,
            "target_minutes": s.recommendation.target_minutes,
        }
        sections_data.append(sec_entry)

    payload_dict: dict[str, object] = {
        "student_name": student_name,
        "period_start": str(period_start),
        "period_end": str(period_end),
        "time_window": "دو هفته اخیر",
        "has_habit_telemetry": has_habit_telemetry,
        "sections": sections_data,
        "targeted_few_shot_examples": targeted_examples,
    }
    if exam_titles:
        payload_dict["all_recent_exams"] = list(exam_titles)

    return json.dumps(payload_dict, ensure_ascii=False, indent=2)
