"""벤치마크용 합성 사용자와 리포트 7건을 로컬 DB에 만들고 access token을 출력한다.

토큰만 stdout으로 내보내므로 환경변수에 바로 담아 쓴다 (화면·파일에 남기지 않는다).

    export BENCH_TOKEN=$(SUPABASE_DATABASE_HOST=localhost poetry run python scripts/bench_seed.py)

이미 합성 사용자가 있으면 데이터를 다시 만들지 않고 토큰만 새로 발급한다.
"""
import asyncio
import os
import sys
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, os.getcwd())  # 프로젝트 루트에서 실행해 app 패키지를 찾는다

from app.auth.jwt_hanlder import create_access_token  # noqa: E402
from app.core.config import get_config  # noqa: E402
from app.models import Conversation, Emotion, Report, ReportSummary, User  # noqa: E402

BENCH_EMAIL = "bench-user@example.com"
# scripts/bench.py의 TARGET_DATE와 같아야 한다. 날짜를 고정해 언제 재도 같은 7건이 조회되게 한다.
TARGET_DATE = date(2026, 11, 30)
LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "memind-postgres"}


async def main() -> None:
    config = get_config()
    # 합성 데이터를 운영 DB에 넣지 않도록 로컬 DB에서만 실행한다.
    if config.SUPABASE_DATABASE_HOST not in LOCAL_DB_HOSTS:
        sys.exit("bench_seed는 로컬 DB에서만 실행한다 (SUPABASE_DATABASE_HOST=localhost)")

    engine = create_async_engine(config.db_uri)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        user = (
            await session.execute(select(User).where(User.email == BENCH_EMAIL))
        ).scalar_one_or_none()

        if user is None:
            # password는 bcrypt 해시가 아니므로 이 계정으로는 로그인할 수 없다.
            user = User(email=BENCH_EMAIL, password="!")
            session.add(user)
            await session.flush()

            for days_ago in range(7):
                day = TARGET_DATE - timedelta(days=days_ago)
                conversation = Conversation(user_id=user.id, date=day)
                emotion = Emotion(
                    total_score=50 + days_ago,
                    comfortable_score=1,
                    happy_score=1,
                    sad_score=1,
                    joyful_score=1,
                    annoyed_score=1,
                    lethargic_score=1,
                )
                summary = ReportSummary(contents="bench-fixture-summary")
                session.add_all([conversation, emotion, summary])
                await session.flush()

                noon = datetime.combine(day, time(12, 0), tzinfo=timezone.utc)
                session.add(
                    Report(
                        conversation_id=conversation.id,
                        emotion_id=emotion.id,
                        report_summary_id=summary.id,
                        created_at=noon,
                        updated_at=noon,
                    )
                )
            await session.commit()
            print("합성 사용자와 리포트 7건을 만들었다", file=sys.stderr)
        else:
            print("기존 합성 사용자를 재사용한다", file=sys.stderr)

    await engine.dispose()

    # 측정을 여러 번 반복할 수 있게 유효기간을 1시간으로 둔다.
    token = create_access_token({"id": str(user.id)}, expires_delta=timedelta(hours=1))
    print(token)


asyncio.run(main())
