# from dataclasses import dataclass
# from datetime import datetime
# from enum import StrEnum, auto
# from math import isfinite

# from src.shared.const import AggregateRoot

# from . import errors, events
# from .types import CourseId, MissionId, UnitId, UserId

# type JsonScalar = str | int | float | bool | None
# type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]


# class CourseStatus(StrEnum):
#     DRAFT = auto()
#     PUBLISHED = auto()
#     ARCHIVED = auto()


# @dataclass(frozen=True, kw_only=True)
# class ContentBlock:
#     kind: str
#     data: dict[str, JsonValue]


# @dataclass(frozen=True, kw_only=True)
# class Mission:
#     mission_id: MissionId
#     title: str
#     description: str | None
#     order: int
#     type_key: str
#     early_access: bool
#     configuration_version: int
#     configuration: dict[str, JsonValue]


# @dataclass(frozen=True, kw_only=True)
# class Unit:
#     unit_id: UnitId
#     title: str
#     description: str | None
#     order: int
#     early_access: bool
#     missions: tuple[Mission, ...]


# def normalize_text(value: str, *, field: str, maximum: int = 255) -> str:
#     normalized = value.strip()
#     if not normalized or len(normalized) > maximum:
#         raise errors.InvalidCourse(f"{field} must contain 1 to {maximum} characters")
#     return normalized


# def validate_utc(value: datetime) -> None:
#     offset = value.utcoffset()
#     if offset is None or offset.total_seconds() != 0:
#         raise ValueError("Course timestamps must be timezone-aware UTC")


# def validate_mission_configuration(mission: Mission) -> None:
#     if mission.type_key == "memorization":
#         if mission.configuration_version != 1:
#             raise errors.InvalidMissionConfiguration(
#                 "unsupported memorization configuration version"
#             )
#         blocks = mission.configuration.get("blocks")
#         if set(mission.configuration) != {"blocks"}:
#             raise errors.InvalidMissionConfiguration(
#                 "memorization configuration accepts only blocks"
#             )
#         if not isinstance(blocks, list) or not blocks or len(blocks) > 200:
#             raise errors.InvalidMissionConfiguration(
#                 "memorization requires between 1 and 200 content blocks"
#             )
#         node_count = 0
#         for block in blocks:
#             if not isinstance(block, dict):
#                 raise errors.InvalidMissionConfiguration(
#                     "content block must be an object"
#                 )
#             kind = block.get("kind")
#             data = block.get("data")
#             if not isinstance(kind, str) or not kind.strip() or len(kind) > 64:
#                 raise errors.InvalidMissionConfiguration(
#                     "content block kind is invalid"
#                 )
#             if not isinstance(data, dict):
#                 raise errors.InvalidMissionConfiguration(
#                     "content block data must be an object"
#                 )
#             node_count += _validate_json(data, depth=1)
#         if node_count > 5000:
#             raise errors.InvalidMissionConfiguration(
#                 "memorization configuration is too large"
#             )
#     elif mission.type_key == "test":
#         if mission.configuration_version != 1 or mission.configuration:
#             raise errors.InvalidMissionConfiguration(
#                 "test configuration version must be 1 and configuration must be empty"
#             )
#     else:
#         raise errors.InvalidMissionConfiguration("unsupported mission type")


# def _validate_json(value: JsonValue, *, depth: int) -> int:
#     if depth > 8:
#         raise errors.InvalidMissionConfiguration("content block nesting is too deep")
#     if value is None or isinstance(value, bool | int):
#         return 1
#     if isinstance(value, float):
#         if not isfinite(value):
#             raise errors.InvalidMissionConfiguration("content block number is invalid")
#         return 1
#     if isinstance(value, str):
#         if len(value) > 10_000:
#             raise errors.InvalidMissionConfiguration("content block string is too long")
#         return 1
#     if isinstance(value, list):
#         if len(value) > 500:
#             raise errors.InvalidMissionConfiguration("content block list is too large")
#         return 1 + sum(_validate_json(item, depth=depth + 1) for item in value)
#     if isinstance(value, dict):
#         if len(value) > 500:
#             raise errors.InvalidMissionConfiguration(
#                 "content block object is too large"
#             )
#         if any(not key or len(key) > 128 for key in value):
#             raise errors.InvalidMissionConfiguration("content block key is invalid")
#         return 1 + sum(_validate_json(item, depth=depth + 1) for item in value.values())
#     raise errors.InvalidMissionConfiguration("content block contains an invalid value")


