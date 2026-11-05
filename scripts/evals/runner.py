import argparse
import asyncio
import os
import sys
import time

from src.core.config import ENVS
from src.modules.insight.application import models, prompt_builder
from src.modules.insight.infra import (
    MultiKeyCircuitBreaker,
    PydanticAINarrativeSynthesizer,
)

from .assertions import AssertionResult, verify_deterministic_assertions
from .judge import (
    MockNarrativeJudge,
    NarrativeEvaluationScorecard,
    NarrativeJudge,
    OpenAINarrativeJudge,
)
from .scenarios import ALL_SCENARIOS, EvalScenario


def get_mock_payload_for_scenario(
    scenario: EvalScenario,
) -> models.SynthesizedReportPayload:
    """Generates an accurate, realistic Persian payload for dry-runs."""
    sections_out: list[models.SynthesizedSectionNarrative] = []
    for s in scenario.sections:
        cat_info = scenario.catalog_names.get(s.catalog_id)
        sub_name = cat_info[0] if cat_info else "درس"
        top_name = f" و مبحث {cat_info[1]}" if cat_info and cat_info[1] else ""
        if len(scenario.exam_titles) > 1:
            exam_cite = " در آزمون‌های " + " و ".join(
                f"«{e}»" for e in scenario.exam_titles
            )
        elif scenario.exam_titles:
            exam_cite = f" در آزمون «{scenario.exam_titles[0]}»"
        else:
            exam_cite = ""

        mock_narrative = (
            f"{scenario.student_name} جان، در {sub_name}{top_name}{exam_cite} عملکرد شما نشان می‌دهد که "
            f"با توجه به ساعات مطالعه، نیاز به تنظیم الگوی تست‌زنی دارید. این موضوع مستقیماً سر جلسه آزمون خودش را نشان داده است."
        )
        sections_out.append(
            models.SynthesizedSectionNarrative(
                section_id=s.section_id,
                narrative=mock_narrative,
                action_text=s.recommendation.action_text,
            )
        )

    general = (
        f"{scenario.student_name} عزیز و پرتلاش، کارنامه دو هفته اخیر شما با دقت بررسی شد. "
        f"شما تعهد بالایی در پیگیری برنامه‌ریزی دارید و با اعمال چند تغییر کوچک در تست‌های زمان‌دار، "
        f"تسلط و تراز شما ارتقا خواهد یافت."
    )
    if not scenario.has_habit_telemetry:
        general += " با استفاده از کرنومتر کایکا و ثبت دقیق ساعت مطالعه، گزارش‌های بعدی شما ریشه‌یابی دقیق‌تری خواهند داشت."

    return models.SynthesizedReportPayload(
        general_narrative=general,
        sections=sections_out,
    )


def extract_api_key(cli_key: str | None) -> str | None:
    if cli_key and cli_key.strip():
        return cli_key.strip()
    env_key = os.environ.get("OPENAI_API_KEY")
    if env_key and env_key.strip():
        return env_key.strip()
    if ENVS.INSIGHT.LLM_API_KEY and ENVS.INSIGHT.LLM_API_KEY.strip():
        return ENVS.INSIGHT.LLM_API_KEY.strip()
    for k in ENVS.INSIGHT.LLM_API_KEYS:
        if "dummy" in k.lower():
            continue
        if ":" in k:
            return k.split(":", 1)[1].strip()
        return k.strip()
    return None


async def run_scenario(
    scenario: EvalScenario,
    synthesizer: PydanticAINarrativeSynthesizer | None,
    judge: NarrativeJudge | None,
    dry_run: bool = False,
) -> tuple[
    models.SynthesizedReportPayload,
    list[AssertionResult],
    NarrativeEvaluationScorecard | None,
    float,
]:
    start_time = time.monotonic()

    user_prompt = prompt_builder.build_narrative_user_prompt(
        student_name=scenario.student_name,
        period_start=scenario.period_start,
        period_end=scenario.period_end,
        sections=scenario.sections,
        has_habit_telemetry=scenario.has_habit_telemetry,
        exam_titles=scenario.exam_titles,
        catalog_names=scenario.catalog_names,
    )

    if dry_run or synthesizer is None:
        payload = get_mock_payload_for_scenario(scenario)
    else:
        payload = await synthesizer.synthesize(
            system_prompt=prompt_builder.SYSTEM_PROMPT,
            user_prompt=user_prompt,
        )

    elapsed = time.monotonic() - start_time

    # Layer 1: Deterministic Assertions
    assertion_results = verify_deterministic_assertions(scenario, payload)

    # Layer 2: LLM-as-a-Judge (if configured)
    scorecard: NarrativeEvaluationScorecard | None = None
    if judge is not None:
        scorecard = await judge.evaluate(scenario=scenario, payload=payload)

    return payload, assertion_results, scorecard, elapsed


def print_banner(text: str) -> None:
    width = 80
    print("\n" + "=" * width)
    print(f" {text.center(width - 2)} ")
    print("=" * width)


