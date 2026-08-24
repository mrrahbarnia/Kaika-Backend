# from src.core.config import ENVS
# from src.modules.events import (
#     EventHandlerContext,
#     OutboxWriter,
#     register_event,
#     register_handler,
# )
# from src.modules.events.infrastructure import PostgresEventRepo

# from .. import domain
# from ..infra import PDF_PARSERS, CourseRepository, S3PdfStorage
# from .services import PdfImportService

# for event_class in (
#     domain.CoursePublished,
#     domain.CourseArchived,
#     domain.UserEnrolledInCourse,
#     domain.CourseMissionCompleted,
#     domain.CourseUnitCompleted,
#     domain.CourseCompleted,
#     domain.CoursePdfImportSucceeded,
#     domain.CoursePdfImportFailed,
#     domain.CoursePdfSourceDeleted,
# ):
#     register_event(event_class)


# def _service(context: EventHandlerContext) -> PdfImportService:
#     settings = ENVS.COURSE
#     return PdfImportService(
#         repo=CourseRepository(),
#         storage=S3PdfStorage(
#             endpoint_url=settings.S3_ENDPOINT_URL,
#             region=settings.S3_REGION,
#             bucket=settings.S3_BUCKET,
#             access_key=settings.S3_ACCESS_KEY,
#             secret_key=settings.S3_SECRET_KEY,
#             use_ssl=settings.S3_USE_SSL,
#             force_path_style=settings.S3_FORCE_PATH_STYLE,
#             max_pdf_bytes=settings.MAX_PDF_BYTES,
#         ),
#         parsers=PDF_PARSERS,
#         session_maker=context.session_maker,
#         outbox_writer=OutboxWriter(PostgresEventRepo()),
#     )


# @register_handler(domain.CoursePdfImportRequested)
# async def process_course_pdf_import(
#     event: domain.CoursePdfImportRequested,
#     context: EventHandlerContext,
# ) -> None:
#     await _service(context).process(event)


# @register_handler(domain.QuestionBatchPublished)
# async def delete_published_question_batch_pdf(
#     event: domain.QuestionBatchPublished,
#     context: EventHandlerContext,
# ) -> None:
#     if event.import_id is None:
#         return
#     await _service(context).delete_source(event)
