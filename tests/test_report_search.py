from datetime import date, datetime, timedelta, timezone

from sqlalchemy import event

from app.models import Conversation
from app.models.report import Emotion, Report, ReportSummary, Tags

BASE_TIME = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)


async def add_report(session_factory, user, tags: list[str], day: int) -> str:
    """태그를 정해서 리포트를 바로 저장한다. 가짜 추출기는 태그가 항상 같아서 쓰지 않는다."""
    async with session_factory() as session:
        conversation = Conversation(
            user_id=user.id, date=date(2026, 11, 1) + timedelta(days=day)
        )
        summary = ReportSummary(contents="synthetic-summary")
        emotion = Emotion(total_score=0)
        session.add_all([conversation, summary, emotion])
        await session.flush()
        session.add(Tags(tags=tags, report_summary_id=summary.id))
        report = Report(
            conversation_id=conversation.id,
            report_summary_id=summary.id,
            emotion_id=emotion.id,
            created_at=BASE_TIME + timedelta(days=day),
        )
        session.add(report)
        await session.commit()
        return str(report.id)


async def test_search_matches_any_keyword_newest_first(client, session_factory, user_a):
    user, _, headers = user_a
    walk_cafe = await add_report(session_factory, user, ["산책", "카페"], day=1)
    exercise = await add_report(session_factory, user, ["운동"], day=2)
    await add_report(session_factory, user, ["독서"], day=3)

    response = await client.post(
        "/report/search", params={"keywords": "산책 운동"}, headers=headers
    )

    assert response.status_code == 200
    assert [r["report_id"] for r in response.json()["reports"]] == [exercise, walk_cafe]


async def test_search_query_does_not_grow_with_other_users_data(
    client, session_factory, user_a, user_b
):
    user, _, headers = user_a
    other_user, _, _ = user_b
    mine = await add_report(session_factory, user, ["산책"], day=0)
    for day in range(1, 31):
        await add_report(session_factory, other_user, ["산책"], day=day)

    # 검색 요청이 DB에 보내는 SQL마다 바인드 파라미터 수를 기록한다.
    engine = session_factory.kw["bind"].sync_engine
    param_counts = []

    def record(conn, cursor, statement, parameters, context, executemany):
        param_counts.append(len(parameters))

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = await client.post(
            "/report/search", params={"keywords": "산책"}, headers=headers
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert [r["report_id"] for r in response.json()["reports"]] == [mine]
    # 다른 사용자의 리포트 30개가 쿼리 크기에 끼어들면 안 된다.
    assert max(param_counts) < 30, param_counts
