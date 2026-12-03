"""GET /report/weekly-scores에 동시 요청을 보내 p50/p95와 부하 중 DB 연결 수를 잰다.

이 경로는 LLM을 호출하지 않는다. 지표 이름은 "weekly-scores p95"다.

    poetry run python scripts/bench.py before

환경변수
    BENCH_TOKEN     합성 사용자의 access token (필수, scripts/bench_seed.py로 발급)
    BENCH_BASE_URL  측정 대상 서버 (기본 http://127.0.0.1:8001)
    BENCH_DB_DSN    지정하면 부하 중 DB 연결 수의 최댓값도 기록한다
                    예) postgresql://dev:dev1234@localhost:5432/dev
"""
import asyncio
import os
import statistics
import sys
import time

import httpx

BASE_URL = os.environ.get("BENCH_BASE_URL", "http://127.0.0.1:8001")
# scripts/bench_seed.py의 TARGET_DATE와 같아야 한다.
TARGET_DATE = "2026-11-30"
URL = f"{BASE_URL}/report/weekly-scores?target_date={TARGET_DATE}"

TOTAL = 400
CONCURRENCY = 20
WARMUP = 20  # 측정에 넣지 않는 준비 요청 (첫 연결 생성 비용 제외)

CONNECTION_COUNT_SQL = """
    SELECT count(*) FROM pg_stat_activity
    WHERE datname = current_database() AND pid <> pg_backend_pid()
"""


async def sample_db_connections(dsn: str, stop: asyncio.Event, samples: list[int]):
    """부하가 끝날 때까지 0.1초마다 DB 연결 수를 기록한다 (측정용 연결 자신은 제외)."""
    import asyncpg

    conn = await asyncpg.connect(dsn)
    try:
        while not stop.is_set():
            samples.append(await conn.fetchval(CONNECTION_COUNT_SQL))
            await asyncio.sleep(0.1)
    finally:
        await conn.close()


async def main(label: str) -> None:
    token = os.environ.get("BENCH_TOKEN")
    if not token:
        sys.exit("BENCH_TOKEN 환경변수가 필요하다 (scripts/bench_seed.py 참고)")
    headers = {"Authorization": f"Bearer {token}"}
    dsn = os.environ.get("BENCH_DB_DSN")

    latencies: list[float] = []
    codes: list[int] = []
    sem = asyncio.Semaphore(CONCURRENCY)

    async with httpx.AsyncClient(timeout=30, headers=headers) as client:

        async def one(record: bool = True):
            async with sem:
                start = time.perf_counter()
                try:
                    code = (await client.get(URL)).status_code
                except httpx.HTTPError:
                    code = 0  # 연결 실패·타임아웃도 오류로 센다
                if record:
                    latencies.append((time.perf_counter() - start) * 1000)
                    codes.append(code)

        await asyncio.gather(*[one(record=False) for _ in range(WARMUP)])

        stop = asyncio.Event()
        samples: list[int] = []
        sampler = (
            asyncio.create_task(sample_db_connections(dsn, stop, samples))
            if dsn
            else None
        )

        started = time.perf_counter()
        await asyncio.gather(*[one() for _ in range(TOTAL)])
        elapsed = time.perf_counter() - started

        stop.set()
        if sampler:
            await sampler

    cuts = statistics.quantiles(latencies, n=100)
    errors = sum(code != 200 for code in codes)
    db_conn = f"db_conn_peak={max(samples)}" if samples else "db_conn_peak=측정 미실행"
    print(
        f"{label}: n={TOTAL} c={CONCURRENCY} "
        f"p50={cuts[49]:.0f}ms p95={cuts[94]:.0f}ms max={max(latencies):.0f}ms "
        f"errors={errors} rps={TOTAL / elapsed:.0f} {db_conn}"
    )
    if errors:
        failed = sorted({code for code in codes if code != 200})
        print(f"  오류 상태 코드: {failed} (0은 연결 실패·타임아웃)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("사용법: python scripts/bench.py <라벨>   예) before, after")
    asyncio.run(main(sys.argv[1]))
