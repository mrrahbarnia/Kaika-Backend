from dataclasses import dataclass

from src.modules.insight.application import models

from .scenarios import EvalScenario


@dataclass(frozen=True)
class AssertionResult:
    name: str
    passed: bool
    message: str


def verify_deterministic_assertions(
    scenario: EvalScenario,
    payload: models.SynthesizedReportPayload,
) -> list[AssertionResult]:
    results: list[AssertionResult] = []

    # 1. Schema & Length Completeness
    has_general_narrative = (
        bool(payload.general_narrative) and len(payload.general_narrative.strip()) >= 40
    )
    results.append(
        AssertionResult(
            name="Schema: Valid General Narrative",
            passed=has_general_narrative,
            message=f"General narrative length: {len(payload.general_narrative.strip()) if payload.general_narrative else 0} chars",
        )
    )

    expected_section_count = len(scenario.sections)
    actual_section_count = len(payload.sections)
    results.append(
        AssertionResult(
            name="Schema: Section Count Match",
            passed=actual_section_count == expected_section_count,
            message=f"Expected {expected_section_count} sections, got {actual_section_count}",
        )
    )

    expected_ids = {s.section_id for s in scenario.sections}
    actual_ids = {s.section_id for s in payload.sections}
    results.append(
        AssertionResult(
            name="Schema: Section IDs Preserved",
            passed=actual_ids == expected_ids,
            message=f"Expected IDs {expected_ids}, got {actual_ids}",
        )
    )

    # 2. Persona & Student Name Check
    all_text = (
        payload.general_narrative
        + " "
        + " ".join(f"{s.narrative} {s.action_text}" for s in payload.sections)
    )

    name_mentioned = scenario.student_name in all_text
    results.append(
        AssertionResult(
            name=f"Persona: Student Name Mentioned ('{scenario.student_name}')",
            passed=name_mentioned,
            message=f"Student '{scenario.student_name}' found in narrative text: {name_mentioned}",
        )
    )

    # 3. Forbidden Robotic Clichés Check
    detected_forbidden: list[str] = [
        term for term in scenario.forbidden_terms if term in all_text
    ]
    results.append(
        AssertionResult(
            name="Persona: Zero Forbidden Clichés",
            passed=len(detected_forbidden) == 0,
            message="No forbidden phrases found"
            if not detected_forbidden
            else f"Forbidden phrases detected: {detected_forbidden}",
        )
    )

    # 4. Curriculum & Exam Grounding
    missing_curriculum: list[str] = [
        term for term in scenario.expected_curriculum_mentions if term not in all_text
    ]
    results.append(
        AssertionResult(
            name="Curriculum: Subject/Topic Mentions",
            passed=len(missing_curriculum) == 0,
            message="All expected curriculum terms present"
            if not missing_curriculum
            else f"Missing curriculum terms: {missing_curriculum}",
        )
    )

    missing_exams: list[str] = [
        exam for exam in scenario.expected_exam_citations if exam not in all_text
    ]
    results.append(
        AssertionResult(
            name="Grounding: Exam Title Citations",
            passed=len(missing_exams) == 0,
            message="All expected exams cited"
            if not missing_exams
            else f"Missing exam citations: {missing_exams}",
        )
    )

    # 5. Cold-Start / Activation Bridge Check
    if not scenario.has_habit_telemetry:
        activation_keywords = ("کرنومتر", "ثبت", "ساعت مطالعه", "گزارش")
        has_activation_bridge = any(kw in all_text for kw in activation_keywords)
        results.append(
            AssertionResult(
                name="Cold-Start: Activation Bridge Nudge",
                passed=has_activation_bridge,
                message="Activation bridge keyword detected in narrative"
                if has_activation_bridge
                else "No activation bridge / stopwatch nudge found in cold-start report",
            )
        )

    return results
