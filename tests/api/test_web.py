"""The web app is served by the API and never shadows an API route (record 015)."""

from typing import Any

Api = Any


async def test_the_app_is_served_at_the_root(api: Api) -> None:
    response = await api.client.get("/")
    assert response.status_code == 200 and "<title>tamra" in response.text
    assert (await api.client.get("/app.js")).status_code == 200


async def test_api_routes_win_over_static_paths(api: Api) -> None:
    assert (await api.client.get("/healthz")).json()["status"] == "ok"
    assert (await api.client.get("/api/v1/documents")).status_code == 200
