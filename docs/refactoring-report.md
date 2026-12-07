# MeMind 백엔드 리팩토링 보고서

AI 친구와 대화하며 쓰는 감정일기 앱 MeMind의 API 서버(FastAPI, SQLAlchemy async, PostgreSQL, LangChain/OpenAI)를 리팩토링한 기록이다. 운영 중인 코드에서 보안·데이터 정합성·DB 자원 문제를 찾아 테스트로 재현하고 고쳤다.

- 기간: 2026-12-02 ~ 12-04
- 브랜치: `refactor/phase1`·`refactor/logging`·`refactor/supabase-client`(`dev`·`main` 병합, 운영 배포는 아직), 검색 개선은 `refactor/search-query`
- 테스트: 0개 → 79개

## 1. 요약

| 문제 | 해결 | 결과 |
|---|---|---|
| 로그인한 사용자가 남의 일기 ID로 리포트를 조회·생성하고, 남의 대화에 채팅·이미지를 쓸 수 있었다 | 대화 소유자 기준 인가. 남의 것과 없는 것은 같은 404 | 교차 사용자 테스트 30개로 차단 확인. 거부된 요청에서 LLM·Storage 호출 0회 |
| 요청마다 DB 커넥션 풀이 새로 생겨 연결이 쌓였다 | 엔진(커넥션 풀)을 앱 시작 때 한 번 만들어 공유 | 동시 20요청에서 DB 연결 최댓값 66~68 → 9~15, 응답 p95 4.5~5.0초 → 3.7~3.8초 |
| 리포트 저장 중 실패하면 일부만 남고, 동시 요청에서 재화(레몬)가 이중 차감되고, LLM을 기다리는 동안 트랜잭션이 열려 있었다 | 조건부 UPDATE, 저장을 하나의 트랜잭션으로, LLM 호출 전에 읽기 트랜잭션 종료 | 부분 저장·이중 차감 0. 최장 트랜잭션 3.02초 → 0.03초 (가짜 LLM 1초 지연 기준) |
| 같은 대화에 리포트가 2개 생길 수 있었다 | DB 유니크 제약, 경쟁에서 진 요청은 409 | 같은 대화 동시 요청 `[200, 409]`, 리포트 1건 |
| PR에 자동 검사가 없고 `main` push가 테스트 없이 배포됐다 | GitHub Actions: lint·test → Docker build → 배포, 브랜치 보호 | 실패 테스트를 넣은 PR이 병합 차단(`BLOCKED`)되는 것을 확인 |
| 서버가 정상인지 확인할 방법이 없었고, 배포는 기존 서버를 바로 교체했다 | `/health`(DB 확인)·`/health/live`·`/health/ready`, Docker 헬스체크, Fly 헬스체크와 Blue/Green 배포 | DB 장애 시 503·`unhealthy`, 복구 시 `healthy` 확인 (Fly 전환은 첫 배포 때 확인) |
| 오류가 나도 어떤 요청이었는지 찾을 수 없었고, 예외는 `print`로만 남았다 | 요청 ID, 요청마다 JSON 한 줄 로그(라우트·상태·소요시간·사용자), 5xx는 ERROR, `print` 8곳 → `logger` | 요청 ID로 한 요청의 로그를 모음. 엔드포인트별 응답시간 기준선 확보: 조회 API P95 1.6~1.9초, 검색 4.9초, `/users/me` 0.18초 |
| 조회 API가 요청마다 Supabase 클라이언트를 새로 만들었다 (생성 1회 약 50ms) | 클라이언트를 설정값당 하나만 만들어 공유 | 리포트·채팅 조회 API 5개 P95 30~37% 감소 (예: 월별 리포트 조회 1.84~1.89초 → 1.08~1.26초) |
| 검색 API가 모든 사용자의 태그 7,692행을 파이썬 객체로 가져온 뒤 ID 7,694개짜리 `IN`으로 다시 조회했다 | 실행계획·프로파일로 병목이 DB 밖(객체 생성)임을 확인하고, 태그 조건을 서브쿼리로 DB 안에서 처리 | 검색 P95 3.77~4.08초 → 1.07~1.11초(-72%), 요청 1건 237~305ms → 28~46ms. 인덱스는 근거 부족으로 넣지 않음 |

모든 수치는 로컬 장비에서 같은 조건으로 전후를 잰 값이다. 운영 환경의 성능이 아니다. 측정 조건은 부록 A에 있다.

## 2. 문제와 해결

### 2-1. 다른 사용자의 일기에 접근할 수 있었다

- **증상:** 사용자 B가 자기 토큰으로 A의 `conversation_id`를 보내면 A의 리포트를 읽고, A의 대화로 리포트를 만들고(LLM 비용 발생), A의 대화에 채팅과 이미지를 쓸 수 있었다. 리포트 조회·검색·채팅 등 일부 경로는 토큰 없이도 호출됐다.
- **원인:** 인증(누구인가)만 있고 인가(이 대화의 주인인가)가 없었다. 소유자 정보는 `Conversation.user_id`에만 있는데, 리포트·메시지·이미지 조회가 이 테이블과 조인하지 않았다.
- **해결:**
  - 보호가 필요한 경로에 인증 의존성을 붙였다.
  - `ConversationRepository.get_owned_conversation`과 리포트 쿼리용 `owned_by`(Conversation 조인 + `user_id` 조건)를 만들어 리포트·채팅·이미지 경로에 적용했다.
  - 남의 것과 없는 것은 같은 404를 돌려 존재 여부를 숨겼다.
  - LLM 호출과 Storage 업로드보다 **먼저** 소유권을 확인해 무단 비용 발생을 막았다.
  - 채팅 엔드포인트의 `try/except print`가 404를 삼켜 200 `null`로 바꾸던 문제를 없앴다.
- **검증:** 경로마다 익명(401)·소유자(200)·다른 사용자(404) 교차 테스트 30개. 거부 시 가짜 LLM·Storage 호출 수 0, 메시지 저장 0을 함께 확인했다.
- **커밋:** `c054119`

