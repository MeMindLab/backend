# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

아래는 AGENTS.md에 없는 보충 내용이다.

## 프로젝트 개요

MeMind 백엔드. AI 친구 "구르미"와 대화하며 쓰는 감정일기 앱의 API 서버.
FastAPI(async) + SQLAlchemy 2.0(asyncpg) + LangChain/OpenAI + Supabase(Postgres·Storage). 배포는 Fly.io.

## 추가 명령어

```bash
docker-compose exec -it fastapi /bin/bash      # 컨테이너 쉘 (마이그레이션 생성 등은 여기서)
poetry run pytest path/to/test_file.py::test_name   # 단일 테스트
```

- `.env`가 없거나 필수값(Twilio, OpenAI 등)이 비어 있으면 설정 검증 단계에서 서버가 시작되지 않음
- 작업 브랜치는 `dev`, 배포는 `main`

## 아키텍처

### DI와 트랜잭션
- 모든 계층이 FastAPI `Depends`를 **생성자 기본값**으로 받아 조립됨 (예: `ReportService.__init__(self, keyword_extractor = Depends(KeywordExtractor), ...)`). 서비스/리포지토리를 FastAPI 밖에서 직접 생성하려면 인자를 모두 명시해야 함.
- 서비스에서 `HTTPException`을 직접 던지는 곳이 많음. 전역 핸들러는 `app/exceptions/exception.py`의 `ServiceException`만 처리(500이면 Sentry 전송, `app/main.py`).
- 리포지토리 메서드가 대부분 각자 `session.commit()`을 호출함 → 여러 리포지토리 호출을 묶는 트랜잭션 단위가 없음. 예외: 리포트 저장은 `ReportRepository.create_*`가 flush만 하고 `ReportService.create_report`가 레몬 차감과 함께 한 번에 commit/rollback.
- DB 엔진: `create_app()`에서 `SqlaEngine`(엔진 = 커넥션 풀)을 앱당 1개 만들고, `lifespan`에서 `app.state.session_factory`로 공유, 종료 시 `engine.dispose()` (`app/main.py`).
- DB 세션: `app/core/dependencies.py`의 `get_db`가 `app.state.session_factory`로 요청마다 세션 하나를 열고 닫기만 함 (commit/rollback은 하지 않음).

### 도메인 모델 (Conversation이 중심)
- 사용자당 하루 1개의 `Conversation`(= 일기). DB 유니크 제약 `uq_conversation_user_date`(`user_id`, `date`)로 강제하며, 동시 생성으로 제약에 걸리면 `ConversationService.start_conversation`이 기존 대화를 돌려줌. `Message`, `Image`, `Report`가 모두 `conversation_id`에 종속되며, 소유자 정보는 `Conversation.user_id`에만 있음. 리포트의 사용자 범위 조회는 `Conversation`과 조인해서 필터링해야 함 (`ReportRepository.get_weekly_scores` 참고).
- 대화 하나에 리포트 하나: 유니크 제약 `uq_report_conversation_id`. 동시 요청이 제약에 걸리면 409.
- `Report`는 `ReportSummary`(→ `Tags`, JSONB 리스트), `Emotion`(6개 감정 점수 + `total_score`), `DrawingDiary`(DALL·E 그림일기, nullable)를 FK로 참조. 리스트 API 커서는 `Report.snowflake_id`.
- `Lemon`은 리포트 생성에 소모되는 사용자 재화 (`ReportService.create_report`에서 잔량 확인 후 차감).
- 새 모델을 추가하면 `alembic/env.py`에 import해야 autogenerate가 인식함.

### LLM 흐름 (`app/service/llm/`, `app/service/report/`)
- `OpenAIClient`: `ChatOpenAI`(temperature 0.1) 래퍼, 의존성 주입으로 요청마다 생성.
- 채팅(`MessageService.answer_message`): DB의 기존 메시지를 매 요청 `ConversationChain`(LangChain `ConversationSummaryBufferMemory`)에 다시 채운 뒤 응답 생성. 시스템 프롬프트/첫 인사는 `PromptGenerator.generate_chat_prompt`에 하드코딩, few-shot 예시는 `app/prompt/examples.py`. 대화 길이 13 초과 시 `is_enough=True`(리포트 생성 가능 신호).
- 리포트 생성: `KeywordExtractor` → `SummaryExtractor` → `EmotionExtractor`를 순차 호출. 각각 `MessageGetter.get_chat_history`로 대화를 다시 조회하고 `prompt | llm | JsonOutputParser` 체인을 실행 (요약만 `OutputFixingParser` 사용). 감정 `total_score`는 LLM이 프롬프트(`emotion.yaml`) 지시대로 계산한 값을 그대로 저장.

### 프롬프트 파일
- `app/prompt/`는 `.gitignore`에 포함되어 있음. `emotion.yaml`, `summary.yaml`, `examples.py`만 강제 추적되고, `keyword.yaml`, `image.yaml`은 로컬에만 존재.
- `PromptGenerator`가 `./app/prompt/...` 상대경로로 로드하므로 프로젝트 루트에서 실행해야 함.

### 설정
- `app/core/config.py`의 `ConfigTemplate`(pydantic-settings, `.env`). 실제 DB 연결(`db_uri`)은 로컬이든 운영이든 `SUPABASE_DATABASE_*` 값을 사용함 — `DATABASE_*` 필드는 쓰이지 않음. 로컬 docker-compose에서는 `.env.example`처럼 `SUPABASE_DATABASE_HOST=memind-postgres`로 설정.
- 외부 연동: Supabase Storage(이미지, `app/utils/image.py`), Twilio Verify(SMS 인증), Sentry, sqladmin 관리자 페이지(`app/core/modules.py`).
