# 성능 측정 기록

리팩토링 전후를 같은 명령·같은 데이터·같은 환경으로 측정한 결과를 적는다.
관측한 값만 기록하고, 실행하지 않은 칸은 `측정 미실행`으로 둔다.

## 무엇을 재나

- 지표 이름: **weekly-scores p95** (`GET /report/weekly-scores`의 응답 시간과 부하 중 DB 연결 수)
- 이 경로는 LLM을 호출하지 않는다. 리포트 생성이나 LLM 성능을 나타내는 값이 아니다.
- 다만 `ReportService` 의존성을 조립하는 과정에서 요청마다 추출기 3개, `OpenAIClient`, Supabase 클라이언트가 만들어지고 프롬프트 YAML이 읽힌다. 측정값에는 이 조립 비용이 포함된다.

## 측정 조건 (전후 공통)

| 항목 | 값 |
|---|---|
| 요청 | `GET /report/weekly-scores?target_date=2026-11-30` |
| 요청 수 / 동시성 | 400 / 20 (측정 전 준비 요청 20회는 결과에서 제외) |
| 데이터 | 합성 사용자 1명, 2026-11-24~11-30 리포트 7건 (응답에 7행) |
| 서버 | 호스트에서 `uvicorn app.main:app --port 8001`, 워커 1개, `--reload` 없음, 표준 출력은 `/dev/null` |
| DB | Docker의 PostgreSQL 15.4 (`localhost:5432`, DB `dev`), `max_connections=100` |
| 장비 | Intel Core i7-7820HQ 2.9GHz (8 논리 코어), macOS 13.7.8 |
| 버전 | Python 3.11.5, FastAPI 0.103.2, SQLAlchemy 2.0.28, uvicorn 0.23.2 |
| 부하 도구 | `scripts/bench.py` (같은 장비에서 httpx로 동시 요청) |
| DB 연결 수 | 부하 중 0.1초마다 `pg_stat_activity`를 조회한 값의 최댓값. 측정용 연결 자신은 제외 |

## 다시 실행하는 방법

프로젝트 루트에서 실행한다. 토큰은 환경변수로만 전달하고 화면·파일·커밋에 남기지 않는다.

```bash
# 1) DB 컨테이너 (스키마가 없으면 make migration_init)
docker-compose up -d

# 2) 측정 대상 서버. 프롬프트 파일(app/prompt/*.yaml)이 있어야 한다.
#    SUPABASE_KEY는 형식 검증만 통과하면 된다(더미 .env의 값은 "Invalid API key"로 500이 난다).
SUPABASE_DATABASE_HOST=localhost SUPABASE_KEY=bench.dummy.key \
  poetry run uvicorn app.main:app --port 8001 > /dev/null 2>&1 &

# 3) 합성 사용자 시드 + 토큰 (이미 있으면 토큰만 새로 발급)
export BENCH_TOKEN=$(SUPABASE_DATABASE_HOST=localhost poetry run python scripts/bench_seed.py)

# 4) 측정 (라벨만 before / after로 바꾼다)
export BENCH_DB_DSN=postgresql://dev:dev1234@localhost:5432/dev
poetry run python scripts/bench.py before
```

## 결과

### before — 2026-12-02, 커밋 b9655bc (리팩토링 전 엔진 구조)

3회 연속 실행한 출력 그대로다.

```text
before: n=400 c=20 p50=3706ms p95=4982ms max=5271ms errors=0 rps=5 db_conn_peak=68
before: n=400 c=20 p50=3582ms p95=4546ms max=4780ms errors=0 rps=6 db_conn_peak=66
before: n=400 c=20 p50=3742ms p95=4994ms max=6231ms errors=0 rps=5 db_conn_peak=66
```

| 시점 | DB 연결 수 |
|---|---|
| 측정 전 (서버 기동 후 요청 1~2건 처리한 상태) | 1 |
| 부하 중 최댓값 | 66~68 |
| 3회 측정 직후, 요청이 없는 상태 | 22 |
| 서버 종료 후 | 0 |

### after — 2026-12-02, T4 변경 적용 (엔진을 앱당 1개로 공유)

