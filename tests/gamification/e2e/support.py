from dataclasses import dataclass


@dataclass(frozen=True)
class ContainerEndpoints:
    postgres_host: str
    postgres_port: int
    postgres_user: str
    postgres_password: str
    postgres_database: str
    redis_host: str
    redis_port: int