### 2-2. 요청마다 커넥션 풀이 새로 생겼다

- **증상:** 조회 API에 동시 요청 20개를 보내면 DB 연결이 66~68개까지 열리고(`max_connections` 100), 부하가 끝나도 22개가 남았다.
- **원인:** DB 세션 의존성(`get_db`)이 요청마다 엔진을 새로 만들었다. SQLAlchemy의 엔진은 커넥션 풀이므로 요청마다 풀이 생기고 닫히지 않았다. 관리자 페이지도 엔진을 따로 하나 더 만들었다.
- **해결:** 엔진과 세션 팩토리를 앱 시작 때 한 번 만들고(`lifespan`), 앱 종료 때 `dispose`한다. 세션만 요청마다 열고 닫는다. 관리자 페이지도 같은 엔진을 쓴다.
- **결과:** 조회 API에 동시 20요청, 3회 범위. "후"는 모든 변경을 적용한 뒤 잰 값이다(엔진 공유 직후 값은 부록 B).

  | 지표 | 전 | 후 |
  |---|---|---|
  | 부하 중 DB 연결 최댓값 | 66~68 | 9~15 (풀 상한 15) |
  | 부하 후 남은 연결 | 22 | 5 (풀의 상시 연결) |
  | 응답 p50 | 3.6~3.7초 | 2.4초 |
  | 응답 p95 | 4.5~5.0초 | 3.7~3.8초 |
  | 오류 | 0 / 400 | 0 / 400 |

- **검증:** 엔진 생성 횟수 테스트(고치기 전 요청 3번에 4개 → 1개), 종료 시 `dispose` 호출 테스트. 실제 서버를 띄워 DB 연결 수가 기동 직후 0 → 요청 후 1 → 종료 후 0인 것을 확인했다.
- **커밋:** `c71dcf9`

### 2-3. 리포트 저장이 원자적이지 않았다

리포트 생성은 레몬(재화) 확인 → LLM 3회(키워드·요약·감정) → 4개 테이블 저장 → 레몬 차감 순서다.

- **증상과 원인:**

  | 증상 | 원인 |
  |---|---|
  | 저장 도중 실패하면 요약·태그·감정 행이 리포트 없이 남는다 | 저장소 메서드가 각자 `commit`했다 |
  | 동시 요청 두 개가 레몬 1개로 리포트 2개를 만든다 | 잔액 확인과 차감이 따로 실행됐다 |
  | LLM을 기다리는 동안 트랜잭션과 DB 연결을 쥐고 있다 | 첫 조회에서 시작된 트랜잭션이 LLM 3회 뒤의 첫 `commit`까지 이어졌다 |

- **해결:**
  - 레몬 차감을 조건부 UPDATE(`UPDATE ... WHERE lemon_count > 0 RETURNING id`)로 바꿨다. 확인과 차감이 한 문장이라 동시에 와도 DB가 한 건만 통과시킨다.
  - 저장소 메서드는 `flush`만 하고(FK에 필요한 id만 받음), 서비스에서 `commit`을 한 번만 한다. 실패하면 차감까지 함께 `rollback`한다.
  - 대화 내용을 먼저 읽고 읽기 트랜잭션을 끝낸 뒤 LLM을 호출한다. 추출기는 DB를 다시 조회하지 않고 미리 읽은 대화를 받는다. 저장은 LLM이 끝난 뒤 짧은 쓰기 트랜잭션에서 한다.
- **결과:** 리포트 생성 1건의 최장 트랜잭션 (가짜 LLM, 코드마다 3회 중앙값)

  | LLM 지연 (1회) | 전 | 후 |
  |---|---|---|
  | 0.5초 | 1.525초 | 0.031초 |
  | 1초 | 3.020초 | 0.031초 |
  | 3초 | 9.019초 | 0.032초 |

  전에는 트랜잭션 시간이 LLM 시간을 그대로 따라갔고, 후에는 LLM 지연과 무관하다. 요청 전체 시간은 LLM이 대부분이라 줄지 않았다. 줄어든 것은 DB 연결을 쥐는 시간이다.
- **검증:** 고치기 전 실패한 테스트 3개(저장 실패 시 행 남음, 동시 요청 `[200, 200]`, LLM 호출 중 열린 트랜잭션 1개)가 고친 뒤 통과. LLM 실패·레몬 0개·정상 생성 테스트 포함 6개.
- **커밋:** `70c9886`

### 2-4. 같은 대화에 리포트가 2개 생길 수 있었다

- **증상:** "이미 리포트가 있으면 400" 확인은 LLM 호출 전에 한 번만 한다. 같은 대화로 두 요청이 동시에 오면 둘 다 확인을 통과해 리포트 2개가 생긴다.
- **해결:**
  - `report.conversation_id`에 이름 있는 유니크 제약을 추가하고 Alembic 마이그레이션을 만들었다.
  - 제약 위반은 그 제약 이름일 때만 409로 바꾸고, 그 밖의 무결성 오류는 그대로 올린다.
  - 이 과정에서 asyncpg 드라이버는 제약 이름을 `exc.orig`가 아니라 `exc.orig.__cause__`에 둔다는 것을 실제 예외를 찍어 확인했다. 흔히 쓰는 `exc.orig.constraint_name`으로는 값이 나오지 않는다.
- **검증:** 같은 대화 동시 요청 `[200, 200]` → `[200, 409]`, 리포트 1건, 진 요청의 레몬 차감은 롤백. 마이그레이션은 `upgrade → downgrade → upgrade`로 제약이 생기고 사라지는지 확인했다.
- **커밋:** `2243e63`

### 2-5. 테스트가 배포를 막지 못했다

