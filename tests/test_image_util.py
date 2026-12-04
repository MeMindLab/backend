from types import SimpleNamespace

import app.utils.image as image_module
from app.utils.image import ImageUtil


def test_supabase_client_is_created_once(monkeypatch):
    created = []

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(image_module, "AsyncClient", FakeAsyncClient)
    # 다른 테스트에서 만든 클라이언트와 겹치지 않도록 이 테스트만의 합성 설정을 쓴다.
    config = SimpleNamespace(
        SUPABASE_URL="http://supabase.invalid",
        SUPABASE_KEY="synthetic.created-once.key",
    )

    # FastAPI는 요청마다 ImageUtil을 새로 만든다. 요청 2번을 흉내 낸다.
    first = ImageUtil(config)
    second = ImageUtil(config)

    assert len(created) == 1
    assert first.supabase_client is second.supabase_client
