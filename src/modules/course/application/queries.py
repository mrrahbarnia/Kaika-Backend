# import base64
# import binascii
# from datetime import datetime
# from uuid import UUID

# from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# from .. import domain
# from ..infra import CourseRepository
# from . import errors
# from .models import (
#     ActorContext,
#     CourseDetail,
#     CourseSummary,
#     CursorPage,
#     MissionView,
#     UnitView,
# )


# def _encode_cursor(timestamp: datetime, identifier: UUID) -> str:
#     return base64.urlsafe_b64encode(
#         f"{timestamp.isoformat()}|{identifier}".encode()
#     ).decode()


# def _decode_cursor(value: str | None) -> tuple[datetime, domain.CourseId] | None:
#     if value is None:
#         return None
#     try:
#         raw = base64.urlsafe_b64decode(value.encode()).decode()
#         timestamp_text, identifier_text = raw.split("|", maxsplit=1)
#         timestamp = datetime.fromisoformat(timestamp_text)
#         identifier = domain.CourseId(UUID(identifier_text))
#     except (binascii.Error, UnicodeDecodeError, ValueError) as error:
#         raise ValueError("invalid Course cursor") from error
#     offset = timestamp.utcoffset()
#     if offset is None or offset.total_seconds() != 0:
#         raise ValueError("invalid Course cursor timestamp")
#     return timestamp, identifier


# class CourseQueryService:
#     def __init__(
#         self,
#         *,
#         repo: CourseRepository,
#         session_maker: async_sessionmaker[AsyncSession],
#     ) -> None:
#         self._repo = repo
#         self._session_maker = session_maker

#     async def discover(
#         self, *, cursor: str | None = None, limit: int = 20
#     ) -> CursorPage[CourseSummary]:
#         if not 1 <= limit <= 100:
#             raise ValueError("limit must be between 1 and 100")
#         async with self._session_maker.begin() as session:
#             rows = await self._repo.list_published(
#                 session, cursor=_decode_cursor(cursor), limit=limit
#             )
#         page = rows[:limit]
#         return CursorPage(
#             items=tuple(
#                 CourseSummary(
#                     course_id=domain.CourseId(row.id),
#                     title=row.title,
#                     description=row.description,
#                     published_at=self._published_at(row.published_at),
#                 )
#                 for row in page
#             ),
#             next_cursor=(
#                 _encode_cursor(
#                     self._published_at(page[-1].published_at), UUID(str(page[-1].id))
#                 )
#                 if len(rows) > limit
#                 else None
#             ),
#         )

#     async def detail(
#         self,
#         course_id: domain.CourseId,
#         actor: ActorContext | None,
#     ) -> CourseDetail:
#         async with self._session_maker.begin() as session:
#             course = await self._repo.get_by_id(session, course_id)
#             if course is None:
#                 raise errors.CourseNotFound()
#             progress = (
#                 await self._repo.get_progress(
#                     session, course_id=course_id, user_id=actor.user_id
#                 )
#                 if actor is not None
#                 else None
#             )
#             enrolled = progress is not None and progress.enrolled_at is not None
#             if course.status is domain.CourseStatus.DRAFT and (
#                 actor is None or not actor.is_platform_admin
#             ):
#                 raise errors.CourseNotFound()
#             if course.status is domain.CourseStatus.ARCHIVED and not (
#                 actor is not None and (actor.is_platform_admin or enrolled)
#             ):
#                 raise errors.CourseNotFound()
#             completed_units, completed_missions = (
#                 await self._repo.completed_ids(
#                     session, course=course, user_id=actor.user_id
#                 )
#                 if actor is not None
#                 else (frozenset(), frozenset())
#             )
#             admin = actor is not None and actor.is_platform_admin
#             assignments = (
#                 await self._repo.course_question_assignments(
#                     session,
#                     [
#                         mission.mission_id
#                         for unit in course.units
#                         for mission in unit.missions
#                     ],
#                 )
#                 if admin
#                 else {}
#             )
#             return CourseDetail(
#                 course_id=course.course_id,
#                 title=course.title,
#                 description=course.description,
#                 status=course.status,
#                 enrolled=enrolled,
#                 completed=progress is not None and progress.completed_at is not None,
#                 units=tuple(
#                     UnitView(
#                         unit_id=unit.unit_id,
#                         title=unit.title,
#                         description=unit.description,
#                         order=unit.order,
#                         early_access=unit.early_access,
#                         completed=unit.unit_id in completed_units,
#                         missions=tuple(
#                             self._mission_view(
#                                 course=course,
#                                 unit=unit,
#                                 mission=mission,
#                                 enrolled=enrolled,
#                                 completed_units=completed_units,
#                                 completed_missions=completed_missions,
#                                 admin=admin,
#                                 question_ids=assignments.get(mission.mission_id),
#                             )
#                             for mission in unit.missions
#                         ),
#                     )
#                     for unit in course.units
#                 ),
#             )

#     @staticmethod
#     def _mission_view(
#         *,
#         course: domain.Course,
#         unit: domain.Unit,
#         mission: domain.Mission,
#         enrolled: bool,
#         completed_units: frozenset[domain.UnitId],
#         completed_missions: frozenset[domain.MissionId],
#         admin: bool,
#         question_ids: tuple[domain.QuestionId, ...] | None,
#     ) -> MissionView:
#         accessible = admin or domain.can_access_mission(
#             course=course,
#             unit=unit,
#             mission=mission,
#             enrolled=enrolled,
#             completed_unit_ids=completed_units,
#             completed_mission_ids=completed_missions,
#         )
#         return MissionView(
#             mission_id=mission.mission_id,
#             title=mission.title,
#             description=mission.description,
#             order=mission.order,
#             type_key=mission.type_key,
#             early_access=mission.early_access,
#             configuration_version=mission.configuration_version,
#             configuration=mission.configuration if accessible else None,
#             question_ids=question_ids if admin else None,
#             accessible=accessible,
#             completed=mission.mission_id in completed_missions,
#         )

#     @staticmethod
#     def _published_at(value: datetime | None) -> datetime:
#         if value is None:
#             raise RuntimeError("published course is missing publication time")
#         return value