- **증상:** PR에 자동 검사가 없었다. `main`에 push하면 테스트 없이 바로 Fly.io 배포 job이 실행됐다.
- **해결:** GitHub Actions workflow를 아래 흐름으로 바꿨다. 어느 단계든 실패하면 그 뒤 단계는 실행되지 않는다.

  ```text
  lint (black) ─┐
                ├─> build (운영 Dockerfile) ─> deploy (main push에서만)
  test (pytest) ┘
  ```

  - test job은 Postgres 서비스를 띄우고 `.env.example`로 전체 테스트를 실행한다. 실제 비밀값은 쓰지 않는다.
  - 같은 PR에 새 커밋이 오면 이전 실행을 취소하고, `main` 배포는 중간에 끊지 않는다.
  - `dev`와 `main`에 브랜치 보호를 걸어 `lint`, `test`, `build`가 통과해야 병합할 수 있게 했다.
- **막힌 곳:** 첫 실행에서 `pipx`가 러너의 기본 Python 3.14로 Poetry를 설치해, 의존성(`pydantic-core`) 빌드가 실패했다. 로컬에서는 드러나지 않는 문제였다. `setup-python`으로 설치한 3.11에 Poetry를 직접 설치하도록 고쳤다.
- **검증:** 같은 코드에서 `assert False` 테스트 하나만 넣은 PR은 test 실패, build 건너뜀, 병합 상태 `BLOCKED`. 그 테스트가 없는 PR은 세 검사 모두 통과(`CLEAN`).
- **커밋:** `f0d5c4d`, `4dd1fa9`

### 2-6. 서버 상태를 확인할 방법이 없었다

- **증상:** 헬스체크 경로가 없었다. Fly.io는 서버 프로세스가 떠 있는지만 보고, 배포는 기존 머신을 새 버전으로 바로 교체했다. 새 버전이 DB에 붙지 못해도 그대로 트래픽을 받는다.
- **해결:**

  | 대상 | 변경 |
  |---|---|
  | 앱 | `GET /health`(DB `SELECT 1`, 실패 시 503), `GET /health/live`(DB 확인 없이 200), `GET /health/ready`(`/health`와 같음). 인증 없이 열린 경로라 503 응답에 오류 원문을 넣지 않고 서버 로그에만 남긴다 |
  | 로컬 docker-compose | `healthcheck:`가 10초마다 `/health` 호출 (이미지에 `curl`이 없어 Python `urllib` 사용) |
  | 운영 `fly.toml` | Fly 헬스체크가 `/health` 호출. `[deploy] strategy = "bluegreen"`: 새 머신이 검사를 통과해야 트래픽을 넘기고, 통과하지 못하면 기존 머신 유지 |
  | 배포 workflow | `flyctl deploy --image-label <커밋 SHA>`로 배포 기록과 커밋을 연결 |

- **설계:** 장애 원문을 로그에 ERROR로 남기면 10초마다 Sentry 이벤트가 쌓이므로 WARNING으로 남긴다. `/health/live`는 DB 장애 때문에 서버가 재시작되지 않도록 DB를 보지 않는다.
- **검증:**
  - 테스트 4개: DB 정상 200, DB 장애 503(오류 원문 없음), live는 DB와 무관, ready는 DB 상태를 따름. 구현 전에는 4개 모두 404로 실패.
  - 실제 컨테이너: DB 컨테이너를 멈추면 `/health` 503·`/health/live` 200, Docker 상태 `healthy` → `unhealthy`(30초) → DB 재시작 후 `healthy`(10초). 서버 재시작 없이 회복.
  - `fly config validate` 통과.
- **배포 후 확인 명령:** `fly status`(머신 상태), `fly checks list`(헬스체크 결과), `fly releases --image`(배포 기록과 이미지 라벨). 문제가 생기면 `fly releases --image`에서 이전 이미지를 찾아 `fly deploy --image <이전 이미지>`로 되돌린다.
- **커밋:** `cd28838`, `26865b3`

### 2-7. 오류가 나도 어떤 요청이었는지 알 수 없었다

- **증상:**
  - 앱 로그는 헬스체크 한 곳뿐이었고, 예외는 `print(e)` 8곳으로 남아 스택트레이스도 Sentry 전송도 없었다. 그중 4곳은 예외를 삼켜 오류가 어디에도 기록되지 않았다.
  - 요청 ID가 없어 "오류가 났다"는 제보를 받아도 어느 요청인지 로그에서 찾을 수 없었다.
  - 로그 형식은 우리가 정한 것이 아니었다. Supabase가 불러오는 `realtime` 패키지가 import 시점에 `logging.basicConfig(level=INFO)`를 실행해 루트 로거를 설정하고 있었다.
- **해결:**

  | 대상 | 변경 |
  |---|---|
  | 로그 형식 | 표준 `logging` + JSON 한 줄 포매터. `force=True`로 라이브러리가 붙인 설정을 지우고, `httpx`(외부 요청 URL)·`uvicorn.access`·`sqlalchemy.engine`은 WARNING 이상만 |
  | 요청 ID | 미들웨어가 요청마다 ID를 정해 `X-Request-ID` 응답 헤더와 Sentry 태그에 붙인다. 클라이언트가 보낸 ID는 `[A-Za-z0-9._-]{1,64}`일 때만 쓴다. `contextvars` + 로그 레코드 팩토리로 모든 로그에 `request_id`가 자동으로 붙는다 |
  | 요청 로그 | 요청마다 한 줄: `method`, `path`(쿼리 제외), `route`(라우트 템플릿), `status`, `duration_ms`, `user_id`. 5xx와 처리되지 않은 예외는 ERROR(예외는 스택트레이스 포함). 헬스체크·문서 경로는 남기지 않는다 |
  | `print` 8곳 | 예외를 삼키는 곳은 `logger.exception`, 다시 던지는 곳은 예외 이름만 WARNING (스택트레이스는 요청 로그가 한 번 남긴다) |

- **설계:**
  - 로그 레코드 팩토리를 쓴 이유: 로거 Filter는 하위 로거에서 올라온 로그에 적용되지 않고, 핸들러 Filter는 그 핸들러에서만 동작한다.
  - `user_id`는 `request.state`로 넘긴다. 인증 의존성이 동기 함수라 스레드풀에서 실행되어 `contextvars` 값이 미들웨어로 돌아오지 않는다.
  - 집계는 `path`가 아니라 `route`로 한다. `/report/detail/{conversation_id}`는 요청마다 경로가 달라 `path`로는 엔드포인트별 집계가 되지 않는다.