3회 연속 실행한 출력 그대로다. `echo=True`는 before와 같게 유지했으므로 달라진 것은 엔진 공유뿐이다.

```text
after: n=400 c=20 p50=2617ms p95=4213ms max=5710ms errors=0 rps=7 db_conn_peak=11
after: n=400 c=20 p50=2498ms p95=3782ms max=4438ms errors=0 rps=8 db_conn_peak=13
after: n=400 c=20 p50=2467ms p95=3875ms max=4525ms errors=0 rps=8 db_conn_peak=8
```

| 시점 | DB 연결 수 |
|---|---|
| 측정 전 (서버 기동 직후) | 0 |
| 부하 중 최댓값 | 8~13 |
| 3회 측정 직후, 요청이 없는 상태 | 5 |
| 서버 종료 후 | 0 |

### 전후 비교

| 지표 | before (3회 범위) | after (3회 범위) | 비고 |
|---|---|---|---|
| p50 | 3582~3742ms | 2467~2617ms | 약 30% 감소 |
| p95 | 4546~4994ms | 3782~4213ms | 약 15~20% 감소 |
| 오류 수 | 0 / 400 | 0 / 400 | |
| 초당 처리 | 5~6 | 7~8 | |
| 부하 중 DB 연결 수 최댓값 | 66~68 | 8~13 | 동시 요청은 20개. 풀 상한은 15 |
| 부하 종료 후 남은 DB 연결 수 | 22 | 5 | 5는 풀의 상시 연결 수(`pool_size` 기본값) |

## before 결과 해석

- **기준선은 비교에 쓸 만큼 안정적이다.** 3회 실행에서 p50은 약 4%, p95는 약 10% 범위 안에서 움직였다.
- **동시 요청 20개에 DB 연결이 66~68개까지 열렸다.** 요청마다 엔진(커넥션 풀)을 새로 만들고 닫지 않기 때문에, 요청이 끝난 뒤에도 연결이 바로 반환되지 않는다. `max_connections`가 100이므로 동시성을 조금만 올리면 연결 한도에 닿을 수 있다(이번 조건에서는 오류 0건).
- **부하가 끝나도 연결 22개가 남았다.** 서버 프로세스를 종료해야 0이 됐다.
- **응답 시간이 수 초인 원인은 DB 연결만이 아닐 수 있다.** 동시 20에서 초당 5~6건이면 요청 1건당 약 180ms를 순차로 쓰는 셈이다. 요청마다 추출기·OpenAI·Supabase 클라이언트 생성, 프롬프트 YAML 읽기, `echo=True` SQL 로그 출력이 함께 일어난다. 어느 것이 얼마를 차지하는지는 이번에 나눠 재지 않았다.

## after 결과 해석

- **DB 연결 수가 풀 상한 안으로 들어왔다.** 같은 부하에서 최댓값이 66~68에서 8~13으로 줄었다. 요청이 늘어도 풀 상한(15)을 넘지 않는다.
- **부하가 끝난 뒤 남는 연결은 풀의 상시 연결 5개다.** 서버를 종료하면 0이 된다(`lifespan`의 `dispose`).
- **응답 시간도 줄었지만 여전히 수 초다.** p50이 약 3.6초에서 2.5초가 됐다. 남은 시간은 요청마다 일어나는 의존성 조립(추출기·OpenAI·Supabase 클라이언트 생성, 프롬프트 YAML 읽기)과 `echo=True` 로그 출력으로 추정하지만 나눠 재지 않았다.
- **이 측정은 LLM을 호출하는 경로를 포함하지 않는다.** 채팅과 리포트 생성은 LLM 응답을 기다리는 동안 풀의 연결 1개를 쥐고 있음을 따로 확인했다(`docs/troubleshooting/T4.md`). 동시 LLM 요청이 풀 상한에 닿으면 다른 요청이 대기한다.

## 측정 때 주의

- 같은 장비, 같은 명령, 같은 합성 데이터로 잰다. 장비나 조건이 달라지면 before도 다시 잰다.
- 수치가 나빠지거나 변화가 없으면 그대로 "개선 없음"으로 적는다.
- 1회 측정마다 값이 움직인다(p95는 약 10%). 범위로 적고 한 번의 최솟값만 골라 쓰지 않는다.
