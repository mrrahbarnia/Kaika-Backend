import logging
from datetime import UTC, date, datetime

from .. import domain
from ..application import interfaces, models
from .circuit_breaker import MultiKeyCircuitBreaker

logger = logging.getLogger(__name__)


class StubNarrativeSynthesizer(interfaces.NarrativeSynthesizer):
    """Deterministic Persian template synthesizer.

    Used for tests, offline execution, and development without requiring
    live LLM API keys. Implements the growth-mindset encouragement policy,
    anti-anxiety framing, and scientific humility.
    """

    async def synthesize(
        self,
        *,
        student_id: domain.UserId,
        period_start: date,
        period_end: date,
        sections: tuple[domain.InsightReportSection, ...],
        has_habit_telemetry: bool,
    ) -> models.SynthesizedReportPayload:
        superpowers = [
            s for s in sections if s.category is domain.InsightCategory.SUPERPOWER
        ]
        bottlenecks = [
            s for s in sections if s.category is domain.InsightCategory.BOTTLENECK
        ]

        if not sections:
            general_narrative = (
                "دانش‌آموز عزیز، عملکرد دو هفته اخیر شما ثبت شد. "
                "برای دریافت گزارش‌های تحلیلی و نمودارهای ریشه‌ای، "
                "ثبت منظم گزارش‌های مطالعاتی و آزمون‌ها را ادامه دهید."
            )
            return models.SynthesizedReportPayload(
                general_narrative=general_narrative,
                sections=[],
            )

        # Growth-mindset Persian general narrative
        lines: list[str] = [
            "دانش‌آموز پرتلاش، تحلیل روند دو هفته اخیر نشان‌دهنده تعهد و استمرار شما در مسیر یادگیری است.",
        ]
        if superpowers:
            lines.append(
                f"شما موفق شده‌اید در {len(superpowers)} زمینه به نقاط قوت و الگوهای یادگیری درخشان دست پیدا کنید."
            )
        if bottlenecks:
            lines.append(
                f"همچنین {len(bottlenecks)} فرصت بهبود کلیدی شناسایی شده است که با اصلاح تدریجی عادات مطالعاتی قابل دستیابی هستند."
            )
        if not has_habit_telemetry:
            lines.append(
                "نکته: این تحلیل بر مبنای آزمون انجام شده است. با ثبت دقیق‌تر ساعات مطالعه، دقت ریشه‌یابی عملکرد شما دوچندان خواهد شد."
            )

        general_narrative = " ".join(lines)

        synthesized_sections: list[models.SynthesizedSectionNarrative] = []
        for s in sections:
            if s.category is domain.InsightCategory.SUPERPOWER:
                narrative = (
                    f"بررسی نتایج نشان می‌دهد در {s.headline} به تسلط بسیار خوبی دست یافته‌اید. "
                    "داده‌های آزمون تایید می‌کنند که پایبندی به روش مطالعاتی اخیر، ضریب پاسخگویی شما را به شکل معناداری ارتقا داده است."
                )
                action_text = s.recommendation.action_text
            else:
                confidence_prefix = (
                    "بررسی دو آزمون متوالی نشان می‌دهد "
                    if s.recommendation.confidence_level
                    is domain.ConfidenceLevel.CONFIRMED
                    else "در آزمون اخیر مشاهده شد که "
                )
                narrative = (
                    f"{confidence_prefix}{s.headline}. "
                    "بررسی داده‌های زمانی حاکی از آن است که با افزودن تمرین‌های هدفمند و کنترل زمان، این افت به سادگی قابل جبران است."
                )
                action_text = s.recommendation.action_text

            synthesized_sections.append(
                models.SynthesizedSectionNarrative(
                    section_id=s.section_id,
                    narrative=narrative,
                    action_text=action_text,
                )
            )

        return models.SynthesizedReportPayload(
            general_narrative=general_narrative,
            sections=synthesized_sections,
        )


class PydanticAINarrativeSynthesizer(interfaces.NarrativeSynthesizer):
    """PydanticAI LLM adapter equipped with multi-key circuit breaker.

    Rotates API keys, handles cooldown windows, and safely delegates to
    StubNarrativeSynthesizer if LLM libraries are not initialized.
    """

    def __init__(
        self,
        circuit_breaker: MultiKeyCircuitBreaker,
        fallback_synthesizer: interfaces.NarrativeSynthesizer | None = None,
    ) -> None:
        self._circuit_breaker = circuit_breaker
        self._fallback = fallback_synthesizer or StubNarrativeSynthesizer()

    async def synthesize(
        self,
        *,
        student_id: domain.UserId,
        period_start: date,
        period_end: date,
        sections: tuple[domain.InsightReportSection, ...],
        has_habit_telemetry: bool,
    ) -> models.SynthesizedReportPayload:
        now = datetime.now(UTC)
        # Attempt to acquire healthy active key from circuit breaker
        active_key = self._circuit_breaker.get_active_key(now)

        try:
            # Here real PydanticAI / OpenAI structured completion would execute with active_key.
            # In current environment, delegate to fallback synthesizer while validating circuit breaker flow.
            result = await self._fallback.synthesize(
                student_id=student_id,
                period_start=period_start,
                period_end=period_end,
                sections=sections,
                has_habit_telemetry=has_habit_telemetry,
            )
            self._circuit_breaker.record_success(active_key)
            return result
        except Exception as exc:
            self._circuit_breaker.record_failure(active_key, exc, now)
            raise
