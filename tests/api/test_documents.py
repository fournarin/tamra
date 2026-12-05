"""Document and job endpoints — the contract the web client depends on (#13).

Response shapes are pinned by their exact key sets: a renamed field is a broken
client, and nothing else in the suite would notice.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

# The fixture's class lives in conftest.py, which tests cannot import by name.
Api = Any

DOC = "# ข้อบังคับทดสอบ\n\nข้อ 1 นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่า 9 หน่วยกิต\n".encode()
HEADERS = {"Content-Type": "text/markdown", "X-Filename": "test.md"}

DOCUMENT_KEYS = {"id", "title", "filename", "mime", "status", "page_count", "sha256", "created_at"}
JOB_KEYS = {
    "id",
    "document_id",
    "state",
    "stage",
    "progress",
    "attempt",
    "error_kind",
    "error_detail",
}


async def test_upload_creates_a_document_and_enqueues_its_job(api: Api) -> None:
    response = await api.client.post("/api/v1/documents", content=DOC, headers=HEADERS)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"document", "job", "created"}
    assert set(body["document"]) == DOCUMENT_KEYS
    assert set(body["job"]) == JOB_KEYS
    assert body["created"] is True
    assert body["document"]["status"] == "pending"
    assert [str(j) for j in api.enqueued.jobs] == [body["job"]["id"]]


async def test_identical_reupload_returns_the_existing_document(api: Api) -> None:
    first = (await api.client.post("/api/v1/documents", content=DOC, headers=HEADERS)).json()
    second = await api.client.post("/api/v1/documents", content=DOC, headers=HEADERS)

    assert second.status_code == 200
    assert second.json()["document"]["id"] == first["document"]["id"]
    assert second.json()["created"] is False
    assert len(api.enqueued.jobs) == 1


async def test_an_unsupported_type_is_refused_before_the_body_is_read(api: Api) -> None:
    read = False

    async def body() -> AsyncIterator[bytes]:
        nonlocal read
        read = True
        yield b"\x89PNG"

    response = await api.client.post(
        "/api/v1/documents",
        content=body(),
        headers={"Content-Type": "image/png", "X-Filename": "x.png"},
    )
    assert response.status_code == 415
    assert read is False
    assert api.enqueued.jobs == []


async def test_a_declared_oversize_body_is_refused_before_it_is_read(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(max_upload_bytes=10)
    read = False

    async def body() -> AsyncIterator[bytes]:
        nonlocal read
        read = True
        yield b"x" * 100

    response = await api.client.post(
        "/api/v1/documents",
        content=body(),
        headers={**HEADERS, "Content-Length": "100"},
    )
    assert response.status_code == 413
    assert read is False


async def test_an_undeclared_oversize_body_is_cut_off_at_the_limit(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(max_upload_bytes=10)

    async def body() -> AsyncIterator[bytes]:
        for _ in range(10):
            yield b"x" * 5

    response = await api.client.post("/api/v1/documents", content=body(), headers=HEADERS)
    assert response.status_code == 413


async def test_an_empty_body_is_refused(api: Api) -> None:
    response = await api.client.post("/api/v1/documents", content=b"", headers=HEADERS)
    assert response.status_code == 400


async def test_a_missing_filename_is_refused(api: Api) -> None:
    response = await api.client.post(
        "/api/v1/documents", content=DOC, headers={"Content-Type": "text/markdown"}
    )
    assert response.status_code == 422


async def test_listing_is_paginated_and_carries_status(api: Api) -> None:
    for n in range(3):
        await api.client.post("/api/v1/documents", content=DOC + str(n).encode(), headers=HEADERS)

    page = (await api.client.get("/api/v1/documents?limit=2&offset=0")).json()

    assert set(page) == {"items", "total", "limit", "offset"}
    assert page["total"] == 3 and len(page["items"]) == 2
    assert set(page["items"][0]) == DOCUMENT_KEYS | {"job"}


async def test_the_text_artifact_is_served_once_parsed(api: Api) -> None:
    upload = (await api.client.post("/api/v1/documents", content=DOC, headers=HEADERS)).json()
    document_id = upload["document"]["id"]

    assert (await api.client.get(f"/api/v1/documents/{document_id}/text")).status_code == 409

    await api.ingest(upload["job"]["id"])
    artifact = (await api.client.get(f"/api/v1/documents/{document_id}/text")).json()

    assert set(artifact) == {"document_id", "title", "parser_version", "text", "pages"}
    assert artifact["text"] == DOC.decode().rstrip("\n")
    assert artifact["pages"] == [[0, len(artifact["text"])]]
    assert (await api.client.get(f"/api/v1/documents/{document_id}")).json()["status"] == "ready"


async def test_unknown_ids_are_404(api: Api) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    for path in (
        f"/api/v1/documents/{missing}",
        f"/api/v1/documents/{missing}/text",
        f"/api/v1/jobs/{missing}",
        f"/api/v1/jobs/{missing}/events",
    ):
        assert (await api.client.get(path)).status_code == 404, path


async def test_job_events_stream_progress_and_end_at_a_terminal_state(api: Api) -> None:
    upload = (await api.client.post("/api/v1/documents", content=DOC, headers=HEADERS)).json()
    job_id = upload["job"]["id"]
    await api.ingest(job_id)

    response = await api.client.get(f"/api/v1/jobs/{job_id}/events")

    assert response.headers["content-type"].startswith("text/event-stream")
    events = [
        (
            block.split("\n")[0].removeprefix("event: "),
            json.loads(block.split("\n")[1].removeprefix("data: ")),
        )
        for block in response.text.strip().split("\n\n")
    ]
    assert [name for name, _ in events] == ["progress", "done"]
    assert events[-1][1]["state"] == "ready" and set(events[-1][1]) == JOB_KEYS
    assert (await api.client.get(f"/api/v1/jobs/{job_id}")).json()["progress"] == 100
