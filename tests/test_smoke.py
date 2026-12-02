async def test_app_starts(client):
    response = await client.get("/docs")
    assert response.status_code == 200


async def test_authenticated_api_reads_test_db(client, user_a):
    # /docs는 DB를 거치지 않는다. 인증 + 테스트 DB 연결까지 확인하는 테스트를 하나 더 둔다.
    _, _, headers = user_a
    response = await client.get("/report/weekly-scores", headers=headers)
    assert response.status_code == 200
