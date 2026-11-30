from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True, kw_only=True)
class UpcomingScheduledExamSyllabus:
    scheduled_exam_id: UUID
    provider: str
    curriculum_id: UUID
    exam_season_id: UUID
    exam_date: date
    title: str
    subject_sections: Mapping[UUID, frozenset[UUID]]


class ScheduledExamScheduleLookup(Protocol):
    async def get_recent_scheduled_exam_ids_per_provider(
        self,
        session: AsyncSession,
        *,
        curriculum_id: UUID,
        exam_season_id: UUID,
        up_to_date: date,
        limit_per_provider: int,
    ) -> Mapping[str, frozenset[UUID]]: ...

    async def get_next_scheduled_exams(
        self,
        session: AsyncSession,
        *,
        curriculum_id: UUID,
        exam_season_id: UUID,
        providers: frozenset[str],
        after_date: date,
    ) -> tuple[UpcomingScheduledExamSyllabus, ...]: ...