- **검증:**
  - 테스트 16개. 구현 전 실패를 확인했다(헤더 없음, 요청 로그 0줄, `request_id` 속성 없음, 5xx가 INFO 등).
  - 처리되지 않은 예외가 Sentry에 한 번만 가는지 테스트용 Sentry 전송기로 확인했다 (요청 로그와 Sentry ASGI 미들웨어가 같은 예외를 각각 보내지 않음).
  - 로컬 서버 로그: `{"logger": "app.request", "message": "GET /report/detail/1 401", "request_id": "demo-req-001", ..., "duration_ms": 2.2}`
- **엔드포인트별 응답시간 기준선:** 요청 로그를 `route`별로 묶어 P50·P95·P99·5xx 비율을 계산하는 `scripts/analyze_latency.py`로 쟀다. 조건은 부록 A, 원본은 부록 B.

  | 엔드포인트 | P50 | P95 |
  |---|---|---|
  | `POST /report/search` | 3.74초 | 4.90초 |
  | `GET /report/{report_id}` | 1.20초 | 1.90초 |
  | `GET /report/detail/{conversation_id}` | 1.22초 | 1.79초 |
  | `GET /report/monthly-reports`, `/report/weekly-scores`, `/chat/monthly-conversations` | 1.06~1.08초 | 1.65~1.76초 |
  | `GET /users/me` | 0.06초 | 0.18초 |

  - `/users/me`만 빠르다. 느린 엔드포인트는 모두 요청마다 Supabase 클라이언트를 새로 만드는 `ImageUtil`에 의존하고, 이 생성이 따로 재서 1회 50.1ms였다. 2-8에서 고치고 같은 조건으로 다시 쟀다.
  - 검색은 여기에 약 2.6초가 더 든다. 태그(JSONB) 검색에 인덱스가 없다.
- **커밋:** `87d2189`, `32d7a45`

### 2-8. 조회 API가 요청마다 Supabase 클라이언트를 새로 만들었다

- **증상:** 2-7의 엔드포인트별 측정에서 `/users/me`만 P50 0.07초이고, 리포트·채팅 조회는 모두 1.1초 안팎이었다.
- **원인:** 느린 엔드포인트는 모두 `ImageUtil`에 의존한다. FastAPI는 의존성 클래스를 요청마다 새로 만들고, `ImageUtil` 생성자가 매번 Supabase `AsyncClient`를 만들었다. 이 생성만 따로 재면 1회 50.1ms다. 동기 생성자라 스레드풀에서 실행되어, 동시 요청이 몰리면 대기 시간이 늘어난다. 이미지가 없는 조회도 이 비용을 냈다.
- **해결:** 클라이언트를 만드는 함수에 `functools.lru_cache`를 붙여 같은 설정값이면 처음 만든 클라이언트를 돌려준다. 서버 시작 때가 아니라 처음 쓰일 때 만들므로, 키가 잘못된 환경에서도 서버 시작은 이전처럼 막히지 않는다.
- **고치기 전 실패:** "요청 2번에 클라이언트 생성 1번" 테스트가 `assert 2 == 1`로 실패.
- **결과:** 같은 조건(부록 A의 2-7 조건)에서 고치기 전·후를 각 2회 쟀다. 범위는 2회 중 최소~최대, 변화는 2회 평균끼리 비교.

  | 엔드포인트 | P95 전 | P95 후 | 변화 |
  |---|---|---|---|
  | `GET /report/monthly-reports` | 1.84~1.89초 | 1.08~1.26초 | -37% |
  | `GET /chat/monthly-conversations` | 1.73~1.85초 | 1.01~1.30초 | -36% |
  | `GET /report/{report_id}` | 2.00~2.17초 | 1.25~1.50초 | -34% |
  | `GET /report/weekly-scores` | 1.90~1.98초 | 1.04~1.64초 | -31% |
  | `GET /report/detail/{conversation_id}` | 1.90~2.06초 | 1.29~1.47초 | -30% |
  | `POST /report/search` | 4.89~5.44초 | 3.72~4.43초 | -21% |
  | `GET /users/me` (`ImageUtil`을 쓰지 않음, 대조군) | 0.25~0.26초 | 0.22~0.24초 | -9% (회차 간 변동 범위) |

  - 바꾼 의존성을 쓰는 엔드포인트만 줄었고, 쓰지 않는 `/users/me`는 그대로다.
  - 회차 간 변동이 크다(예: weekly-scores P95 후 1.04초와 1.64초). 그래서 한 숫자 대신 범위로 적는다.
  - 고친 뒤에도 P50이 0.7초 안팎으로 `/users/me`(0.07초)보다 10배 느리다. 같은 방식으로 재면 `OpenAIClient()` 생성이 1회 89.5ms라 다음 후보다 (고치기 전 추정).
- **커밋:** `fee9a0e`

### 2-9. 검색 API가 다른 사용자의 태그까지 전부 가져왔다

- **증상:** 엔드포인트별 측정에서 검색만 P95 3.8~4.1초로, 다른 조회 API(1.0~1.3초)보다 3배 이상 느렸다.
- **측정으로 원인 찾기:** 원투코딩 P1-D7 순서대로 `ANALYZE` 후 `EXPLAIN (ANALYZE, BUFFERS)`를 먼저 봤다(합성 데이터, 대상 사용자 리포트 365개, 키워드 `산책`).

  | 구간 | 시간 |
  |---|---|
  | SQL 1: 모든 사용자의 Tags에서 키워드 검색 (Seq Scan, 7,692행 반환) | DB 실행 10.8ms |
  | SQL 2: 리포트 조회 (`IN`에 요약 ID 7,692개 + 사용자·limit = 파라미터 7,694개) | DB 실행 9.7ms |
  | SQL 3·4: 요약·태그 함께 불러오기 | 3.7ms |
  | 메서드 전체 (요청 1건) | 237~305ms |

  DB 실행은 약 25ms뿐이었다. `cProfile`로 보면 나머지는 Tags 7,692행을 ORM 객체로 만드는 시간(약 160ms)과 행 전송·거대한 파라미터 왕복이었다. 이 작업은 이벤트 루프에서 CPU를 쓰므로 동시 10요청이면 차례로 밀려 P95가 4초까지 커진다.
