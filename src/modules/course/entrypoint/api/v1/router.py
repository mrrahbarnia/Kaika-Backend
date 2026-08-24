# from typing import Annotated, NoReturn

# from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status

# from src.modules.identity.application import TokenIdentity
# from src.shared.entrypoint import AppBaseException, HTTPResponse
# from src.shared.entrypoint.dependencies import (
#     get_optional_token_payload,
#     get_token_payload,
# )

# from .... import application, domain
# from ....infra import PDF_PARSERS
# from . import dependencies, dtos

# router = APIRouter(prefix="/v1/course", tags=["course"])


# def _raise_http(error: Exception) -> NoReturn:
#     if isinstance(
#         error,
#         (
#             ValueError,
#             domain.InvalidCourse,
#             domain.InvalidMissionConfiguration,
#             domain.InvalidQuestion,
#             application.InvalidQuestionSelection,
#             application.InvalidTestSubmission,
#             application.PdfUploadError,
#         ),
#     ):
#         code = status.HTTP_400_BAD_REQUEST
#     elif isinstance(
#         error,
#         (application.CourseAccessDenied, application.MissionLocked),
#     ):
#         code = status.HTTP_403_FORBIDDEN
#     elif isinstance(
#         error,
#         (
#             application.CourseNotFound,
#             application.MissionNotFound,
#             application.QuestionSourceNotFound,
#             application.QuestionBatchNotFound,
#             application.TestAttemptNotFound,
#             application.PdfImportNotFound,
#         ),
#     ):
#         code = status.HTTP_404_NOT_FOUND
#     elif isinstance(
#         error,
#         (
#             domain.CourseNotEditable,
#             domain.CourseNotPublishable,
#             domain.CourseNotArchivable,
#             domain.QuestionBatchNotEditable,
#             domain.QuestionBatchNotPublishable,
#             application.TestAttemptConflict,
#             application.PdfImportNotRetryable,
#             application.WrongMissionType,
#         ),
#     ):
#         code = status.HTTP_409_CONFLICT
#     else:
#         raise error
#     raise AppBaseException(
#         message=str(error), success=False, status_code=code
#     ) from error


# def _actor(identity: TokenIdentity) -> application.ActorContext:
#     return application.ActorContext(
#         user_id=domain.UserId(identity.user_id),
#         is_platform_admin=identity.role.value == "admin",
#     )


# def _optional_actor(identity: TokenIdentity | None) -> application.ActorContext | None:
#     return _actor(identity) if identity is not None else None


# @router.get("/courses")
# async def discover_courses(
#     query: Annotated[
#         application.CourseQueryService, Depends(dependencies.get_query_service)
#     ],
#     cursor: str | None = None,
#     limit: Annotated[int, Query(ge=1, le=100)] = 20,
# ) -> HTTPResponse[dtos.CoursePageOut]:
#     try:
#         page = await query.discover(cursor=cursor, limit=limit)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Courses retrieved.",
#         data=dtos.CoursePageOut(
#             items=tuple(
#                 dtos.CourseSummaryOut.model_validate(item, from_attributes=True)
#                 for item in page.items
#             ),
#             next_cursor=page.next_cursor,
#         ),
#     )


# @router.get("/courses/{course_id}")
# async def get_course(
#     course_id: domain.CourseId,
#     identity: Annotated[TokenIdentity | None, Depends(get_optional_token_payload)],
#     query: Annotated[
#         application.CourseQueryService, Depends(dependencies.get_query_service)
#     ],
# ) -> HTTPResponse[dtos.CourseDetailOut]:
#     try:
#         detail = await query.detail(course_id, _optional_actor(identity))
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Course retrieved.",
#         data=dtos.CourseDetailOut.model_validate(detail, from_attributes=True),
#     )


# @router.post("/courses/{course_id}/enroll")
# async def enroll(
#     course_id: domain.CourseId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseLearnerService,
#         Depends(dependencies.get_learner_service),
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.enroll(_actor(identity), course_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="Course enrollment saved.", data=None)


# @router.post("/missions/{mission_id}/acknowledge")
# async def acknowledge_mission(
#     mission_id: domain.MissionId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseLearnerService,
#         Depends(dependencies.get_learner_service),
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.acknowledge_memorization(_actor(identity), mission_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="Mission completed.", data=None)


# @router.post("/missions/{mission_id}/attempts", status_code=status.HTTP_201_CREATED)
# async def start_attempt(
#     mission_id: domain.MissionId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseLearnerService,
#         Depends(dependencies.get_learner_service),
#     ],
# ) -> HTTPResponse[dtos.TestAttemptOut]:
#     try:
#         attempt = await service.start_test(_actor(identity), mission_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Test attempt created.",
#         data=dtos.TestAttemptOut.model_validate(attempt, from_attributes=True),
#     )


# @router.get("/attempts/{attempt_id}")
# async def get_attempt(
#     attempt_id: domain.TestAttemptId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseLearnerService,
#         Depends(dependencies.get_learner_service),
#     ],
# ) -> HTTPResponse[dtos.TestAttemptOut]:
#     try:
#         attempt = await service.get_attempt(_actor(identity), attempt_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Test attempt retrieved.",
#         data=dtos.TestAttemptOut.model_validate(attempt, from_attributes=True),
#     )


# @router.post("/attempts/{attempt_id}/submit")
# async def submit_attempt(
#     attempt_id: domain.TestAttemptId,
#     payload: dtos.SubmitTestIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseLearnerService,
#         Depends(dependencies.get_learner_service),
#     ],
# ) -> HTTPResponse[dtos.TestSubmissionOut]:
#     try:
#         result = await service.submit_test(
#             _actor(identity),
#             attempt_id,
#             {item.question_id: item.option_id for item in payload.answers},
#         )
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Test submitted.",
#         data=dtos.TestSubmissionOut.model_validate(result, from_attributes=True),
#     )


