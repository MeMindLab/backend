from contextvars import ContextVar

# 지금 처리 중인 요청의 ID. 요청 로깅 미들웨어가 요청마다 넣고, 로그 레코드가 읽는다.
# contextvars는 요청마다 값이 분리되고 await나 스레드풀로 넘어가도 유지된다.
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
