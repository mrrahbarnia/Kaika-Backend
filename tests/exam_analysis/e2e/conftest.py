import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from .support import ContainerEndpoints

os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")


@pytest.fixture(scope="session")  # pyright: ignore[reportUnknownMemberType]
def exam_analysis_containers() -> Iterator[ContainerEndpoints]:
    postgres_init = Path(__file__).parents[3] / "postgres" / "init.sql"
    with (
        PostgresContainer(
            image="postgres:17.4",
            username="exam_analysis",
            password="exam_analysis",
            dbname="exam_analysis",
        ).with_volume_mapping(
            str(postgres_init),
            "/docker-entrypoint-initdb.d/init.sql",
            mode="ro",
        ) as postgres,
        DockerContainer("redis:8.8.1-alpine")
        .with_exposed_ports(6379)
        .waiting_for(LogMessageWaitStrategy("Ready to accept connections")) as redis,
    ):
        yield ContainerEndpoints(
            postgres_host=postgres.get_container_host_ip(),
            postgres_port=int(postgres.get_exposed_port(5432)),
            postgres_user="exam_analysis",
            postgres_password="exam_analysis",
            postgres_database="exam_analysis",
            redis_host=redis.get_container_host_ip(),
            redis_port=int(redis.get_exposed_port(6379)),
        )
