# from typing import Annotated

# from fastapi import Depends
# from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# from src.core.config import ENVS
# from src.modules.events import OutboxWriter
# from src.modules.events.infrastructure import PostgresEventRepo
# from src.shared.entrypoint.dependencies import get_session_maker

# from ....application import (
#     CourseAdminService,
#     CourseLearnerService,
#     CourseQueryService,
#     PdfImportService,
# )
# from ....infra import PDF_PARSERS, CourseRepository, S3PdfStorage


# def get_course_repo() -> CourseRepository:
#     return CourseRepository()


# def get_s3_storage() -> S3PdfStorage:
#     settings = ENVS.COURSE
#     return S3PdfStorage(
#         endpoint_url=settings.S3_ENDPOINT_URL,
#         region=settings.S3_REGION,
#         bucket=settings.S3_BUCKET,
#         access_key=settings.S3_ACCESS_KEY,
#         secret_key=settings.S3_SECRET_KEY,
#         use_ssl=settings.S3_USE_SSL,
#         force_path_style=settings.S3_FORCE_PATH_STYLE,
#         max_pdf_bytes=settings.MAX_PDF_BYTES,
#     )


# def get_admin_service(
#     repo: Annotated[CourseRepository, Depends(get_course_repo)],
#     session_maker: Annotated[
#         async_sessionmaker[AsyncSession], Depends(get_session_maker)
#     ],
# ) -> CourseAdminService:
#     return CourseAdminService(
#         repo=repo,
#         session_maker=session_maker,
#         outbox_writer=OutboxWriter(PostgresEventRepo()),
#     )


# def get_learner_service(
#     repo: Annotated[CourseRepository, Depends(get_course_repo)],
#     session_maker: Annotated[
#         async_sessionmaker[AsyncSession], Depends(get_session_maker)
#     ],
# ) -> CourseLearnerService:
#     return CourseLearnerService(
#         repo=repo,
#         session_maker=session_maker,
#         outbox_writer=OutboxWriter(PostgresEventRepo()),
#     )


# def get_query_service(
#     repo: Annotated[CourseRepository, Depends(get_course_repo)],
#     session_maker: Annotated[
#         async_sessionmaker[AsyncSession], Depends(get_session_maker)
#     ],
# ) -> CourseQueryService:
#     return CourseQueryService(repo=repo, session_maker=session_maker)


# def get_import_service(
#     repo: Annotated[CourseRepository, Depends(get_course_repo)],
#     storage: Annotated[S3PdfStorage, Depends(get_s3_storage)],
#     session_maker: Annotated[
#         async_sessionmaker[AsyncSession], Depends(get_session_maker)
#     ],
# ) -> PdfImportService:
#     return PdfImportService(
#         repo=repo,
#         storage=storage,
#         parsers=PDF_PARSERS,
#         session_maker=session_maker,
#         outbox_writer=OutboxWriter(PostgresEventRepo()),
#     )