- **원인:** 태그 조회에 사용자 조건이 없었다. 키워드에 맞는 **모든 사용자**의 태그를 파이썬으로 가져와 ID를 모은 뒤, 마지막 리포트 쿼리에서야 소유자로 걸렀다.
- **해결:** 태그 조건을 서브쿼리(`Report.report_summary_id IN (SELECT report_summary_id FROM tags WHERE ...)`)로 바꿔 DB 안에서 처리한다. 소유자 조건(`owned_by`)과 함께 한 쿼리로 실행되어 PostgreSQL이 Hash Semi Join으로 푼다. 결과와 정렬은 그대로다.
- **인덱스는 넣지 않았다:** 고친 뒤 남은 DB 시간은 약 19ms다. `tags`에 GIN 인덱스(`jsonb_path_ops`)를 트랜잭션 안에서 만들어 보고 롤백했는데, tags 스캔이 9.3ms → 4.1ms로 효과가 작았다. 합성 데이터는 키워드가 8개뿐이라 한 키워드가 전체의 25%에 걸려 인덱스의 이점이 작다. 실제 데이터의 키워드 분포를 본 뒤 다시 판단한다.
- **고치기 전 실패:** "다른 사용자 리포트 30개가 있어도 검색 쿼리 크기가 커지지 않는다" 테스트가 SQL별 파라미터 수 `[1, 33, 1, 1]`로 실패(33 = 요약 ID 31개 + 사용자 + limit). 키워드 여러 개·최신순 결과 테스트는 고치기 전후 모두 통과(회귀 방지).
- **결과:** 부록 A의 2-7 조건에서 고치기 전·후를 각 2회 쟀다. 변화는 2회 평균끼리 비교.

  | 엔드포인트 | P95 전 | P95 후 | 변화 |
  |---|---|---|---|
  | `POST /report/search` | 3.77~4.08초 | 1.07~1.11초 | -72% |
  | `POST /report/search` P50 | 3.29~3.30초 | 0.73~0.76초 | -77% |
  | 다른 조회 API 5개 (대조군) | 0.93~1.25초 | 0.92~1.33초 | 회차 간 변동 범위 |

  - 바꾼 검색만 줄었고, 나머지는 그대로다.
  - 검색도 이제 다른 조회 API와 같은 수준(P50 0.7초대)이다. 남은 공통 비용은 2-8의 다음 후보(`OpenAIClient()` 생성)와 T13(인덱스)에서 본다.
  - 2-8 측정 때 보였던 검색 요청의 클라이언트 연결 오류(`h11 LocalProtocolError`)는 이번 4회에서 0건이었다.
- **커밋:** `eaaa810`

## 3. 검증 방식

- **고치기 전에 실패하는 테스트를 먼저 썼다.** 버그가 실제로 재현되는 것을 본 뒤 고쳤다. 각 항목의 "고치기 전 실패"가 그 기록이다.
- **실제 외부 서비스 없이 돌아간다.** LLM, Supabase Storage는 가짜로 바꾸고, 별도 테스트 DB(`memind_test`)를 쓴다. OpenAI 키와 비공개 프롬프트 파일이 없어도 79개가 통과한다.
- **커밋할 파일만 꺼낸 깨끗한 복사본과 GitHub Actions에서도 돌렸다.** 로컬에만 있는 파일에 기대는 테스트가 없음을 확인했다.
- **동시성은 실제로 겹치게 만들었다.** 가짜 LLM 단계에서 두 요청이 서로를 기다리게 해, 둘 다 사전 확인을 통과한 상태를 재현했다.
- **측정은 같은 조건으로 전후를 쟀다.** 개선이 없는 구간은 개선이 없다고 기록했다(엔진 공유 이후의 조회 성능).

테스트 실행 방법은 README의 "테스트 실행하기"에 있다.

## 4. 남은 과제

- **자동 배포는 아직 확인하지 않았다.** 배포 job에 필요한 `FLY_API_TOKEN`이 저장소에 등록되어 있지 않아, 테스트를 통과한 뒤 실제로 배포되는지는 검증하지 못했다.
- **관리자는 브랜치 보호를 우회할 수 있다.** 관리자에게도 검사를 강제하는 설정은 켜지 않았다.
- **Fly 헬스체크와 Blue/Green 전환은 실제 배포로 확인하지 않았다.** 설정 문법(`fly config validate`)만 확인했다. 자동 정지 머신(`auto_stop_machines`)과 함께 쓸 때 문제 사례가 보고되어 있어, 첫 배포 뒤 `fly status`로 확인해야 한다.
- **DB가 끊기면 운영 머신도 비정상으로 표시된다.** `/health`가 DB까지 확인하기 때문이다.
- **운영 배포 전에 할 일이 있다.**
  - 앱이 일부 경로에 토큰을 보내지 않아, 인증을 붙인 이 브랜치를 그대로 배포하면 해당 기능이 401이 된다. 앱 수정과 배포 날짜를 맞춰야 한다.
  - 운영 DB에 같은 대화의 중복 리포트가 없는지 확인한 뒤, 마이그레이션을 직접 실행해야 한다(배포 과정에 마이그레이션 자동 실행이 없다).
