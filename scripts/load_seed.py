"""응답시간 측정용 합성 데이터를 부하 측정 전용 DB(*_load)에 대량으로 넣고 access token을 출력한다.

데이터가 몇 줄뿐이면 인덱스가 없어도 빨라서 병목이 보이지 않는다. 그래서 다른 사용자의 데이터까지 채운다.

    export LOAD_TOKEN=$(SUPABASE_DATABASE_HOST=localhost SUPABASE_DATABASE_NAME=memind_load \\
        poetry run python scripts/load_seed.py)

- 측정 대상 사용자: 2025-12-01 ~ 2026-11-30 하루 1개씩 365일치 대화·메시지·리포트
- 배경 사용자: BACKGROUND_USERS명 × BACKGROUND_DAYS일치 대화·메시지·리포트
- 대화마다 메시지 MESSAGES_PER_CONVERSATION개 (리포트 상세 조회가 대화 내역을 함께 읽는다)
- 이미 측정 대상 사용자가 있으면 데이터를 다시 만들지 않고 토큰만 새로 발급한다.
- 토큰만 stdout으로 내보낸다 (화면·파일에 남기지 않도록 환경변수에 바로 담는다).
"""
import asyncio
import os
import random
import sys
import uuid
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, os.getcwd())  # 프로젝트 루트에서 실행해 app 패키지를 찾는다

from app.auth.jwt_hanlder import create_access_token  # noqa: E402
from app.core.config import get_config  # noqa: E402
from app.models import (  # noqa: E402
    Conversation,
    Emotion,
    Report,
    Message,
    ReportSummary,
    User,
)
from app.models.report import Tags  # noqa: E402

TARGET_EMAIL = "load-user@example.com"
TARGET_DATE = date(2026, 11, 30)
TARGET_DAYS = 365
BACKGROUND_USERS = 500
BACKGROUND_DAYS = 60
# 리포트를 만들 수 있는 대화 길이(13 초과)에 맞춘다.
MESSAGES_PER_CONVERSATION = 14
KEYWORDS = ["산책", "카페", "운동", "회사", "친구", "가족", "공부", "여행"]
LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "memind-postgres"}
BATCH = 5000


def build_rows(user_id: uuid.UUID, days: int, rng: random.Random, snowflake: list):
    """사용자 1명의 days일치 대화·감정·요약·태그·리포트 행을 만든다."""
    rows = {
        name: []
        for name in ("conversation", "message", "emotion", "summary", "tags", "report")
    }
    for days_ago in range(days):
        day = TARGET_DATE - timedelta(days=days_ago)
        noon = datetime.combine(day, time(12, 0), tzinfo=timezone.utc)
        ids = {name: uuid.uuid4() for name in ("conversation", "emotion", "summary")}
        rows["conversation"].append(
            {"id": ids["conversation"], "user_id": user_id, "date": day}
        )
        rows["message"].extend(
            {
                "id": uuid.uuid4(),
                "conversation_id": ids["conversation"],
                "is_from_user": index % 2 == 0,
                "message": "load-fixture-message",
                "index": index,
                # 이 컬럼은 시간대 없는 DateTime이라 UTC 값을 시간대 없이 넣는다.
                "message_timestamp": noon.replace(tzinfo=None)
                + timedelta(minutes=index),
            }
            for index in range(MESSAGES_PER_CONVERSATION)
        )
        rows["emotion"].append(
            {
                "id": ids["emotion"],
                "total_score": rng.randint(0, 100),
                "comfortable_score": rng.randint(0, 5),
                "happy_score": rng.randint(0, 5),
                "sad_score": rng.randint(0, 5),
                "joyful_score": rng.randint(0, 5),
                "annoyed_score": rng.randint(0, 5),
                "lethargic_score": rng.randint(0, 5),
            }
        )
        rows["summary"].append(
            {"id": ids["summary"], "contents": "load-fixture-summary"}
        )
        rows["tags"].append(
            {
                "id": uuid.uuid4(),
                "tags": rng.sample(KEYWORDS, 2),
                "report_summary_id": ids["summary"],
            }
        )
        snowflake[0] += 1
        rows["report"].append(
            {
                "id": uuid.uuid4(),
                "conversation_id": ids["conversation"],
                "emotion_id": ids["emotion"],
                "report_summary_id": ids["summary"],
                # 모델 기본값은 호출마다 새 생성기를 만들어 대량 삽입에서 겹칠 수 있다. 직접 순번을 준다.
                "snowflake_id": snowflake[0],
                "created_at": noon,
                "updated_at": noon,
            }
        )
    return rows


async def insert_batches(conn, table, rows: list[dict]) -> None:
    for start in range(0, len(rows), BATCH):
        await conn.execute(insert(table), rows[start : start + BATCH])


async def main() -> None:
    config = get_config()
    # 합성 데이터를 운영·개발 DB에 넣지 않도록 로컬의 부하 측정 전용 DB에서만 실행한다.
    if config.SUPABASE_DATABASE_HOST not in LOCAL_DB_HOSTS or not str(
        config.SUPABASE_DATABASE_NAME
    ).endswith("_load"):
        sys.exit(
            "load_seed는 로컬의 *_load DB에서만 실행한다 "
            "(SUPABASE_DATABASE_HOST=localhost SUPABASE_DATABASE_NAME=memind_load)"
        )

    engine = create_async_engine(config.db_uri)
    async with engine.begin() as conn:
        target_id = (
            await conn.execute(select(User.id).where(User.email == TARGET_EMAIL))
        ).scalar_one_or_none()

        if target_id is None:
            rng = random.Random(42)  # 언제 만들어도 같은 데이터
            snowflake = [10**15]
            target_id = uuid.uuid4()
            # 가입 때처럼 닉네임·추천 코드를 채운다 (/users/me 응답에 추천 코드가 필수).
            # password는 bcrypt 해시가 아니므로 이 계정들로는 로그인할 수 없다.
            users = [
                {
                    "id": target_id if i == 0 else uuid.uuid4(),
                    "email": TARGET_EMAIL if i == 0 else f"load-bg-{i}@example.com",
                    "password": "!",
                    "nickname": f"load-{i}",
                    "referral_code": f"L{i:09d}",
                }
                for i in range(BACKGROUND_USERS + 1)
            ]
            await insert_batches(conn, User, users)

            all_rows = {
                name: []
                for name in (
                    "conversation",
                    "message",
                    "emotion",
                    "summary",
                    "tags",
                    "report",
                )
            }
            for index, user in enumerate(users):
                days = TARGET_DAYS if index == 0 else BACKGROUND_DAYS
                for name, rows in build_rows(user["id"], days, rng, snowflake).items():
                    all_rows[name].extend(rows)

            for name, table in (
                ("conversation", Conversation),
                ("message", Message),
                ("emotion", Emotion),
                ("summary", ReportSummary),
                ("tags", Tags),
                ("report", Report),
            ):
                await insert_batches(conn, table, all_rows[name])
            print(
                f"사용자 {len(users)}명, 메시지 {len(all_rows['message'])}건, "
                f"리포트 {len(all_rows['report'])}건을 만들었다",
                file=sys.stderr,
            )
        else:
            print("기존 합성 데이터를 재사용한다", file=sys.stderr)

    await engine.dispose()

    token = create_access_token(
        {"id": str(target_id)}, expires_delta=timedelta(hours=1)
    )
    print(token)


asyncio.run(main())
