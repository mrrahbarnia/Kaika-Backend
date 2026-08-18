from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError

_PUT_IF_CURRENT = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    redis.call('SET', KEYS[2], ARGV[2], 'EX', ARGV[3])
    return 1
end
return 0
"""


class RedisCategoryCache:
    _GENERATION_KEY = "taxonomy:categories:generation"
    _PAYLOAD_PREFIX = "taxonomy:categories:v1"

    def __init__(self, *, redis: Redis, ttl_seconds: int) -> None:
        self._redis = redis
        self._ttl_seconds = ttl_seconds

    async def generation(self) -> str | None:
        """
        Generates the current category cache token.
        Seperates valid cache entries from entries created before.
        Cache keys look like this => taxonomy:categories:v1:{generation}:detail:{category_id}
        Whenever a category state changes invalidate() method replace this token.
        """
        try:
            current = await self._redis.get(self._GENERATION_KEY)
            if current is None:
                proposed = str(uuid4())
                created = await self._redis.set(self._GENERATION_KEY, proposed, nx=True)
                if created:
                    return proposed

            return self._text(current)

        except RedisError:
            return None

    async def get(self, generation: str, key: str) -> bytes | None:
        try:
            value = await self._redis.get(self._payload_key(generation, key))

            if isinstance(value, bytes):
                return value

            if isinstance(value, str):
                return value.encode()

            return None

        except RedisError:
            return None

    async def put_if_current(self, generation: str, key: str, payload: bytes) -> None:
        try:
            await self._redis.eval(
                _PUT_IF_CURRENT,
                2,
                self._GENERATION_KEY,
                self._payload_key(generation, key),
                generation,
                payload,
                self._ttl_seconds,
            )
        except RedisError:
            return

    async def discard(self, generation: str, key: str) -> None:
        try:
            await self._redis.delete(self._payload_key(generation, key))

        except RedisError:
            return

    async def invalidate(self) -> bool:
        try:
            await self._redis.set(self._GENERATION_KEY, str(uuid4()))
            return True

        except RedisError:
            return False

    @classmethod
    def _payload_key(cls, generation: str, key: str) -> str:
        return f"{cls._PAYLOAD_PREFIX}:{generation}:{key}"

    @staticmethod
    def _text(value: object) -> str | None:
        if isinstance(value, bytes):
            try:
                return value.decode()
            except UnicodeDecodeError:
                return None

        if isinstance(value, str):
            return value

        return None