- **채팅은 여전히 LLM 응답 동안 DB 연결을 쥔다.** 리포트 생성만 고쳤다.
- **동시 요청이 사전 확인을 함께 통과하면 LLM 비용은 두 번 든다.** 한쪽은 400·409로 끝나지만 LLM은 이미 호출됐다.
- **SQL 로그(`echo=True`)를 아직 끄지 않았다.** SQL 파라미터(일기 원문 포함)가 SQLAlchemy 자체 핸들러와 JSON 로그로 두 번 남는다. `echo`는 하위 로거 레벨을 직접 INFO로 설정해 로거 레벨 조정으로는 막히지 않는다. 엔진의 `echo` 끄기와 `hide_parameters=True`가 필요하다. 응답시간 측정 중에도 SQL 로그가 39,840줄 남았다.
- **조회 API가 요청마다 OpenAI 클라이언트를 만든다** (`OpenAIClient()` 1회 89.5ms). Supabase 클라이언트(2-8)와 같은 방식으로 공유하고 재측정해야 한다.
- **검색의 태그 조건에 인덱스가 없다.** 합성 데이터에서는 효과가 작아 넣지 않았다(2-9). 실제 키워드 분포에서 선택도가 높다면 GIN 인덱스를 다시 검토한다.
- **숫자가 아닌 `cursor`를 보내면 400이 아니라 500이 난다** (`app/repository/report.py`의 `int()` 변환).
- **부하 측정에서 검색 요청 13건이 클라이언트 연결 오류로 끝났다(2-8).** 서버 로그에는 300건 모두 200으로 남았고 uvicorn이 `h11 LocalProtocolError`를 남겼다. 검색을 고친 뒤 측정 4회(고치기 전 코드 2회 포함)에서는 재현되지 않았고, 원인은 확인하지 못했다.

---

## 부록 A. 측정 조건과 재현 방법

### 조회 API 부하 측정 (2-2)

| 항목 | 값 |
|---|---|
| 요청 | `GET /report/weekly-scores?target_date=2026-11-30` (LLM을 호출하지 않는 조회) |
| 요청 수 / 동시성 | 400 / 20 (준비 요청 20회는 결과에서 제외) |
| 데이터 | 합성 사용자 1명, 리포트 7건 |
| 서버 | 호스트에서 `uvicorn app.main:app --port 8001`, 워커 1개, `--reload` 없음 |
| DB | Docker PostgreSQL 15.4, `max_connections=100` |
| 장비 | Intel Core i7-7820HQ 2.9GHz (8 논리 코어), macOS 13.7.8 |
| 버전 | Python 3.11.5, FastAPI 0.103.2, SQLAlchemy 2.0.28, uvicorn 0.23.2 |
| DB 연결 수 | 부하 중 0.1초마다 `pg_stat_activity`를 조회한 최댓값 (측정용 연결 제외) |

```bash
# 1) DB 컨테이너
docker-compose up -d

# 2) 측정 대상 서버 (프롬프트 파일 필요, SUPABASE_KEY는 형식 검증만 통과하면 됨)
SUPABASE_DATABASE_HOST=localhost SUPABASE_KEY=bench.dummy.key \
  poetry run uvicorn app.main:app --port 8001 > /dev/null 2>&1 &

# 3) 합성 사용자와 토큰 (토큰은 환경변수로만 전달하고 화면·파일에 남기지 않음)
export BENCH_TOKEN=$(SUPABASE_DATABASE_HOST=localhost poetry run python scripts/bench_seed.py)

# 4) 측정 (인자는 결과 줄에 붙는 이름)
export BENCH_DB_DSN=postgresql://dev:dev1234@localhost:5432/dev
poetry run python scripts/bench.py after
```

### 엔드포인트별 응답시간 기준선 (2-7)

| 항목 | 값 |
|---|---|
| 요청 | LLM을 호출하지 않는 조회 7개: `/users/me`, `/chat/monthly-conversations`, `/report/detail/{id}`, `/report/{id}`, `/report/search`, `/report/monthly-reports`, `/report/weekly-scores` |
| 요청 수 / 동시성 | 엔드포인트마다 300 / 10, 엔드포인트별로 차례로. 준비 요청 10회는 요청 ID 접두사(`warmup-`)로 구분해 제외 |
| 데이터 | 부하 측정 전용 DB `memind_load`: 사용자 501명, 메시지 425,110건, 리포트 30,365건. 측정 사용자는 365일치 |
| 응답시간 | 서버 요청 로그의 `duration_ms` (미들웨어 안쪽에서 잰 앱 처리 시간, 네트워크 제외) |
| 서버 | 호스트에서 `uvicorn app.main:app --port 8001`, 워커 1개. `echo=True` 상태 그대로 |
| 외부 서비스 | `SUPABASE_URL`·`SUPABASE_KEY`는 형식만 맞춘 합성 값 (합성 데이터에 이미지가 없어 Storage 호출 없음), `SENTRY_DSN` 비움 |
| 장비·버전 | 위 측정과 같음 |

```bash
# 1) 부하 측정 전용 DB와 스키마
docker-compose exec memind-postgres psql -U dev -c "CREATE DATABASE memind_load;"
SUPABASE_DATABASE_HOST=localhost SUPABASE_DATABASE_NAME=memind_load poetry run alembic upgrade head

# 2) 합성 데이터와 토큰 (토큰은 환경변수로만 전달)
export LOAD_TOKEN=$(SUPABASE_DATABASE_HOST=localhost SUPABASE_DATABASE_NAME=memind_load \
  poetry run python scripts/load_seed.py)

# 3) 측정 대상 서버 (로그를 파일로)
SUPABASE_DATABASE_HOST=localhost SUPABASE_DATABASE_NAME=memind_load SENTRY_DSN= \
  SUPABASE_URL=http://supabase.invalid SUPABASE_KEY=synthetic.load-test.key \
  poetry run uvicorn app.main:app --port 8001 > server.log 2>&1 &

# 4) 요청 보내기와 집계
poetry run python scripts/load_requests.py
poetry run python scripts/analyze_latency.py server.log --request-id-prefix load-
```