def print_scenario_report(
    scenario: EvalScenario,
    payload: models.SynthesizedReportPayload,
    assertions: list[AssertionResult],
    scorecard: NarrativeEvaluationScorecard | None,
    elapsed: float,
) -> bool:
    print_banner(f"SCENARIO: {scenario.scenario_id}")
    print(f"📌 عنوان سناریو: {scenario.title}")
    print(f"📝 شرح: {scenario.description}")
    print(f"👤 دانش‌آموز: {scenario.student_name} | ⏱️ زمان پاسخ: {elapsed:.2f}s")
    print("-" * 80)

    print("\n💬 [تحلیل کلی مشاور - General Narrative]:")
    print(f"   {payload.general_narrative}\n")

    for i, sec in enumerate(payload.sections, 1):
        print(f"🔍 [بخش {i} - Section: {sec.section_id}]:")
        print(f"   متن تحلیل: {sec.narrative}")
        print(f"   تسک تجویزی: {sec.action_text}\n")

    print("🛡️ [لایه ۱: چک‌لیست اعتبارسنجی قطعی (Deterministic Assertions)]:")
    all_passed = True
    for a in assertions:
        mark = "✅ PASS" if a.passed else "❌ FAIL"
        if not a.passed:
            all_passed = False
        print(f"   {mark} - {a.name}: {a.message}")

    if scorecard is not None:
        print("\n⚖️ [لایه ۲: کارنامه داور زبانی (LLM-as-a-Judge Scorecard)]:")
        print(f"   📊 نمره کل: {scorecard.overall_score * 100:.0f} از ۱۰۰")
        print(f"   📋 خلاصه ارزیاب: {scorecard.judge_summary}")
        rubrics = [
            ("متدولوژی ۳ مرحله‌ای", scorecard.three_step_methodology),
            ("لحن و ذهنیت رشد", scorecard.growth_mindset_and_empathy),
            ("عملیاتی بودن تجویز", scorecard.actionability_of_prescription),
            (
                "عدم توهم و انطباق با کارنامه",
                scorecard.zero_hallucination_faithfulness,
            ),
        ]
        for label, r in rubrics:
            m = "✅" if r.passed else "⚠️"
            print(f"   {m} {label} ({r.score * 100:.0f}%): {r.reasoning}")

    return all_passed


async def main_async() -> int:
    parser = argparse.ArgumentParser(
        description="Kaika Insight LLM Synthesis Evaluation Harness"
    )
    parser.add_argument(
        "--scenario",
        default="all",
        choices=["all", *ALL_SCENARIOS.keys()],
        help="Specific scenario ID to run (default: all)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="OpenAI API key (or set OPENAI_API_KEY environment variable)",
    )
    parser.add_argument(
        "--model",
        default=ENVS.INSIGHT.LLM_MODEL,
        help=f"Synthesis model name (default: {ENVS.INSIGHT.LLM_MODEL})",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Custom OpenAI-compatible base URL (e.g. https://openrouter.ai/api/v1 or https://api.avalai.ir/v1)",
    )
    parser.add_argument(
        "--with-judge",
        action="store_true",
        help="Enable LLM-as-a-Judge evaluation (Layer 2)",
    )
    parser.add_argument(
        "--judge-model",
        default="gpt-4o",
        help="Judge model name (default: gpt-4o)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Execute deterministic assertions against local mock data (zero API calls)",
    )

    args = parser.parse_args()

    api_key = extract_api_key(args.api_key)
    if not args.dry_run and not api_key:
        print(
            "\n❌ Error: No OpenAI API key found! Please specify --api-key <sk-...> "
            "or set OPENAI_API_KEY env variable (or run with --dry-run for local test)."
        )
        return 1

    synthesizer: PydanticAINarrativeSynthesizer | None = None
    if not args.dry_run and api_key:
        circuit_breaker = MultiKeyCircuitBreaker(
            api_keys=[api_key],
            default_provider="openai",
            default_model=args.model,
        )
        base_url = (
            args.base_url
            or os.environ.get("OPENAI_BASE_URL")
            or ENVS.INSIGHT.LLM_BASE_URL
        )
        synthesizer = PydanticAINarrativeSynthesizer(
            circuit_breaker=circuit_breaker,
            provider_models={"openai": args.model},
            openai_base_url=base_url,
        )

    judge: NarrativeJudge | None = None
    if args.with_judge:
        if args.dry_run or not api_key:
            judge = MockNarrativeJudge()
        else:
            judge = OpenAINarrativeJudge(api_key=api_key, model_name=args.judge_model)

    scenarios_to_run = (
        list(ALL_SCENARIOS.values())
        if args.scenario == "all"
        else [ALL_SCENARIOS[args.scenario]]
    )

    print_banner("KAIKA INSIGHT: LLM SYNTHESIS EVALUATION HARNESS")
    print(f"Target Scenarios: {len(scenarios_to_run)}")
    print(f"Mode: {'DRY RUN (Offline Mocks)' if args.dry_run else 'LIVE LLM API'}")
    if not args.dry_run:
        print(f"Model: {args.model}")
        print(
            f"Judge: {'Enabled (' + args.judge_model + ')' if args.with_judge else 'Disabled'}"
        )

    all_passed = True
    for sc in scenarios_to_run:
        try:
            payload, assertions, scorecard, elapsed = await run_scenario(
                scenario=sc,
                synthesizer=synthesizer,
                judge=judge,
                dry_run=args.dry_run,
            )
            scenario_passed = print_scenario_report(
                sc, payload, assertions, scorecard, elapsed
            )
            if not scenario_passed:
                all_passed = False
        except Exception as ex:
            print(f"\n❌ Scenario {sc.scenario_id} failed with exception: {ex}")
            all_passed = False

    print("\n" + "=" * 80)
    if all_passed:
        print("🎉 ALL SCENARIO ASSERTIONS PASSED SUCCESSFULLY!")
        return 0
    else:
        print("⚠️ SOME ASSERTIONS FAILED. REVIEW THE LOGS ABOVE.")
        return 1


def main() -> None:
    exit_code = asyncio.run(main_async())
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