# @router.post("/admin/courses", status_code=status.HTTP_201_CREATED)
# async def create_course(
#     payload: dtos.CreateCourseIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[dtos.CreateCourseOut]:
#     try:
#         course_id = await service.create_course(
#             _actor(identity), title=payload.title, description=payload.description
#         )
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Course draft created.",
#         data=dtos.CreateCourseOut(course_id=course_id),
#     )


# @router.put("/admin/courses/{course_id}/curriculum")
# async def replace_curriculum(
#     course_id: domain.CourseId,
#     payload: dtos.ReplaceCurriculumIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.replace_curriculum(
#             _actor(identity),
#             course_id=course_id,
#             title=payload.title,
#             description=payload.description,
#             units=tuple(dtos.unit_draft(item) for item in payload.units),
#         )
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="Course draft updated.", data=None)


# @router.post("/admin/courses/{course_id}/publish")
# async def publish_course(
#     course_id: domain.CourseId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.publish_course(_actor(identity), course_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="Course published.", data=None)


# @router.post("/admin/courses/{course_id}/archive")
# async def archive_course(
#     course_id: domain.CourseId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.archive_course(_actor(identity), course_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="Course archived.", data=None)


# @router.post("/admin/question-sources", status_code=status.HTTP_201_CREATED)
# async def create_source(
#     payload: dtos.QuestionSourceIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[dtos.QuestionSourceOut]:
#     try:
#         source_id = await service.create_source(
#             _actor(identity), title=payload.title, edition=payload.edition
#         )
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Question source created.",
#         data=dtos.QuestionSourceOut(source_id=source_id),
#     )


# @router.post("/admin/question-batches", status_code=status.HTTP_201_CREATED)
# async def create_batch(
#     payload: dtos.CreateBatchIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[dtos.CreateBatchOut]:
#     try:
#         batch_id = await service.create_batch(_actor(identity), payload.source_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Question batch created.",
#         data=dtos.CreateBatchOut(batch_id=batch_id),
#     )


# @router.get("/admin/question-batches/{batch_id}")
# async def get_batch(
#     batch_id: domain.QuestionBatchId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[dtos.QuestionBatchOut]:
#     try:
#         batch = await service.get_batch(_actor(identity), batch_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="Question batch retrieved.",
#         data=dtos.QuestionBatchOut.model_validate(batch, from_attributes=True),
#     )


# @router.put("/admin/question-batches/{batch_id}/questions")
# async def replace_questions(
#     batch_id: domain.QuestionBatchId,
#     payload: dtos.ReplaceQuestionsIn,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.replace_questions(
#             _actor(identity),
#             batch_id=batch_id,
#             questions=tuple(dtos.question_draft(item) for item in payload.questions),
#         )
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="Questions updated.", data=None)


# @router.post("/admin/question-batches/{batch_id}/publish")
# async def publish_batch(
#     batch_id: domain.QuestionBatchId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.CourseAdminService, Depends(dependencies.get_admin_service)
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.publish_batch(_actor(identity), batch_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="Question batch published.", data=None)


# @router.get("/admin/pdf-parser-versions")
# async def parser_versions(
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
# ) -> HTTPResponse[dtos.ParserVersionsOut]:
#     actor = _actor(identity)
#     if not actor.is_platform_admin:
#         _raise_http(application.CourseAccessDenied("platform administrator required"))
#     return HTTPResponse(
#         success=True,
#         message="PDF parser versions retrieved.",
#         data=dtos.ParserVersionsOut(versions=PDF_PARSERS.supported_versions),
#     )


# @router.post("/admin/pdf-imports", status_code=status.HTTP_202_ACCEPTED)
# async def upload_pdf(
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.PdfImportService, Depends(dependencies.get_import_service)
#     ],
#     source_id: Annotated[domain.QuestionSourceId, Form()],
#     parser_version: Annotated[str, Form(min_length=1, max_length=128)],
#     file: Annotated[UploadFile, File()],
# ) -> HTTPResponse[dtos.PdfImportCreatedOut]:
#     try:
#         import_id = await service.upload(
#             _actor(identity),
#             source_id=source_id,
#             filename=file.filename or "upload.pdf",
#             content_type=file.content_type,
#             parser_version=parser_version,
#             stream=file.file,
#         )
#     except Exception as error:
#         _raise_http(error)
#     finally:
#         await file.close()
#     return HTTPResponse(
#         success=True,
#         message="PDF import queued.",
#         data=dtos.PdfImportCreatedOut(import_id=import_id),
#     )


# @router.get("/admin/pdf-imports/{import_id}")
# async def get_pdf_import(
#     import_id: domain.PdfImportId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.PdfImportService, Depends(dependencies.get_import_service)
#     ],
# ) -> HTTPResponse[dtos.PdfImportOut]:
#     try:
#         item = await service.get(_actor(identity), import_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(
#         success=True,
#         message="PDF import retrieved.",
#         data=dtos.PdfImportOut.model_validate(item, from_attributes=True),
#     )


# @router.post("/admin/pdf-imports/{import_id}/retry")
# async def retry_pdf_import(
#     import_id: domain.PdfImportId,
#     identity: Annotated[TokenIdentity, Depends(get_token_payload)],
#     service: Annotated[
#         application.PdfImportService, Depends(dependencies.get_import_service)
#     ],
# ) -> HTTPResponse[None]:
#     try:
#         await service.retry(_actor(identity), import_id)
#     except Exception as error:
#         _raise_http(error)
#     return HTTPResponse(success=True, message="PDF import requeued.", data=None)
