"""리포트 생성 요청 1건 동안 열린 DB 트랜잭션마다 걸린 시간을 잰다.

scripts/measure_tx.py가 구현 전·후 코드에서 각각 실행한다. 직접 실행할 때는:

    poetry run python -m pytest scripts/tx_timing_probe.py -s -q -p no:cacheprovider

- 테스트 DB(memind_test)와 tests/conftest.py의 픽스처를 쓴다.
- 가짜 추출기 3개가 호출마다 LLM_DELAYS초씩 기다리게 해서 LLM 응답 시간을 흉내 낸다.
- 엔진의 begin·commit·rollback 이벤트로 트랜잭션마다 시작부터 끝까지의 시간을 기록한다.

환경변수
    LLM_DELAYS  쉼표로 구분한 가짜 LLM 지연(초). 기본 "0.5,1,3"
"""
import asyncio
import os
import time

import pytest
from sqlalchemy import event

from tests.conftest import FakeExtractor, client, session_factory, user_a  # noqa: F401

DELAYS = [float(d) for d in os.environ.get("LLM_DELAYS", "0.5,1,3").split(",")]


@pytest.mark.parametrize("llm_delay", DELAYS)
async def test_transaction_durations(
    client, session_factory, user_a, monkeypatch, llm_delay
):
    _, conversation, headers = user_a
    engine = session_factory.kw["bind"].sync_engine

    for name in ("get_keywords", "get_summary", "get_emotions"):
        original = getattr(FakeExtractor, name)

        async def slow(self, chat_history, _original=original):
            await asyncio.sleep(llm_delay)
            return await _original(self, chat_history)

        monkeypatch.setattr(FakeExtractor, name, slow)

    opened = {}
    finished = []

    def on_begin(conn):
        opened[id(conn)] = time.perf_counter()

    def on_end(conn):
        start = opened.pop(id(conn), None)
        if start is not None:
            finished.append(time.perf_counter() - start)

    listeners = [("begin", on_begin), ("commit", on_end), ("rollback", on_end)]
    for name, fn in listeners:
        event.listen(engine, name, fn)
    try:
        request_start = time.perf_counter()
        response = await client.post(
            "/report/create-daily",
            json={"conversation_id": str(conversation.id)},
            headers=headers,
        )
        request_time = time.perf_counter() - request_start
    finally:
        for name, fn in listeners:
            event.remove(engine, name, fn)

    assert response.status_code == 200
    # commit·rollback 이벤트 없이 끝난 트랜잭션이 있으면 요청 종료 시점까지를 길이로 본다.
    now = time.perf_counter()
    durations = finished + [now - start for start in opened.values()]
    print(
        f"\nRESULT llm_delay={llm_delay} request_ms={request_time * 1000:.1f} "
        f"transactions={len(durations)} unclosed={len(opened)} "
        f"longest_ms={max(durations) * 1000:.1f}"
    )