# class Course(AggregateRoot):
#     def __init__(
#         self,
#         *,
#         course_id: CourseId,
#         title: str,
#         description: str | None,
#         created_by: UserId,
#         created_at: datetime,
#     ) -> None:
#         super().__init__()
#         validate_utc(created_at)
#         self.course_id = course_id
#         self.title = normalize_text(title, field="course title")
#         self.description = description.strip() if description else None
#         self.status = CourseStatus.DRAFT
#         self.created_by = created_by
#         self.created_at = created_at
#         self.published_at: datetime | None = None
#         self.archived_at: datetime | None = None
#         self.units: tuple[Unit, ...] = ()

#     @classmethod
#     def rehydrate(
#         cls,
#         *,
#         course_id: CourseId,
#         title: str,
#         description: str | None,
#         status: CourseStatus,
#         created_by: UserId,
#         created_at: datetime,
#         published_at: datetime | None,
#         archived_at: datetime | None,
#         units: tuple[Unit, ...],
#     ) -> "Course":
#         validate_utc(created_at)
#         for timestamp in (published_at, archived_at):
#             if timestamp is not None:
#                 validate_utc(timestamp)
#         valid_lifecycle = (
#             (
#                 status is CourseStatus.DRAFT
#                 and published_at is None
#                 and archived_at is None
#             )
#             or (
#                 status is CourseStatus.PUBLISHED
#                 and published_at is not None
#                 and archived_at is None
#             )
#             or (
#                 status is CourseStatus.ARCHIVED
#                 and published_at is not None
#                 and archived_at is not None
#             )
#         )
#         if not valid_lifecycle:
#             raise errors.InvalidCourse("stored course lifecycle is invalid")
#         instance = cls.__new__(cls)
#         AggregateRoot.__init__(instance)
#         instance.course_id = course_id
#         instance.title = normalize_text(title, field="course title")
#         instance.description = description
#         instance.status = status
#         instance.created_by = created_by
#         instance.created_at = created_at
#         instance.published_at = published_at
#         instance.archived_at = archived_at
#         instance.units = units
#         return instance

#     def replace_draft(
#         self, *, title: str, description: str | None, units: tuple[Unit, ...]
#     ) -> None:
#         self._require_draft()
#         self.title = normalize_text(title, field="course title")
#         self.description = description.strip() if description else None
#         self.units = units

#     def publish(
#         self,
#         *,
#         published_by: UserId,
#         at: datetime,
#         test_question_counts: dict[MissionId, int],
#     ) -> None:
#         self._require_draft()
#         validate_utc(at)
#         self._validate_curriculum(test_question_counts)
#         self.status = CourseStatus.PUBLISHED
#         self.published_at = at
#         self._record(
#             events.CoursePublished(
#                 course_id=self.course_id,
#                 published_by=published_by,
#                 occurred_at=at,
#             )
#         )

#     def archive(self, *, archived_by: UserId, at: datetime) -> None:
#         validate_utc(at)
#         if self.status is not CourseStatus.PUBLISHED:
#             raise errors.CourseNotArchivable()
#         self.status = CourseStatus.ARCHIVED
#         self.archived_at = at
#         self._record(
#             events.CourseArchived(
#                 course_id=self.course_id,
#                 archived_by=archived_by,
#                 occurred_at=at,
#             )
#         )

#     def _require_draft(self) -> None:
#         if self.status is not CourseStatus.DRAFT:
#             raise errors.CourseNotEditable()

#     def _validate_curriculum(self, test_question_counts: dict[MissionId, int]) -> None:
#         if not self.units:
#             raise errors.CourseNotPublishable("course requires at least one unit")
#         if [unit.order for unit in self.units] != list(range(1, len(self.units) + 1)):
#             raise errors.CourseNotPublishable("unit orders must be contiguous")
#         for unit in self.units:
#             normalize_text(unit.title, field="unit title")
#             if not unit.missions:
#                 raise errors.CourseNotPublishable("every unit requires a mission")
#             if [mission.order for mission in unit.missions] != list(
#                 range(1, len(unit.missions) + 1)
#             ):
#                 raise errors.CourseNotPublishable("mission orders must be contiguous")
#             for mission in unit.missions:
#                 normalize_text(mission.title, field="mission title")
#                 validate_mission_configuration(mission)
#                 if (
#                     mission.type_key == "test"
#                     and test_question_counts.get(mission.mission_id, 0) < 1
#                 ):
#                     raise errors.CourseNotPublishable(
#                         "test missions require published questions"
#                     )
