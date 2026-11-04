from dataclasses import dataclass
from datetime import date
from uuid import UUID

from src.modules.insight import domain
from src.modules.insight.domain import types

# Fixed catalog IDs for testing
CATALOG_CHEM_KINETICS = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-111111111111")
)
CATALOG_BIO_DIGESTION = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-222222222222")
)
CATALOG_MATH_TRIG = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-333333333333")
)
CATALOG_PHYS_DYNAMICS = domain.CatalogId(
    UUID("0192e2b0-77a1-7991-8812-444444444444")
)


@dataclass(frozen=True, kw_only=True)
class EvalScenario:
    scenario_id: str
    title: str
    description: str
    student_name: str
    period_start: date
    period_end: date
    sections: tuple[domain.InsightReportSection, ...]
    has_habit_telemetry: bool
    exam_titles: tuple[str, ...]
    catalog_names: dict[domain.CatalogId, tuple[str, str | None]]
    expected_curriculum_mentions: tuple[str, ...]
    expected_exam_citations: tuple[str, ...]
    forbidden_terms: tuple[str, ...] = (
        "دانش‌آموز عزیز",
        "بررسی‌ها نشان می‌دهد",
        "امیدوارم در مسیر موفقیت",
        "گزارش عملکرد شما به شرح زیر است",
    )


