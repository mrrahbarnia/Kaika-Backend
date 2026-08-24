# from enum import StrEnum, auto

# from .course import Course, CourseStatus, Mission, Unit
# from .types import MissionId, UnitId


# class TestAttemptStatus(StrEnum):
#     OPEN = auto()
#     SUBMITTED = auto()


# class PdfImportStatus(StrEnum):
#     REQUESTED = auto()
#     PROCESSING = auto()
#     FAILED = auto()
#     REVIEW = auto()


# class PdfSourceStatus(StrEnum):
#     STORED = auto()
#     DELETION_PENDING = auto()
#     DELETED = auto()


# def can_access_mission(
#     *,
#     course: Course,
#     unit: Unit,
#     mission: Mission,
#     enrolled: bool,
#     completed_unit_ids: frozenset[UnitId],
#     completed_mission_ids: frozenset[MissionId],
# ) -> bool:
#     if course.status is CourseStatus.DRAFT:
#         return False
#     if course.status is CourseStatus.ARCHIVED and not enrolled:
#         return False
#     if mission.early_access:
#         return True
#     unit_gate = unit.early_access or (
#         enrolled
#         and (
#             unit.order == 1
#             or course.units[unit.order - 2].unit_id in completed_unit_ids
#         )
#     )
#     if not unit_gate:
#         return False
#     return (
#         mission.order == 1
#         or unit.missions[mission.order - 2].mission_id in completed_mission_ids
#     )