Supabase 클라이언트 공유 전후 비교(2-8)도 같은 조건이다. 전은 `9527c6b`, 후는 `fee9a0e`의 코드로 같은 DB에서 각 2회 실행했다. 회차마다 토큰만 새로 받고 데이터는 다시 만들지 않았다.

### 리포트 생성 트랜잭션 측정 (2-3)

| 항목 | 값 |
|---|---|
| 요청 | `POST /report/create-daily` 1건 |
| DB | 테스트 DB `memind_test` |
| LLM | 가짜 추출기 3개가 호출마다 0.5·1·3초씩 기다림 (실제 OpenAI 응답 시간이 아님) |
| 재는 방법 | SQLAlchemy 엔진의 `begin`·`commit`·`rollback` 이벤트로 트랜잭션마다 시작부터 끝까지 기록 |
| 전후 비교 | 고치기 전 커밋(`c71dcf9`)을 `git worktree`로 별도 폴더에 꺼내 같은 측정을 실행 |
| 반복 | 코드마다 3회, 중앙값과 범위 |

```bash
# 다른 pytest와 동시에 실행하지 않는다 (같은 테스트 DB를 지우고 다시 만든다)
poetry run python scripts/measure_tx.py
```

## 부록 B. 측정 원본 출력

### 조회 API 부하 측정

```text
# 전 (b9655bc)
before: n=400 c=20 p50=3706ms p95=4982ms max=5271ms errors=0 rps=5 db_conn_peak=68
before: n=400 c=20 p50=3582ms p95=4546ms max=4780ms errors=0 rps=6 db_conn_peak=66
before: n=400 c=20 p50=3742ms p95=4994ms max=6231ms errors=0 rps=5 db_conn_peak=66

# 엔진 공유 직후 (c71dcf9)
after: n=400 c=20 p50=2617ms p95=4213ms max=5710ms errors=0 rps=7 db_conn_peak=11
after: n=400 c=20 p50=2498ms p95=3782ms max=4438ms errors=0 rps=8 db_conn_peak=13
after: n=400 c=20 p50=2467ms p95=3875ms max=4525ms errors=0 rps=8 db_conn_peak=8

# 모든 변경 적용 후 (2243e63)
final: n=400 c=20 p50=2417ms p95=3673ms max=4120ms errors=0 rps=8 db_conn_peak=15
final: n=400 c=20 p50=2376ms p95=3678ms max=4225ms errors=0 rps=8 db_conn_peak=11
final: n=400 c=20 p50=2355ms p95=3838ms max=4333ms errors=0 rps=8 db_conn_peak=9
```

| 시점 | 전 | 엔진 공유 직후 | 모든 변경 후 |
|---|---|---|---|
| 서버 기동 직후 연결 | 1 | 0 | 0 |
| 부하 중 최댓값 | 66~68 | 8~13 | 9~15 |
| 측정 직후 (요청 없음) | 22 | 5 | 5 |
| 서버 종료 후 | 0 | 0 | 0 |

엔진 공유 이후의 변경(트랜잭션, 유니크 제약)은 이 조회 경로를 바꾸지 않았다. 마지막 측정이 조금 낮지만 회차 간 변동(p95 약 10%) 안이라 개선으로 보지 않는다.

### 리포트 생성 최장 트랜잭션

```text
최장 트랜잭션 (초, 3회 중앙값 [최소~최대])  ※ 짧을수록 좋음
  LLM 지연                  구현 전                  구현 후
    0.5s     1.525 [1.522~1.525]     0.031 [0.026~0.035]
    1.0s     3.020 [3.020~3.048]     0.031 [0.020~0.033]
    3.0s     9.019 [9.016~9.020]     0.032 [0.031~0.049]
```

요청 1건의 트랜잭션 수는 6개에서 2개(읽기 1, 쓰기 1)로 줄었다.

### 엔드포인트별 응답시간 기준선

```text
endpoint                                       count      p50      p95       p99     mean   5xx%
------------------------------------------------------------------------------------------------
POST /report/search                              300   3739.6   4900.0   5392.1    3728.2    0.0
GET /report/{report_id}                          300   1200.5   1896.5   2045.6    1253.6    0.0
GET /report/detail/{conversation_id}             300   1218.9   1788.5   2025.9    1272.9    0.0
GET /report/monthly-reports                      300   1075.7   1755.7   1821.7    1134.0    0.0
GET /report/weekly-scores                        300   1064.0   1724.1   1950.2    1121.3    0.0
GET /chat/monthly-conversations                  300   1075.1   1647.0   1871.0    1125.1    0.0
GET /users/me                                    300     64.6    176.4    451.0      82.9    0.0
단위 ms. * 요청 100건 미만이라 P99는 참고용
```

`ImageUtil()` 생성 시간 (같은 합성 설정, 50회 평균): 50.1 ms

### Supabase 클라이언트 공유 전후 (2-8)

