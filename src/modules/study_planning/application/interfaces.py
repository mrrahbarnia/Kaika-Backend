from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum, auto
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class LearningIncompleteReason(StrEnum):
    TIME_SHORTAGE = auto()
    TOPIC_DIFFICULTY = auto()
    DISTRACTION = auto()
    FATIGUE = auto()
    INAPPROPRIATE_PLANNING = auto()
    PERSONAL_PROBLEM = auto()
    OTHER = auto()


@dataclass(frozen=True, kw_only=True)
class LearningBlockReportResult:
    note: str | None
    incomplete_reason: LearningIncompleteReason | None
    incomplete_reason_other_note: str | None
    updated_at: datetime


class PlannedStudyBlockLookup(Protocol):
    async def resolve_catalog_id(
        self,
        session: AsyncSession,
        *,
        block_id: UUID,
        student_id: UUID,
        started_at: datetime,
    ) -> UUID | None: ...


class LearningBlockReportWriter(Protocol):
    async def write(
        self,
        session: AsyncSession,
        *,
        student_id: UUID,
        block_id: UUID,
        completed_seconds: int,
        at: datetime,
        note: str | None,
        incomplete_reason: LearningIncompleteReason | None,
        incomplete_reason_other_note: str | None,
    ) -> LearningBlockReportResult: ...
