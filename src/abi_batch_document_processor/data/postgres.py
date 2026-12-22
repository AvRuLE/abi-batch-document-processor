import asyncio

from psycopg import AsyncConnection, Error
from psycopg_pool import AsyncConnectionPool, PoolTimeout


class Postgres:
    def __init__(self, conninfo: str) -> None:
        self.pool = AsyncConnectionPool[AsyncConnection](
            conninfo, min_size=1, max_size=4, open=False, name="postgres"
        )

    async def is_ready(self) -> bool:
        try:
            async with asyncio.timeout(1):
                async with self.pool.connection() as connection:
                    await connection.execute("SELECT 1")
        except (Error, PoolTimeout, TimeoutError):
            return False
        return True
