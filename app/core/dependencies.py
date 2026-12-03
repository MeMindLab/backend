from fastapi import Request


async def get_db(request: Request):
    # 엔진은 앱이 시작할 때 만든 것을 쓰고, 세션만 요청마다 새로 열고 닫는다.
    async with request.app.state.session_factory() as session:
        yield session
