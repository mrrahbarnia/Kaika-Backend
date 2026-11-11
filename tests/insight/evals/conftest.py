import datetime as dt
from pathlib import Path
from typing import Any

import pytest

from src.core.config import ENVS

REPORT_PATH = Path(__file__).parent / "latest_eval_report.md"


class EvalReportRecorder:
    def __init__(self, output_path: Path) -> None:
        self.output_path = output_path
        self.scenarios_recorded: list[str] = []

    def initialize_report(self) -> None:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        now_str = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
        header = [
            "# Kaika Insight: گزارش ارزیابی کیفی تحلیل‌های مشاوره‌ای هوش مصنوعی (Live LLM)",
            "",
            f"- **تاریخ و زمان اجرا**: `{now_str}`",
            f"- **سرویس‌دهنده (Provider)**: `{ENVS.INSIGHT.LLM_PROVIDER}`",
            f"- **مدل هوش مصنوعی (Model)**: `{ENVS.INSIGHT.LLM_MODEL}`",
            f"- **آدرس پایه (Base URL)**: `{ENVS.INSIGHT.LLM_BASE_URL or 'پیش‌فرض'}`",
            "- **روش اجرا**: `Pytest Live Evaluation Suite (tests/insight/evals)`",
            "",
            "> [!IMPORTANT]",
            "> این گزارش حاصل اجرای تست‌های ارزیابی کیفی بر روی خط لوله کامل دامین و سرویس اینسایت (همراه با پایگاه داده واقعی در تست‌کانتینر) و فراخوانی مدل هوش مصنوعی زنده است.",
            "> کلیه داده‌های ارسالی (Request Payload) و داده‌های خام خروجی مدل (Response JSON) بدون Assert خودکار ثبت شده‌اند تا قضاوت کیفی مشارکتی (توسط کاربر و ایجنت) انجام شود.",
            "",
            "---",
            "",
            "## سناریوهای ارزیابی‌شده در این اجرا",
            "",
        ]
        self.output_path.write_text("\n".join(header), encoding="utf-8")

    def record_scenario(
        self,
        *,
        scenario_id: str,
        title: str,
        description: str,
        student_name: str,
        period_start: str,
        period_end: str,
        exam_titles: tuple[str, ...],
        has_habit_telemetry: bool,
        elapsed_seconds: float,
        user_prompt: str,
        raw_response_json: str,
        general_narrative: str,
        section_results: list[dict[str, Any]],
        audit_focus_notes: tuple[str, ...],
    ) -> None:
        self.scenarios_recorded.append(title)
        lines: list[str] = [
            f"<a id='{scenario_id}'></a>",
            f"## {len(self.scenarios_recorded)}. {title}",
            "",
            f"- **شناسه سناریو**: `{scenario_id}`",
            f"- **دانش‌آموز**: `{student_name}`",
            f"- **بازه زمانی**: `{period_start}` تا `{period_end}`",
            f"- **آزمون‌های مرتبط**: {', '.join(f'`{e}`' for e in exam_titles) if exam_titles else 'بدون آزمون'}",
            f"- **وضعیت تله‌متری عادتی**: `{'دارای لاگ روزانه' if has_habit_telemetry else 'شروع سرد (بدون لاگ)'}`",
            f"- **زمان پاسخدهی مدل**: `{elapsed_seconds:.2f}` ثانیه",
            "",
            "### شرح موقعیت و چالش آموزشی",
            f"> {description}",
            "",
            "### 📤 داده‌های ارسالی به مدل هوش مصنوعی (Sent Request JSON Payload)",
            "```json",
            user_prompt,
            "```",
            "",
            "### 📥 داده‌های خام دریافتی از مدل (Received Response JSON Payload)",
            "```json",
            raw_response_json,
            "```",
            "",
            "### متن تحلیل کلی مشاور (General Narrative)",
            f"> {general_narrative}",
            "",
            "### تحلیل‌های تفکیکی بخش‌ها (Section Narratives & Prescriptions)",
            "",
        ]

        for j, sec in enumerate(section_results, 1):
            lines.extend(
                [
                    f"#### بخش {j}: {sec['subject_topic']} — الگوی `{sec['pattern_type']}`",
                    "",
                    f"- **تراز و تأثیر نمره**: `{sec['mark_impact']}%`",
                    f"- **پایداری الگو**: `{sec['stability']}`",
                    f"- **آزمون‌های دارای چالش**: {sec['triggered_exams']}",
                    f"- **آزمون‌های پاک و موفق**: {sec['clean_exams']}",
                    "",
                    "**متن مشاوره تولیدشده:**",
                    f"> {sec['narrative']}",
                    "",
                    "**تسک تجویزی ۱۴ روزه:**",
                    f"> **اقدام پیشنهادی:** {sec['action_text']}",
                    "",
                ]
            )

        lines.extend(
            [
                "### نکات کلیدی برای ارزیابی ما (Audit Checklist & Focus Notes)",
                "",
            ]
        )
        for note in audit_focus_notes:
            lines.append(f"- [ ] **نکته کلیدی**: {note}")

        lines.extend(
            [
                "",
                "| معیار ارزیابی | وضعیت | یادداشت‌های داوری ما |",
                "| :--- | :---: | :--- |",
                "| **۱. متدولوژی ۳ مرحله‌ای** (عادت روزانه -> اتفاق آزمون -> تغییر کوچک) | ⬜ تایید / ⬜ رد | |",
                "| **۲. لحن و ذهنیت رشد** (نام دانش‌آموز، همدلانه، ضد اضطراب، بدون کلیشه) | ⬜ تایید / ⬜ رد | |",
                "| **۳. عملیاتی بودن تجویز** (مشخص، ۱۴ روزه، بدون تحمیل بار اضافی) | ⬜ تایید / ⬜ رد | |",
                "| **۴. عدم توهم و انطباق با کارنامه** (دقت روی اعداد، درس‌ها و آزمون‌ها) | ⬜ تایید / ⬜ رد | |",
                "",
                "---",
                "",
            ]
        )

        with open(self.output_path, "a", encoding="utf-8") as f:
            f.write("\n" + "\n".join(lines))


@pytest.fixture(scope="session")
def eval_report_recorder() -> EvalReportRecorder:
    recorder = EvalReportRecorder(REPORT_PATH)
    recorder.initialize_report()
    return recorder
