from collections.abc import Iterator

import pytest
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer
from testcontainers.core.wait_strategies import LogMessageWaitStrategy

from .support import ContainerEndpoints


@pytest.fixture(scope="session")
def learning_catalog_containers() -> Iterator[ContainerEndpoints]:
    with (
        PostgresContainer(
            image="postgres:17.4",
            username="learning_catalog",
            password="learning_catalog",
            dbname="learning_catalog",
        ) as postgres,
        DockerContainer("redis:8.8.1-alpine")
        .with_exposed_ports(6379)
        .waiting_for(LogMessageWaitStrategy("Ready to accept connections")) as redis,
    ):
        yield ContainerEndpoints(
            postgres_host=postgres.get_container_host_ip(),
            postgres_port=int(postgres.get_exposed_port(5432)),
            postgres_user="learning_catalog",
            postgres_password="learning_catalog",
            postgres_database="learning_catalog",
            redis_host=redis.get_container_host_ip(),
            redis_port=int(redis.get_exposed_port(6379)),
        )
