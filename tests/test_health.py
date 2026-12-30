import asyncio

import httpx

from aqa_api.main import app


def get_response(path: str) -> httpx.Response:
    async def send_request() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get(path)

    return asyncio.run(send_request())


def test_health_returns_success_response() -> None:
    response = get_response("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_response_schema_is_declared_in_openapi() -> None:
    schema = get_response("/openapi.json").json()

    response_schema = schema["paths"]["/health"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    health_schema = schema["components"]["schemas"][response_schema["$ref"].rsplit("/", 1)[-1]]

    assert health_schema["required"] == ["status"]
    assert health_schema["properties"]["status"]["const"] == "ok"
