import uuid
from datetime import datetime, timezone

import pytest

from tests.conftest import FakeExtractor, create_report

SUMMARY = "private-fixture-summary"  # FakeExtractor가 돌려주는 요약


def this_month() -> dict:
    now = datetime.now(timezone.utc)
    return {"year": now.year, "month": now.month}


# ---------- 익명: 토큰이 없으면 401 ----------


@pytest.mark.parametrize(
    "method, path, kwargs",
    [
        ("GET", f"/report/detail/{uuid.uuid4()}", {}),
        ("GET", f"/report/{uuid.uuid4()}", {}),
        ("POST", "/report/search", {"params": {"keywords": "산책"}}),
        ("GET", "/report/monthly-reports", {"params": {"year": 2026, "month": 12}}),
        (
            "POST",
            "/report/create-daily",
            {"json": {"conversation_id": str(uuid.uuid4())}},
        ),
    ],
)
async def test_anonymous_gets_401(client, method, path, kwargs):
    response = await client.request(method, path, **kwargs)
    assert response.status_code == 401


# ---------- 소유자 A: 기존 응답 형태 그대로 200 ----------


async def test_owner_reads_detail(client, user_a):
    _, conversation_a, headers_a = user_a
    report_id = await create_report(client, conversation_a, headers_a)

    response = await client.get(
        f"/report/detail/{conversation_a.id}", headers=headers_a
    )

    assert response.status_code == 200
    body = response.json()
    assert body["report_id"] == report_id
    assert body["conversation_id"] == str(conversation_a.id)
    assert body["report_summary"] == {"summary": SUMMARY, "tags": ["산책", "카페"]}
    assert set(body) == {
        "report_id",
        "report_summary",
        "emotions",
        "conversation_id",
        "drawing_diary",
        "chat_history",
        "images",
    }


async def test_owner_reads_report_by_id(client, user_a):
    _, conversation_a, headers_a = user_a
    report_id = await create_report(client, conversation_a, headers_a)

    response = await client.get(f"/report/{report_id}", headers=headers_a)

    assert response.status_code == 200
    assert response.json()["report_id"] == report_id


# ---------- 타 사용자 B: 남의 것은 없는 것과 같은 404 ----------


async def test_other_user_cannot_read_detail(client, user_a, user_b):
    _, conversation_a, headers_a = user_a
    _, _, headers_b = user_b
    await create_report(client, conversation_a, headers_a)

    response = await client.get(
        f"/report/detail/{conversation_a.id}", headers=headers_b
    )

    assert response.status_code == 404
    assert SUMMARY not in response.text


async def test_other_user_cannot_read_report_by_id(client, user_a, user_b):
    _, conversation_a, headers_a = user_a
    _, _, headers_b = user_b
    report_id = await create_report(client, conversation_a, headers_a)

    response = await client.get(f"/report/{report_id}", headers=headers_b)

    assert response.status_code == 404
    assert SUMMARY not in response.text


async def test_other_user_cannot_create_report_and_no_llm_call(client, user_a, user_b):
    _, conversation_a, _ = user_a
    _, _, headers_b = user_b

    response = await client.post(
        "/report/create-daily",
        json={"conversation_id": str(conversation_a.id)},
        headers=headers_b,
    )

    assert response.status_code == 404
    assert FakeExtractor.calls == 0


async def test_missing_ids_get_same_404(client, user_a):
    _, _, headers_a = user_a

    detail = await client.get(f"/report/detail/{uuid.uuid4()}", headers=headers_a)
    by_id = await client.get(f"/report/{uuid.uuid4()}", headers=headers_a)
    create = await client.post(
        "/report/create-daily",
        json={"conversation_id": str(uuid.uuid4())},
        headers=headers_a,
    )

    assert [detail.status_code, by_id.status_code, create.status_code] == [
        404,
        404,
        404,
    ]
    assert FakeExtractor.calls == 0


# ---------- 목록·검색: 본인 자료만 ----------


async def test_search_returns_only_own_reports(client, user_a, user_b):
    _, conversation_a, headers_a = user_a
    _, conversation_b, headers_b = user_b
    report_a = await create_report(client, conversation_a, headers_a)
    report_b = await create_report(client, conversation_b, headers_b)

    response_a = await client.post(
        "/report/search", params={"keywords": "산책"}, headers=headers_a
    )
    response_b = await client.post(
        "/report/search", params={"keywords": "산책"}, headers=headers_b
    )

    assert response_a.status_code == 200
    assert [r["report_id"] for r in response_a.json()["reports"]] == [report_a]
    assert [r["report_id"] for r in response_b.json()["reports"]] == [report_b]


async def test_search_shows_nothing_of_other_user(client, user_a, user_b):
    _, conversation_a, headers_a = user_a
    _, _, headers_b = user_b
    await create_report(client, conversation_a, headers_a)

    response = await client.post(
        "/report/search", params={"keywords": "산책", "limit": 1}, headers=headers_b
    )

    assert response.status_code == 200
    assert response.json() == {"reports": [], "next_cursor": None}


async def test_monthly_returns_only_own_reports(client, user_a, user_b):
    _, conversation_a, headers_a = user_a
    _, conversation_b, headers_b = user_b
    report_a = await create_report(client, conversation_a, headers_a)
    report_b = await create_report(client, conversation_b, headers_b)

    response_a = await client.get(
        "/report/monthly-reports", params=this_month(), headers=headers_a
    )
    response_b = await client.get(
        "/report/monthly-reports", params=this_month(), headers=headers_b
    )

    assert response_a.status_code == 200
    assert [r["report_id"] for r in response_a.json()["reports"]] == [report_a]
    assert [r["report_id"] for r in response_b.json()["reports"]] == [report_b]


async def test_monthly_shows_nothing_of_other_user(client, user_a, user_b):
    _, conversation_a, headers_a = user_a
    _, _, headers_b = user_b
    await create_report(client, conversation_a, headers_a)

    response = await client.get(
        "/report/monthly-reports",
        params={**this_month(), "limit": 1},
        headers=headers_b,
    )

    assert response.status_code == 200
    assert response.json() == {"reports": [], "next_cursor": None}
