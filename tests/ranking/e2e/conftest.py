from collections.abc import Iterator
from pathlib import Path

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from .support import ContainerEndpoints


@pytest.fixture(scope="session")  # pyright: ignore[reportUnknownMemberType]
def ranking_containers() -> Iterator[ContainerEndpoints]:
    # Docker errors intentionally propagate: E2E must never substitute mocks.
    postgres_init = Path(__file__).parents[3] / "postgres" / "init.sql"
    with (
        PostgresContainer(
            image="postgres:17.4",
            username="ranking",
            password="ranking",
            dbname="ranking",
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
            postgres_user="ranking",
            postgres_password="ranking",
            postgres_database="ranking",
            redis_host=redis.get_container_host_ip(),
            redis_port=int(redis.get_exposed_port(6379)),
        )
