from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from .... import application, domain


class GenerateInsightPeriodIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_start_date: Annotated[
        date,
        Field(
            description=(
                "Inclusive start calendar date of the reporting period (Asia/Tehran). "
                "Window must cover at least 3 inclusive days and must not overlap any "
                "existing non-failed generation run."
            )
        ),
    ]
    period_end_date: Annotated[
        date,
        Field(
            description=(
                "Inclusive end calendar date of the reporting period (Asia/Tehran). "
                "Cannot be in the future relative to today in Asia/Tehran."
            )
        ),
    ]


class InsightGenerationRunOut(BaseModel):
    id: UUID
    period_start_date: date
    period_end_date: date
    requested_by_user_id: UUID
    status: domain.GenerationRunStatus
    last_processed_student_id: Annotated[
        UUID | None,
        Field(
            description=(
                "Keyset resume cursor updated atomically per 50-student chunk during execution; "
                "null until the first chunk commits."
            )
        ),
    ]
    reports_created_count: int
    nudges_emitted_count: int
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_view(
        cls, view: application.InsightGenerationRunView
    ) -> "InsightGenerationRunOut":
        return cls(
            id=UUID(str(view.id)),
            period_start_date=view.period_start_date,
            period_end_date=view.period_end_date,
            requested_by_user_id=UUID(str(view.requested_by_user_id)),
            status=view.status,
            last_processed_student_id=(
                UUID(str(view.last_processed_student_id))
                if view.last_processed_student_id is not None
                else None
            ),
            reports_created_count=view.reports_created_count,
            nudges_emitted_count=view.nudges_emitted_count,
            error_message=view.error_message,
            started_at=view.started_at,
            completed_at=view.completed_at,
            created_at=view.created_at,
            updated_at=view.updated_at,
        )
