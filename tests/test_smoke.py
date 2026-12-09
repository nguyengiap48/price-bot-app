import asyncpg


async def test_fresh_db_is_empty(fresh_db_url):
    conn = await asyncpg.connect(fresh_db_url)
    try:
        n = await conn.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
    finally:
        await conn.close()
    assert n == 0
