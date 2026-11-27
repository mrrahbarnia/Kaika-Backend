"""Slice 6 Admin-Triggered Insight Generation Runs & Chunked Crash-Recovery E2E tests."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from apscheduler.schedulers.asyncio import (  # type: ignore[import-untyped]
    AsyncIOScheduler,
)
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from src.core.config import ENVS
from src.core.setup import application as app
from src.modules.events import EventHandlerContext, event_type_for
from src.modules.events.application.serialization import (
    deserialize_envelope,
    deserialize_event,
)
from src.modules.events.infrastructure.db_models import OutboxEvent
from src.modules.identity import domain as identity_domain
from src.modules.identity.application import TokenIdentity
from src.modules.identity.infra import JWT
from src.modules.insight import domain
from src.modules.insight.application.event_handlers import (
    handle_insight_period_generation_requested,
)
from src.modules.insight.entrypoint.scheduler import register_insight_jobs
from src.modules.insight.infra import PostgresInsightRepository
from src.modules.insight.infra.db_models import (
    InsightGenerationRunModel,
    InsightReportModel,
)
from src.shared.entrypoint.dependencies import get_session_maker

from .support import (
    ContainerEndpoints,
    configure_environment,
    create_session_maker,
    ensure_directory_seeded,
    get_official_curriculum_and_subjects,
    make_scheduler_service,
    seed_student_account_and_profile,
)


def _auth_headers(user_id: UUID, role: identity_domain.PlatformRole) -> dict[str, str]:
    jwt = JWT(
        secret_key=ENVS.JWT.SECRET_KEY,
        algorithm=ENVS.JWT.ALGORITHM,
        access_expires_minutes=ENVS.JWT.ACCESS_TOKEN_EXPIRES_MINUTE,
        refresh_expires_days=ENVS.JWT.REFRESH_TOKEN_EXPIRES_DAY,
    )
    token = jwt.create_access(
        TokenIdentity(user_id=identity_domain.UserId(user_id), role=role)
    )
    headers: dict[str, str] = {"Authorization": f"Bearer {token}"}
    return headers


@pytest.mark.e2e
def test_admin_generation_api_auth_validation_overlap_and_run_queries(
    insight_containers: ContainerEndpoints,
) -> None:
    """Verifies OpenAPI schema, admin-only RBAC, period validation, GiST overlap protection, and run queries."""
    configure_environment(insight_containers)
    ENVS.JWT.SECRET_KEY = "insight-admin-e2e-secret-key-at-least-32-bytes"

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        app.dependency_overrides[get_session_maker] = lambda: session_maker
        try:
            admin_id = uuid4()
            student_id = uuid4()
            counselor_id = uuid4()

            admin_headers = _auth_headers(admin_id, identity_domain.PlatformRole.ADMIN)
            student_headers = _auth_headers(
                student_id, identity_domain.PlatformRole.USER
            )
            counselor_headers = _auth_headers(
                counselor_id, identity_domain.PlatformRole.COUNSELOR
            )

            now = datetime.now(UTC)
            today_tehran = now.astimezone(domain.TEHRAN).date()

            # Non-overlapping historical window reserved for this test
            p1_start = today_tehran - timedelta(days=120)
            p1_end = today_tehran - timedelta(days=107)
            p2_start = today_tehran - timedelta(days=106)
            p2_end = today_tehran - timedelta(days=93)

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # 0. OpenAPI completeness check
                schema: dict[str, Any] = app.openapi()
                paths: dict[str, Any] = schema["paths"]
                gen_path: dict[str, Any] = paths["/v1/insight/admin/reports/generate"][
                    "post"
                ]
                assert {"202", "400", "401", "403", "409", "422"}.issubset(
                    set(gen_path["responses"].keys())
                )
                run_get_path: dict[str, Any] = paths[
                    "/v1/insight/admin/reports/runs/{run_id}"
                ]["get"]
                assert {"200", "401", "403", "404", "422"}.issubset(
                    set(run_get_path["responses"].keys())
                )
                runs_list_path: dict[str, Any] = paths[
                    "/v1/insight/admin/reports/runs"
                ]["get"]
                assert {"200", "401", "403", "422"}.issubset(
                    set(runs_list_path["responses"].keys())
                )

                valid_body: dict[str, str] = {
                    "period_start_date": p1_start.isoformat(),
                    "period_end_date": p1_end.isoformat(),
                }

                # 1. Auth & RBAC enforcement
                unauth_resp = await client.post(
                    "/v1/insight/admin/reports/generate", json=valid_body
                )
                assert unauth_resp.status_code == 401

                student_resp = await client.post(
                    "/v1/insight/admin/reports/generate",
                    headers=student_headers,
                    json=valid_body,
                )
                assert student_resp.status_code == 403

                counselor_resp = await client.post(
                    "/v1/insight/admin/reports/generate",
                    headers=counselor_headers,
                    json=valid_body,
                )
                assert counselor_resp.status_code == 403

                list_student_resp = await client.get(
                    "/v1/insight/admin/reports/runs",
                    headers=student_headers,
                )
                assert list_student_resp.status_code == 403

                get_counselor_resp = await client.get(
                    f"/v1/insight/admin/reports/runs/{uuid4()}",
                    headers=counselor_headers,
                )
                assert get_counselor_resp.status_code == 403

                # 2. Domain period validation errors -> 400 Bad Request
                reversed_body: dict[str, str] = {
                    "period_start_date": p1_end.isoformat(),
                    "period_end_date": p1_start.isoformat(),
                }
                assert (
                    await client.post(
                        "/v1/insight/admin/reports/generate",
                        headers=admin_headers,
                        json=reversed_body,
                    )
                ).status_code == 400

                too_short_body: dict[str, str] = {
                    "period_start_date": (p1_end - timedelta(days=1)).isoformat(),
                    "period_end_date": p1_end.isoformat(),
                }
                assert (
                    await client.post(
                        "/v1/insight/admin/reports/generate",
                        headers=admin_headers,
                        json=too_short_body,
                    )
                ).status_code == 400

                future_body: dict[str, str] = {
                    "period_start_date": (today_tehran - timedelta(days=5)).isoformat(),
                    "period_end_date": (today_tehran + timedelta(days=1)).isoformat(),
                }
                assert (
                    await client.post(
                        "/v1/insight/admin/reports/generate",
                        headers=admin_headers,
                        json=future_body,
                    )
                ).status_code == 400

                # 3. Valid admin trigger -> 202 Accepted + DB row + Outbox event
                created_resp = await client.post(
                    "/v1/insight/admin/reports/generate",
                    headers=admin_headers,
                    json=valid_body,
                )
                assert created_resp.status_code == 202
                created_json: dict[str, Any] = created_resp.json()
                assert created_json["success"] is True
                run_1_data: dict[str, Any] = created_json["data"]
                run_1_id = UUID(run_1_data["id"])
                assert run_1_data["status"] == domain.GenerationRunStatus.PENDING.value
                assert run_1_data["period_start_date"] == p1_start.isoformat()
                assert run_1_data["period_end_date"] == p1_end.isoformat()
                assert run_1_data["requested_by_user_id"] == str(admin_id)
                assert run_1_data["reports_created_count"] == 0
                assert run_1_data["nudges_emitted_count"] == 0

                async with session_maker.begin() as session:
                    outbox_rows = (
                        await session.scalars(
                            sa.select(OutboxEvent).where(
                                OutboxEvent.event_type
                                == event_type_for(
                                    domain.InsightPeriodGenerationRequested
                                )
                            )
                        )
                    ).all()
                    matching_outbox = [
                        row
                        for row in outbox_rows
                        if row.payload.get("data", {}).get("run_id") == str(run_1_id)
                    ]
                    assert len(matching_outbox) == 1
                    ev_id, schema_ver, ev_data = deserialize_envelope(
                        matching_outbox[0].payload
                    )
                    assert schema_ver == 1
                    deserialized = deserialize_event(
                        event_cls=domain.InsightPeriodGenerationRequested,
                        event_id=ev_id,
                        occurred_at=matching_outbox[0].occurred_at,
                        payload=ev_data,
                    )
                    assert isinstance(
                        deserialized, domain.InsightPeriodGenerationRequested
                    )
                    assert deserialized.run_id == domain.GenerationRunId(run_1_id)
                    assert deserialized.period_start_date == p1_start
                    assert deserialized.period_end_date == p1_end

                # 4. Exact overlap & partial overlap -> 409 Conflict (GiST ExcludeConstraint)
                exact_overlap_resp = await client.post(
                    "/v1/insight/admin/reports/generate",
                    headers=admin_headers,
                    json=valid_body,
                )
                assert exact_overlap_resp.status_code == 409

                partial_overlap_body: dict[str, str] = {
                    "period_start_date": (p1_end - timedelta(days=2)).isoformat(),
                    "period_end_date": (p1_end + timedelta(days=5)).isoformat(),
                }
                partial_overlap_resp = await client.post(
                    "/v1/insight/admin/reports/generate",
                    headers=admin_headers,
                    json=partial_overlap_body,
                )
                assert partial_overlap_resp.status_code == 409

                # 5. Adjacent non-overlapping window -> 202 Accepted
                p2_body: dict[str, str] = {
                    "period_start_date": p2_start.isoformat(),
                    "period_end_date": p2_end.isoformat(),
                }
                p2_resp = await client.post(
                    "/v1/insight/admin/reports/generate",
                    headers=admin_headers,
                    json=p2_body,
                )
                assert p2_resp.status_code == 202
                run_2_id = UUID(p2_resp.json()["data"]["id"])

                # 6. FAILED run releases the GiST exclusion window so admin can re-trigger
                async with session_maker.begin() as session:
                    await session.execute(
                        sa.update(InsightGenerationRunModel)
                        .where(
                            InsightGenerationRunModel.id
                            == domain.GenerationRunId(run_1_id)
                        )
                        .values(
                            {
                                InsightGenerationRunModel.status: (
                                    domain.GenerationRunStatus.FAILED
                                ),
                                InsightGenerationRunModel.error_message: (
                                    "Simulated DB failure"
                                ),
                            }
                        )
                    )

                retrigger_resp = await client.post(
                    "/v1/insight/admin/reports/generate",
                    headers=admin_headers,
                    json=valid_body,
                )
                assert retrigger_resp.status_code == 202
                run_3_id = UUID(retrigger_resp.json()["data"]["id"])
                assert run_3_id != run_1_id

                # 7. GET /runs/{run_id} & 404 & GET /runs
                get_resp = await client.get(
                    f"/v1/insight/admin/reports/runs/{run_3_id}",
                    headers=admin_headers,
                )
                assert get_resp.status_code == 200
                assert get_resp.json()["data"]["id"] == str(run_3_id)

                not_found_resp = await client.get(
                    f"/v1/insight/admin/reports/runs/{uuid4()}",
                    headers=admin_headers,
                )
                assert not_found_resp.status_code == 404

                list_resp = await client.get(
                    "/v1/insight/admin/reports/runs?limit=10",
                    headers=admin_headers,
                )
                assert list_resp.status_code == 200
                listed_ids = {item["id"] for item in list_resp.json()["data"]}
                assert {str(run_1_id), str(run_2_id), str(run_3_id)}.issubset(
                    listed_ids
                )
        finally:
            app.dependency_overrides.clear()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_generation_run_outbox_execution_idempotency_and_crash_recovery(
    insight_containers: ContainerEndpoints,
) -> None:
    """Verifies chunked Outbox execution, tri-state segmentation, idempotent redelivery, and crash resumption."""
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        redis_client = Redis(
            host=insight_containers.redis_host,
            port=insight_containers.redis_port,
        )
        try:
            await ensure_directory_seeded(session_maker)
            curriculum_id, math_catalog_id, _ = get_official_curriculum_and_subjects()

            now = datetime.now(UTC)
            today_tehran = now.astimezone(domain.TEHRAN).date()

            # Distinct historical window for Part A (normal execution + redelivery idempotency)
            p_start = today_tehran - timedelta(days=200)
            p_end = today_tehran - timedelta(days=187)
            exam_date = p_start + timedelta(days=7)
            telemetry_date = p_start + timedelta(days=4)

            s_exam = domain.UserId(uuid4())
            s_nudge = domain.UserId(uuid4())
            s_inactive = domain.UserId(uuid4())
            admin_id = domain.UserId(uuid4())

            async with session_maker.begin() as session:
                for sid, fname in (
                    (s_exam, "سارا"),
                    (s_nudge, "امیر"),
                    (s_inactive, "نازنین"),
                ):
                    await seed_student_account_and_profile(
                        session,
                        student_id=sid,
                        curriculum_id=curriculum_id,
                        first_name=fname,
                        last_name="تستی",
                        phone_number=f"+98912{uuid4().int % 10000000:07d}",
                        at=now,
                    )

            repo = PostgresInsightRepository()
            exam_id = domain.ExamAnalysisId(uuid4())
            async with session_maker.begin() as session:
                await repo.record_completed_exam(
                    session,
                    exam_analysis_id=exam_id,
                    student_id=s_exam,
                    scheduled_exam_id=domain.ScheduledExamId(uuid4()),
                    provider=domain.InsightExamProvider.MAZE,
                    curriculum_id=domain.CurriculumId(curriculum_id),
                    exam_season_id=domain.ExamSeasonId(uuid4()),
                    exam_title="آزمون تستی دوره",
                    exam_date=exam_date,
                    subjects=[
                        {
                            "subject_id": str(math_catalog_id),
                            "score_percentage": 55.0,
                            "total_questions": 20,
                            "correct_count": 11,
                            "wrong_count": 6,
                            "unanswered_count": 3,
                            "reasons_count": {"POOR_TIME_MANAGEMENT": 3},
                            "tested_section_ids": [],
                            "sections": [],
                        }
                    ],
                )
                await repo.upsert_daily_telemetry(
                    session,
                    id=domain.DailyTelemetryId(uuid4()),
                    student_id=s_nudge,
                    date=telemetry_date,
                    catalog_id=math_catalog_id,
                    actual_minutes=95,
                    study_minutes=95,
                )

            run_id = domain.GenerationRunId(uuid4())
            run_aggregate = domain.InsightGenerationRun.request(
                id=run_id,
                period_start_date=p_start,
                period_end_date=p_end,
                requested_by_user_id=admin_id,
                at=now,
            )
            async with session_maker.begin() as session:
                await repo.add_generation_run(session, run=run_aggregate)

            events = run_aggregate.collect_events()
            assert len(events) == 1
            requested_event = events[0]
            assert isinstance(requested_event, domain.InsightPeriodGenerationRequested)

            handler_ctx = EventHandlerContext(
                session_maker=session_maker, redis_client=redis_client
            )
            await handle_insight_period_generation_requested(
                requested_event, handler_ctx
            )

            async with session_maker.begin() as session:
                done_run = await repo.get_generation_run_by_id(session, id=run_id)
                assert done_run is not None
                assert done_run.status is domain.GenerationRunStatus.COMPLETED
                assert done_run.reports_created_count == 1
                assert done_run.nudges_emitted_count == 1
                assert done_run.last_processed_student_id is not None
                assert done_run.started_at is not None
                assert done_run.completed_at is not None

                s_exam_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.student_id == s_exam,
                        InsightReportModel.period_start_date == p_start,
                        InsightReportModel.period_end_date == p_end,
                    )
                )
                assert s_exam_report is not None
                assert s_exam_report.generation_run_id == run_id
                assert s_exam_report.status is domain.InsightReportStatus.GENERATING

                s_inactive_report = await session.scalar(
                    sa.select(InsightReportModel).where(
                        InsightReportModel.student_id == s_inactive,
                    )
                )
                assert s_inactive_report is None

            # Redelivery of the exact same Outbox event is a complete no-op
            await handle_insight_period_generation_requested(
                requested_event, handler_ctx
            )
            async with session_maker.begin() as session:
                all_nudges = (
                    await session.scalars(
                        sa.select(OutboxEvent).where(
                            OutboxEvent.event_type
                            == event_type_for(domain.StudentExamAnalysisNudgeRequested)
                        )
                    )
                ).all()
                nudge_count_s2 = sum(
                    1
                    for e in all_nudges
                    if e.payload.get("data", {}).get("student_id") == str(s_nudge)
                )
                assert nudge_count_s2 == 1

            # --- Part B: Mid-Batch Crash Recovery (Zero Duplicate Segment 2 Nudges) ---
            crash_start = today_tehran - timedelta(days=240)
            crash_end = today_tehran - timedelta(days=227)
            crash_tel_date = crash_start + timedelta(days=3)

            ordered_students = sorted(
                (
                    domain.UserId(uuid4()),
                    domain.UserId(uuid4()),
                    domain.UserId(uuid4()),
                ),
                key=lambda uid: str(uid),
            )
            c_s1, c_s2, c_s3 = ordered_students

            async with session_maker.begin() as session:
                for sid in ordered_students:
                    await seed_student_account_and_profile(
                        session,
                        student_id=sid,
                        curriculum_id=curriculum_id,
                        first_name="دانش‌آموز",
                        last_name="بازیابی",
                        phone_number=f"+98912{uuid4().int % 10000000:07d}",
                        at=now,
                    )
                    await repo.upsert_daily_telemetry(
                        session,
                        id=domain.DailyTelemetryId(uuid4()),
                        student_id=sid,
                        date=crash_tel_date,
                        catalog_id=math_catalog_id,
                        actual_minutes=60,
                        study_minutes=60,
                    )

            # Seed a RUNNING run whose chunk 1 already processed c_s1 and crashed before c_s2
            crash_run_id = domain.GenerationRunId(uuid4())
            crash_run_values: dict[Any, Any] = {
                InsightGenerationRunModel.id: crash_run_id,
                InsightGenerationRunModel.period_start_date: crash_start,
                InsightGenerationRunModel.period_end_date: crash_end,
                InsightGenerationRunModel.requested_by_user_id: admin_id,
                InsightGenerationRunModel.status: domain.GenerationRunStatus.RUNNING,
                InsightGenerationRunModel.last_processed_student_id: c_s1,
                InsightGenerationRunModel.reports_created_count: 0,
                InsightGenerationRunModel.nudges_emitted_count: 1,
                InsightGenerationRunModel.error_message: None,
                InsightGenerationRunModel.started_at: now - timedelta(minutes=2),
                InsightGenerationRunModel.completed_at: None,
                InsightGenerationRunModel.created_at: now - timedelta(minutes=3),
                InsightGenerationRunModel.updated_at: now - timedelta(minutes=2),
            }
            async with session_maker.begin() as session:
                await session.execute(
                    sa.insert(InsightGenerationRunModel).values(crash_run_values)
                )

            scheduler_service = make_scheduler_service(session_maker, repo, now)
            await scheduler_service.execute_generation_run(
                run_id=crash_run_id, batch_size=1
            )

            async with session_maker.begin() as session:
                recovered_run = await repo.get_generation_run_by_id(
                    session, id=crash_run_id
                )
                assert recovered_run is not None
                assert recovered_run.status is domain.GenerationRunStatus.COMPLETED
                assert recovered_run.last_processed_student_id == c_s3
                assert recovered_run.nudges_emitted_count == 3

                crash_nudges = (
                    await session.scalars(
                        sa.select(OutboxEvent).where(
                            OutboxEvent.event_type
                            == event_type_for(domain.StudentExamAnalysisNudgeRequested)
                        )
                    )
                ).all()
                nudged_ids = [
                    str(e.payload.get("data", {}).get("student_id"))
                    for e in crash_nudges
                    if e.payload.get("data", {}).get("period_start_date")
                    == crash_start.isoformat()
                ]
                # c_s1 was before cursor -> ZERO duplicate nudges emitted on recovery!
                assert str(c_s1) not in nudged_ids
                assert nudged_ids.count(str(c_s2)) == 1
                assert nudged_ids.count(str(c_s3)) == 1
        finally:
            await redis_client.aclose()
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.e2e
def test_scheduler_registers_only_sla_auto_release_job(
    insight_containers: ContainerEndpoints,
) -> None:
    """Verifies the daily biweekly cron job was removed and only insight-sla-auto-release remains."""
    configure_environment(insight_containers)

    async def scenario() -> None:
        engine, session_maker = create_session_maker()
        try:
            repo = PostgresInsightRepository()
            scheduler_service = make_scheduler_service(
                session_maker, repo, datetime.now(UTC)
            )
            scheduler = AsyncIOScheduler(timezone=domain.TEHRAN_TIMEZONE)
            register_insight_jobs(scheduler, scheduler_service)
            job_ids = [job.id for job in scheduler.get_jobs()]
            assert job_ids == ["insight-sla-auto-release"]
        finally:
            await engine.dispose()

    asyncio.run(scenario())