```text
# 전 1회 (9527c6b)
endpoint                                       count      p50      p95       p99     mean   5xx%
POST /report/search                              300   3869.3   4887.9   5662.1    3793.5    0.0
GET /report/detail/{conversation_id}             300   1275.7   2058.6   2485.6    1340.6    0.0
GET /report/{report_id}                          300   1273.6   2001.5   2132.8    1354.9    0.0
GET /report/weekly-scores                        300   1170.8   1901.4   2380.4    1233.7    0.0
GET /chat/monthly-conversations                  300   1197.8   1852.5   2082.5    1268.6    0.0
GET /report/monthly-reports                      300   1165.1   1844.9   2036.2    1244.4    0.0
GET /users/me                                    300     71.9    251.9    416.1     105.6    0.0

# 전 2회
endpoint                                       count      p50      p95       p99     mean   5xx%
POST /report/search                              297   4266.4   5443.6   6620.9    4278.9    0.0
GET /report/{report_id}                          300   1345.1   2165.1   2934.7    1439.5    0.0
GET /report/weekly-scores                        300   1141.5   1975.0   2225.7    1223.2    0.0
GET /report/detail/{conversation_id}             300   1209.9   1897.4   2090.4    1285.9    0.0
GET /report/monthly-reports                      300   1162.3   1889.0   2212.4    1250.9    0.0
GET /chat/monthly-conversations                  300   1094.0   1729.2   1972.3    1175.7    0.0
GET /users/me                                    300    105.3    257.4    338.0     117.6    0.0

# 후 1회 (fee9a0e)
endpoint                                       count      p50      p95       p99     mean   5xx%
POST /report/search                              300   4090.6   4432.6   5390.0    4090.0    0.0
GET /report/weekly-scores                        300    763.9   1640.6   2212.1     848.9    0.0
GET /report/{report_id}                          300    871.2   1502.3   1748.6     932.6    0.0
GET /report/detail/{conversation_id}             300    864.4   1467.9   1728.3     913.8    0.0
GET /chat/monthly-conversations                  300    709.3   1295.7   1599.5     761.4    0.0
GET /report/monthly-reports                      300    755.0   1260.5   1551.9     793.6    0.0
GET /users/me                                    300     76.8    243.3    376.3     102.7    0.0

# 후 2회
endpoint                                       count      p50      p95       p99     mean   5xx%
POST /report/search                              300   3263.1   3720.3   4421.9    3267.1    0.0
GET /report/detail/{conversation_id}             300    783.8   1288.6   1759.0     831.3    0.0
GET /report/{report_id}                          300    789.0   1252.1   1493.7     829.3    0.0
GET /report/monthly-reports                      300    666.7   1082.8   1486.2     702.0    0.0
GET /report/weekly-scores                        300    685.7   1036.2   1194.7     699.9    0.0
GET /chat/monthly-conversations                  300    700.7   1010.0   1317.8     719.7    0.0
GET /users/me                                    300     63.5    218.3    303.7      92.4    0.0
단위 ms
```

`OpenAIClient()` 생성 시간 (20회 평균): 89.5 ms. `KeywordExtractor()` 등 추출기 생성은 1ms 안팎

### 검색 쿼리 개선 전후 (2-9)

```text
# 전 1회 (5980d98)
endpoint                                       count      p50      p95       p99     mean   5xx%
POST /report/search                              300   3292.8   4075.7   4596.5    3300.8    0.0
GET /report/{report_id}                          300    803.8   1254.4   1353.7     851.2    0.0
GET /report/detail/{conversation_id}             300    793.4   1243.1   1579.7     833.2    0.0
GET /report/monthly-reports                      300    718.4   1032.2   1140.7     716.1    0.0
GET /report/weekly-scores                        300    720.4   1018.6   1097.0     730.3    0.0
GET /chat/monthly-conversations                  300    727.2    961.1   1085.3     740.4    0.0
GET /users/me                                    300     58.9    163.5    325.7      75.1    0.0

# 전 2회
endpoint                                       count      p50      p95       p99     mean   5xx%
POST /report/search                              300   3301.9   3766.6   4202.7    3302.3    0.0
GET /report/detail/{conversation_id}             300    782.5   1130.7   1293.4     801.5    0.0
GET /report/{report_id}                          300    785.5   1085.8   1306.2     801.8    0.0
GET /report/monthly-reports                      300    693.2   1032.5   1126.5     702.5    0.0
GET /chat/monthly-conversations                  300    706.8    951.0   1101.7     710.1    0.0
GET /report/weekly-scores                        300    707.6    930.1   1045.1     700.2    0.0
GET /users/me                                    300     55.5    165.5    295.4      70.8    0.0

# 후 1회 (5980d98 + 검색 쿼리 변경)
endpoint                                       count      p50      p95       p99     mean   5xx%
GET /report/detail/{conversation_id}             300    768.3   1328.2   1456.0     812.3    0.0
GET /report/{report_id}                          300    785.9   1163.3   1276.4     810.5    0.0
POST /report/search                              300    730.1   1074.5   1212.8     752.0    0.0
GET /report/monthly-reports                      300    703.3   1060.8   1212.4     719.2    0.0
GET /report/weekly-scores                        300    686.7   1003.6   1108.5     699.6    0.0
GET /chat/monthly-conversations                  300    695.5    970.9   1093.4     701.7    0.0
GET /users/me                                    300     57.0    165.3    266.2      71.3    0.0

# 후 2회
endpoint                                       count      p50      p95       p99     mean   5xx%
GET /report/{report_id}                          300    793.6   1282.5   1454.1     854.5    0.0
GET /report/detail/{conversation_id}             300    803.4   1217.1   1455.6     827.7    0.0
POST /report/search                              300    755.9   1106.5   1243.7     765.8    0.0
GET /report/monthly-reports                      300    724.2   1022.6   1106.1     738.5    0.0
GET /report/weekly-scores                        300    701.6    984.3   1113.1     714.2    0.0
GET /chat/monthly-conversations                  300    704.6    918.8   1142.5     713.0    0.0
GET /users/me                                    300     52.7    154.6    277.2      63.5    0.0
단위 ms
```

요청 1건 검색 메서드 시간 (준비 1회 후 5회, ms): 전 237·305·297·244·281 (DB 왕복 73~118) → 후 29·30·29·28·46 (DB 왕복 25~41)

실행계획 (대상 사용자, 키워드 `산책`, 고친 뒤 쿼리를 같은 모양의 SQL로 재현):

```text
# 인덱스 없음
->  Hash Semi Join  (actual time=11.978..48.879 rows=85)
      ->  Seq Scan on tags  (actual time=0.007..9.298 rows=7692)
Execution Time: 49.008 ms   (첫 실행, 캐시 영향. 같은 쿼리 ORM 실행 기준 19.2 ms)

# GIN (tags jsonb_path_ops) 추가 후, 롤백함
->  Hash Semi Join  (actual time=5.464..8.513 rows=85)
      ->  Bitmap Heap Scan on tags  (actual time=0.640..4.137 rows=7692)
            ->  Bitmap Index Scan on tmp_tags_gin  (rows=7692)
Execution Time: 8.575 ms
```
