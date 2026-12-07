"""LLM을 부르지 않는 조회 엔드포인트에 같은 조건으로 요청을 보낸다. 응답시간은 서버의 요청 로그로 잰다.

    poetry run python scripts/load_requests.py
    poetry run python scripts/analyze_latency.py <서버 로그> --request-id-prefix load-

- 측정 요청은 X-Request-ID를 load-로, 준비 요청은 warmup-으로 시작하게 붙인다.
  분석할 때 접두사로 준비 요청(첫 연결 생성 비용)을 뺀다.
- 엔드포인트마다 따로 보내 서로의 부하가 섞이지 않게 한다.

환경변수
    LOAD_TOKEN      합성 사용자의 access token (필수, scripts/load_seed.py로 발급)
    LOAD_BASE_URL   측정 대상 서버 (기본 http://127.0.0.1:8001)
"""
import asyncio
import itertools
import os
import sys

import httpx

BASE_URL = os.environ.get("LOAD_BASE_URL", "http://127.0.0.1:8001")
# scripts/load_seed.py의 TARGET_DATE와 같은 달
YEAR, MONTH, TARGET_DATE = 2026, 11, "2026-11-30"

REQUESTS_PER_ENDPOINT = 300
CONCURRENCY = 10
WARMUP = 10


async def fetch_ids(client: httpx.AsyncClient) -> tuple[list[str], list[str]]:
    """상세 조회에 쓸 대화 ID와 리포트 ID를 API로 가져온다."""
    conversations = (
        await client.get(
            "/chat/monthly-conversations", params={"year": YEAR, "month": MONTH}
        )
    ).json()["conversations"]
    reports = (
        await client.get(
            "/report/monthly-reports",
            params={"year": YEAR, "month": MONTH, "limit": 100},
        )
    ).json()["reports"]
    conversation_ids = [c["conversation_id"] for c in conversations]
    report_ids = [r["report_id"] for r in reports]
    if not conversation_ids or not report_ids:
        sys.exit("측정할 대화·리포트가 없다. scripts/load_seed.py를 먼저 실행한다")
    return conversation_ids, report_ids


def endpoints(conversation_ids: list[str], report_ids: list[str]):
    """(이름, 요청을 만드는 함수). 상세 조회는 ID를 돌려 가며 쓴다."""
    conversation_cycle = itertools.cycle(conversation_ids)
    report_cycle = itertools.cycle(report_ids)
    month = {"year": YEAR, "month": MONTH}
    return [
        ("users/me", lambda: ("GET", "/users/me", None)),
        ("chat/monthly", lambda: ("GET", "/chat/monthly-conversations", month)),
        (
            "report/detail",
            lambda: ("GET", f"/report/detail/{next(conversation_cycle)}", None),
        ),
        ("report/by-id", lambda: ("GET", f"/report/{next(report_cycle)}", None)),
        ("report/search", lambda: ("POST", "/report/search", {"keywords": "산책"})),
        ("report/monthly", lambda: ("GET", "/report/monthly-reports", month)),
        (
            "report/weekly",
            lambda: ("GET", "/report/weekly-scores", {"target_date": TARGET_DATE}),
        ),
    ]


async def run_endpoint(client, name: str, make_request, index: int) -> tuple[int, int]:
    """준비 요청 뒤 측정 요청을 동시 CONCURRENCY개로 보낸다. (요청 수, 2xx가 아닌 수)를 돌려준다."""
    sem = asyncio.Semaphore(CONCURRENCY)
    failures = 0

    async def one(request_id: str):
        nonlocal failures
        method, path, params = make_request()
        async with sem:
            try:
                response = await client.request(
                    method, path, params=params, headers={"X-Request-ID": request_id}
                )
                failures += response.status_code >= 300
            except httpx.HTTPError:
                failures += 1

    await asyncio.gather(*[one(f"warmup-{index}-{i}") for i in range(WARMUP)])
    failures = 0
    await asyncio.gather(
        *[one(f"load-{index}-{i}") for i in range(REQUESTS_PER_ENDPOINT)]
    )
    return REQUESTS_PER_ENDPOINT, failures


async def main() -> None:
    token = os.environ.get("LOAD_TOKEN")
    if not token:
        sys.exit("LOAD_TOKEN 환경변수가 필요하다 (scripts/load_seed.py 참고)")

    async with httpx.AsyncClient(
        base_url=BASE_URL, timeout=30, headers={"Authorization": f"Bearer {token}"}
    ) as client:
        conversation_ids, report_ids = await fetch_ids(client)
        for index, (name, make_request) in enumerate(
            endpoints(conversation_ids, report_ids)
        ):
            count, failures = await run_endpoint(client, name, make_request, index)
            print(f"{name:<16} 요청 {count}건, 2xx 아님 {failures}건")


if __name__ == "__main__":
    asyncio.run(main())
