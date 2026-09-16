from collections.abc import Iterator

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from .support import ContainerEndpoints


@pytest.fixture(scope="session")  # pyright: ignore[reportUnknownMemberType]
def counselor_relations_containers() -> Iterator[ContainerEndpoints]:
    with (
        PostgresContainer(
            image="postgres:17.4",
            username="counselor_relations",
            password="counselor_relations",
            dbname="counselor_relations",
        ) as postgres,
        DockerContainer("redis:8.8.1-alpine")
        .with_exposed_ports(6379)
        .waiting_for(LogMessageWaitStrategy("Ready to accept connections")) as redis,
    ):
        yield ContainerEndpoints(
            postgres_host=postgres.get_container_host_ip(),
            postgres_port=int(postgres.get_exposed_port(5432)),
            postgres_user="counselor_relations",
            postgres_password="counselor_relations",
            postgres_database="counselor_relations",
            redis_host=redis.get_container_host_ip(),
            redis_port=int(redis.get_exposed_port(6379)),
        )
