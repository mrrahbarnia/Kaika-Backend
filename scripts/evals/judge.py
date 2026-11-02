import json
import logging
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field
from pydantic_ai import Agent, ModelSettings
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from src.modules.insight.application import models

from .scenarios import EvalScenario

logger = logging.getLogger(__name__)


class RubricCriterion(BaseModel):
    passed: bool = Field(
        description="Whether the narrative satisfies this pedagogical criterion"
    )
    score: float = Field(
        ge=0.0, le=1.0, description="Confidence/quality score between 0.0 and 1.0"
    )
    reasoning: str = Field(description="Clear explanation of the grade in Persian")


class NarrativeEvaluationScorecard(BaseModel):
    three_step_methodology: RubricCriterion = Field(
        description="Evaluation of 3-step counselor method (Daily habit -> Exam consequence -> Micro-adjustment)"
    )
    growth_mindset_and_empathy: RubricCriterion = Field(
        description="Evaluation of tone: supportive, anti-anxiety, and growth mindset (effort over fixed intelligence)"
    )
    actionability_of_prescription: RubricCriterion = Field(
        description="Evaluation of the 14-day action prescription: realistic, specific, and achievable"
    )
    zero_hallucination_faithfulness: RubricCriterion = Field(
        description="Zero hallucination check: faithful to the provided exam, topic, and telemetry metrics"
    )
    overall_score: float = Field(
        ge=0.0, le=1.0, description="Weighted average overall quality score"
    )
    judge_summary: str = Field(
        description="Executive summary of the evaluation in Persian"
    )


@runtime_checkable
class NarrativeJudge(Protocol):
    async def evaluate(
        self,
        *,
        scenario: EvalScenario,
        payload: models.SynthesizedReportPayload,
    ) -> NarrativeEvaluationScorecard: ...


class MockNarrativeJudge:
    """Zero-cost local heuristic judge for instant dry-runs and automated verification."""

    async def evaluate(
        self,
        *,
        scenario: EvalScenario,
        payload: models.SynthesizedReportPayload,
    ) -> NarrativeEvaluationScorecard:
        all_text = (
            payload.general_narrative
            + " "
            + " ".join(f"{s.narrative} {s.action_text}" for s in payload.sections)
        )

        has_name = scenario.student_name in all_text
        has_sections = len(payload.sections) == len(scenario.sections)
        no_cliches = not any(term in all_text for term in scenario.forbidden_terms)

        three_step_passed = has_sections and len(all_text) > 100
        mindset_passed = has_name and no_cliches
        action_passed = all(bool(s.action_text) for s in payload.sections)
        faithful_passed = all(
            ex in all_text for ex in scenario.expected_curriculum_mentions
        )

        scores = [
            1.0 if three_step_passed else 0.5,
            1.0 if mindset_passed else 0.4,
            1.0 if action_passed else 0.3,
            1.0 if faithful_passed else 0.5,
        ]
        overall = sum(scores) / len(scores)

        return NarrativeEvaluationScorecard(
            three_step_methodology=RubricCriterion(
                passed=three_step_passed,
                score=scores[0],
                reasoning="روش ۳ مرحله‌ای بر اساس طول متن و ساختار بخش‌ها ارزیابی شد.",
            ),
            growth_mindset_and_empathy=RubricCriterion(
                passed=mindset_passed,
                score=scores[1],
                reasoning="رعایت نام دانش‌آموز و عدم استفاده از کلیشه‌های ماشینی بررسی شد.",
            ),
            actionability_of_prescription=RubricCriterion(
                passed=action_passed,
                score=scores[2],
                reasoning="دستورالعمل‌های تجویزی دو هفته آینده ارزیابی شدند.",
            ),
            zero_hallucination_faithfulness=RubricCriterion(
                passed=faithful_passed,
                score=scores[3],
                reasoning="انطباق با سرفصل‌ها و آزمون‌های ذکر شده بررسی شد.",
            ),
            overall_score=round(overall, 2),
            judge_summary="ارزیابی ساختاری و قطعی محلی با موفقیت انجام شد.",
        )


JUDGE_SYSTEM_PROMPT = """
You are a Senior Educational Supervisor and Academic Audit Expert (ارزیاب ارشد مشاوره تحصیلی و روان‌شناسی یادگیری) at Kaika.
Your job is to objectively audit and evaluate an AI-generated student counseling report.

Evaluate the synthesized Persian narrative against 4 strict pedagogical rubrics:
1. Three-Step Methodology (متدولوژی ۳ مرحله‌ای مشاور):
   - Daily Habit (عادت روزانه با استناد به ارقام واقعی لاگ‌ها)
   - Exam Consequence (اتفاق سر جلسه آزمون و دلیل غلط‌ها)
   - Micro-Adjustment (تغییر عادتی کوچک و ملموس برای دو هفته بعد)
2. Growth Mindset & Empathy (لحن همدلانه و ذهنیت رشد):
   - مخاطب قرار دادن صمیمی با نام کوچک («علی جان»)
   - آرامش‌بخش، ضد اضطراب، بدون سرزنش و بدون کلیشه‌های ماشینی («دانش‌آموز عزیز»)
3. Actionability of Prescription (عملیاتی بودن راه‌حل تجویزی):
   - راه‌حل تجویزی باید مشخص، کوتاه‌مدت (۱۴ روزه) و متناسب با درس باشد.
4. Zero Hallucination Faithfulness (صحت و انطباق با واقعیت کارنامه):
   - درس، مبحث، آزمون‌ها و درصدها دقیقاً منطبق بر داده‌های ورودی باشند بدون دستکاری یا توهم.

Output strictly in the NarrativeEvaluationScorecard JSON schema.
"""


class OpenAINarrativeJudge:
    """Live LLM-as-a-Judge utilizing OpenAI's premier model (e.g. GPT-4o) with strict Pydantic rubrics."""

    def __init__(
        self,
        api_key: str,
        model_name: str = "gpt-4o",
    ) -> None:
        self._model = OpenAIChatModel(
            model_name,
            provider=OpenAIProvider(api_key=api_key),
        )
        self._agent: Agent[None, NarrativeEvaluationScorecard] = Agent(
            output_type=NarrativeEvaluationScorecard,
            system_prompt=JUDGE_SYSTEM_PROMPT.strip(),
            model_settings=ModelSettings(temperature=0.2),
        )

    async def evaluate(
        self,
        *,
        scenario: EvalScenario,
        payload: models.SynthesizedReportPayload,
    ) -> NarrativeEvaluationScorecard:
        judge_input: dict[str, Any] = {
            "scenario_metadata": {
                "title": scenario.title,
                "student_name": scenario.student_name,
                "has_habit_telemetry": scenario.has_habit_telemetry,
                "exam_titles": list(scenario.exam_titles),
                "expected_curriculum": list(scenario.expected_curriculum_mentions),
            },
            "synthesized_narrative_to_evaluate": {
                "general_narrative": payload.general_narrative,
                "sections": [
                    {
                        "section_id": s.section_id,
                        "narrative": s.narrative,
                        "action_text": s.action_text,
                    }
                    for s in payload.sections
                ],
            },
        }

        user_prompt = json.dumps(judge_input, ensure_ascii=False, indent=2)
        run_result = await self._agent.run(user_prompt, model=self._model)
        return run_result.output
