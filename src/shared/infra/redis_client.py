from redis.asyncio import Redis

from src.core.config import ENVS


def _create_redis_client() -> Redis:
    return Redis.from_url(ENVS.REDIS.get_url, decode_responses=False)  # # type: ignore


REDIS_CLIENT = _create_redis_client()