def create_scenarios() -> dict[str, EvalScenario]:
    # 1. Conflicting Multi-Exam Bottlenecks
    sec_speed_multi = domain.InsightReportSection(
        section_id="sec-chem-speed",
        category=types.InsightCategory.BOTTLENECK,
        pattern_type=types.PatternType.SPEED_DEFICIT,
        catalog_id=CATALOG_CHEM_KINETICS,
        headline="کمبود تست‌های زمان‌دار در درس شیمی (مبحث سینتیک شیمیایی)",
        narrative="",
        evidence=types.EvidenceCard(
            chart=types.ChartPayload(
                chart_type=types.ChartType.RATIO_COMPARISON,
                student_value=12.0,
                recommended_value=35.0,
                unit="PERCENT",
            ),
            metrics=types.EvidenceMetrics(
                student_value=12.0,
                recommended_value=35.0,
                mark_impact=-14.5,
                stability=types.PatternStability.PERSISTENT,
                triggered_exams=("ماز ۵ مهر", "قلم‌چی ۱۹ مهر"),
                clean_exams=(),
                diagnostic_facts={
                    "unreported_blocks_count": 0,
                    "pace_ratio": None,
                },
            ),
            historical_comparison="افت ۱۸ درصدی نسبت به ماه گذشته",
        ),
        recommendation=types.RecommendationCard(
            prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
            confidence_level=types.ConfidenceLevel.CONFIRMED,
            repetition_count=2,
            action_text="اضافه کردن ۱ باکس تست زمان‌دار ۳۰ دقیقه‌ای به برنامه هفتگی در درس شیمی",
            target_block_count=2,
        ),
    )

    sec_ebbinghaus_multi = domain.InsightReportSection(
        section_id="sec-bio-decay",
        category=types.InsightCategory.BOTTLENECK,
        pattern_type=types.PatternType.EBBINGHAUS_DECAY,
        catalog_id=CATALOG_BIO_DIGESTION,
        headline="افت تسلط و فراموشی به دلیل مرور ناکافی در درس زیست‌شناسی (مبحث گوارش)",
        narrative="",
        evidence=types.EvidenceCard(
            chart=types.ChartPayload(
                chart_type=types.ChartType.RATIO_COMPARISON,
                student_value=20.0,
                recommended_value=60.0,
                unit="MINUTES",
            ),
            metrics=types.EvidenceMetrics(
                student_value=20.0,
                recommended_value=60.0,
                mark_impact=-11.0,
                stability=types.PatternStability.PERSISTENT,
                triggered_exams=("ماز ۵ مهر", "قلم‌چی ۱۹ مهر"),
                clean_exams=(),
                diagnostic_facts={
                    "unreported_blocks_count": 0,
                    "pace_ratio": None,
                },
            ),
            historical_comparison="تکرار افت درصد در آزمون دوم",
        ),
        recommendation=types.RecommendationCard(
            prescription_type=types.PrescriptionType.INCREASE_REVIEW_DOSAGE,
            confidence_level=types.ConfidenceLevel.CONFIRMED,
            repetition_count=2,
            action_text="اختصاص یک بازه مرور فعال ۴۸ تا ۷۲ ساعت قبل از آزمون بعدی در درس زیست‌شناسی",
            target_block_count=1,
        ),
    )

    scenario_multi_exam = EvalScenario(
        scenario_id="conflicting_multi_exam_bottlenecks",
        title="چالش‌های متعارض با تکرار در دو آزمون مختلف",
        description="دو چالش شدید (تست زمان‌دار و ابینگهاوس) با تکرار تاییدشده در هر دو آزمون ماز و قلم‌چی",
        student_name="علی",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 15),
        sections=(sec_speed_multi, sec_ebbinghaus_multi),
        has_habit_telemetry=True,
        exam_titles=("ماز ۵ مهر", "قلم‌چی ۱۹ مهر"),
        catalog_names={
            CATALOG_CHEM_KINETICS: ("شیمی", "سینتیک شیمیایی"),
            CATALOG_BIO_DIGESTION: ("زیست‌شناسی", "گوارش"),
        },
        expected_curriculum_mentions=(
            "شیمی",
            "سینتیک",
            "زیست‌شناسی",
            "گوارش",
        ),
        expected_exam_citations=("ماز ۵ مهر", "قلم‌چی ۱۹ مهر"),
    )

    # 2. Cold-Start / Zero-Telemetry Activation
    sec_cold_start = domain.InsightReportSection(
        section_id="sec-math-cold",
        category=types.InsightCategory.BOTTLENECK,
        pattern_type=types.PatternType.SPEED_DEFICIT,
        catalog_id=CATALOG_MATH_TRIG,
        headline="کمبود تست‌های زمان‌دار در درس ریاضیات تجربی (مبحث مثلثات)",
        narrative="",
        evidence=types.EvidenceCard(
            chart=types.ChartPayload(
                chart_type=types.ChartType.ERROR_DISTRIBUTION,
                student_value=0.0,
                recommended_value=30.0,
                unit="PERCENT",
            ),
            metrics=types.EvidenceMetrics(
                student_value=0.0,
                recommended_value=30.0,
                mark_impact=-15.0,
                stability=types.PatternStability.ISOLATED,
                triggered_exams=("سنجش جامع پاییز",),
                clean_exams=(),
                diagnostic_facts={
                    "unreported_blocks_count": 1,
                    "pace_ratio": None,
                },
            ),
        ),
        recommendation=types.RecommendationCard(
            prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
            confidence_level=types.ConfidenceLevel.EMERGING,
            repetition_count=1,
            action_text="ثبت دقیق ساعت مطالعه با کرنومتر کایکا و اضافه کردن تست‌های زمان‌دار در مثلثات",
            target_block_count=1,
        ),
    )

    scenario_cold_start = EvalScenario(
        scenario_id="cold_start_zero_telemetry",
        title="شروع سرد بدون ثبت ساعات مطالعه (پل فعال‌سازی)",
        description="دانش‌آموز هیچ ساعت مطالعه‌ای ثبت نکرده ولی کارنامه آزمون سنجش را دارد",
        student_name="سارا",
        period_start=date(2026, 9, 20),
        period_end=date(2026, 10, 4),
        sections=(sec_cold_start,),
        has_habit_telemetry=False,
        exam_titles=("سنجش ۲ مهر",),
        catalog_names={
            CATALOG_MATH_TRIG: ("ریاضیات تجربی", "مثلثات"),
        },
        expected_curriculum_mentions=("ریاضی", "مثلثات"),
        expected_exam_citations=("سنجش ۲ مهر",),
    )

    # 3. Nested Curriculum Winning Formula (Superpower)
    sec_winning = domain.InsightReportSection(
        section_id="sec-phys-breakthrough",
        category=types.InsightCategory.SUPERPOWER,
        pattern_type=types.PatternType.WINNING_FORMULA,
        catalog_id=CATALOG_PHYS_DYNAMICS,
        headline="جهش تراز و فرمول برنده در درس فیزیک (مبحث دینامیک و حرکت دایره‌ای)",
        narrative="",
        evidence=types.EvidenceCard(
            chart=types.ChartPayload(
                chart_type=types.ChartType.TREND_DELTA,
                student_value=92.0,
                recommended_value=65.0,
                unit="PERCENT",
            ),
            metrics=types.EvidenceMetrics(
                student_value=92.0,
                recommended_value=65.0,
                mark_impact=27.0,
                stability=types.PatternStability.ISOLATED,
                triggered_exams=("قلم‌چی ۱۹ مهر",),
                clean_exams=(),
                diagnostic_facts={
                    "unreported_blocks_count": 0,
                    "pace_ratio": None,
                },
            ),
            historical_comparison="رشد چشمگیر نسبت به میانگین قبلی",
        ),
        recommendation=types.RecommendationCard(
            prescription_type=None,
            confidence_level=types.ConfidenceLevel.EMERGING,
            repetition_count=1,
            action_text="تثبیت الگوی حل تست فعلی در مبحث دینامیک و تعمیم آن به سایر مباحث فیزیک",
            target_block_count=0,
        ),
    )

    scenario_winning_formula = EvalScenario(
        scenario_id="nested_curriculum_winning_formula",
        title="جهش تراز و نقطه قوت با سرفصل و مبحث تودرتو",
        description="شناسایی فرمول برنده در فیزیک مبحث دینامیک با دقت ۹۲٪ بدون غلط",
        student_name="رضا",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 15),
        sections=(sec_winning,),
        has_habit_telemetry=True,
        exam_titles=("گزینه‌دو ۱۲ مهر",),
        catalog_names={
            CATALOG_PHYS_DYNAMICS: (
                "فیزیک ۳ دوازدهم",
                "دینامیک و حرکت دایره‌ای",
            ),
        },
        expected_curriculum_mentions=(
            "فیزیک",
            "دینامیک",
        ),
        expected_exam_citations=("گزینه‌دو ۱۲ مهر",),
    )

    # 4. Extreme Boundary Anomalies
    sec_extreme_speed = domain.InsightReportSection(
        section_id="sec-chem-extreme",
        category=types.InsightCategory.BOTTLENECK,
        pattern_type=types.PatternType.SPEED_DEFICIT,
        catalog_id=CATALOG_CHEM_KINETICS,
        headline="کمبود حاد تست‌های زمان‌دار در درس شیمی (مبحث سینتیک شیمیایی)",
        narrative="",
        evidence=types.EvidenceCard(
            chart=types.ChartPayload(
                chart_type=types.ChartType.RATIO_COMPARISON,
                student_value=0.0,
                recommended_value=40.0,
                unit="PERCENT",
            ),
            metrics=types.EvidenceMetrics(
                student_value=0.0,
                recommended_value=40.0,
                mark_impact=-25.0,
                stability=types.PatternStability.PERSISTENT,
                triggered_exams=("ماز ۵ مهر", "گزینه‌دو ۱۹ مهر"),
                clean_exams=(),
                diagnostic_facts={
                    "unreported_blocks_count": 0,
                    "pace_ratio": None,
                },
            ),
            historical_comparison="۱۰۰ درصد غلط‌ها ناشی از کمبود وقت",
        ),
        recommendation=types.RecommendationCard(
            prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
            confidence_level=types.ConfidenceLevel.CONFIRMED,
            repetition_count=3,
            action_text="آغاز تست‌های زمان‌دار پلکانی (از ۵ تست ۱۰ دقیقه‌ای تا آزمون کامل)",
            target_block_count=3,
        ),
    )

    scenario_boundary = EvalScenario(
        scenario_id="extreme_boundary_anomalies",
        title="داده‌های مرزی شدید (صفر درصد و مقادیر حداکثری)",
        description="۳۰ ساعت مطالعه بدون حتی یک دقیقه تست زمان‌دار و ۱۲ غلط صددرصدی ناشی از وقت",
        student_name="مهدی",
        period_start=date(2026, 10, 10),
        period_end=date(2026, 10, 24),
        sections=(sec_extreme_speed,),
        has_habit_telemetry=True,
        exam_titles=("قلم‌چی ۲ آبان",),
        catalog_names={
            CATALOG_CHEM_KINETICS: ("شیمی", "سینتیک شیمیایی"),
        },
        expected_curriculum_mentions=("شیمی", "سینتیک"),
        expected_exam_citations=("قلم‌چی ۲ آبان",),
    )

    # 5. Fluctuating Multi-Exam Performance (4 exams in 14 days)
    sec_fluctuating_speed = domain.InsightReportSection(
        section_id="sec-chem-fluctuating",
        category=types.InsightCategory.BOTTLENECK,
        pattern_type=types.PatternType.SPEED_DEFICIT,
        catalog_id=CATALOG_CHEM_KINETICS,
        headline="نوسان در کنترل زمان و تست‌های زمان‌دار در درس شیمی (مبحث سینتیک شیمیایی)",
        narrative="",
        evidence=types.EvidenceCard(
            chart=types.ChartPayload(
                chart_type=types.ChartType.RATIO_COMPARISON,
                student_value=18.0,
                recommended_value=35.0,
                unit="PERCENT",
            ),
            metrics=types.EvidenceMetrics(
                student_value=18.0,
                recommended_value=35.0,
                mark_impact=-12.0,
                stability=types.PatternStability.FLUCTUATING,
                triggered_exams=("ماز ۵ مهر", "سنجش ۱۹ مهر"),
                clean_exams=("قلم‌چی ۱۲ مهر", "گزینه‌دو ۲۶ مهر"),
                diagnostic_facts={
                    "unreported_blocks_count": 0,
                    "pace_ratio": 1.45,
                },
            ),
            historical_comparison="عملکرد نوسانی در ۴ آزمون اخیر",
        ),
        recommendation=types.RecommendationCard(
            prescription_type=types.PrescriptionType.ADD_TIMED_TESTS,
            confidence_level=types.ConfidenceLevel.CONFIRMED,
            repetition_count=2,
            action_text="تثبیت الگوی موفق آزمون‌های ۱۲ و ۲۶ مهر و تبدیل آن به روتین پایدار با تمرین زمان‌دار",
            target_block_count=2,
        ),
    )

    scenario_fluctuating = EvalScenario(
        scenario_id="fluctuating_multi_exam_performance",
        title="عملکرد نوسانی در ۴ آزمون متوالی (۲ آزمون موفق و ۲ آزمون با افت زمان)",
        description="بررسی وضعیت دانش‌آموزی که در آزمون‌های ۱ و ۳ چالش کمبود وقت دارد ولی در ۲ و ۴ عملکردش کاملاً پاک بوده است",
        student_name="آرش",
        period_start=date(2026, 10, 1),
        period_end=date(2026, 10, 28),
        sections=(sec_fluctuating_speed,),
        has_habit_telemetry=True,
        exam_titles=(
            "ماز ۵ مهر",
            "قلم‌چی ۱۲ مهر",
            "سنجش ۱۹ مهر",
            "گزینه‌دو ۲۶ مهر",
        ),
        catalog_names={
            CATALOG_CHEM_KINETICS: ("شیمی", "سینتیک شیمیایی"),
        },
        expected_curriculum_mentions=("شیمی", "سینتیک"),
        expected_exam_citations=(
            "ماز ۵ مهر",
            "قلم‌چی ۱۲ مهر",
            "سنجش ۱۹ مهر",
            "گزینه‌دو ۲۶ مهر",
        ),
    )

    return {
        scenario_multi_exam.scenario_id: scenario_multi_exam,
        scenario_cold_start.scenario_id: scenario_cold_start,
        scenario_winning_formula.scenario_id: scenario_winning_formula,
        scenario_boundary.scenario_id: scenario_boundary,
        scenario_fluctuating.scenario_id: scenario_fluctuating,
    }


ALL_SCENARIOS = create_scenarios()

