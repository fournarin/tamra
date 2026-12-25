"""The ask endpoint, end to end through both gates (#15–#18).

The generator is scripted, so each test states exactly what the model said and
asserts what the user is allowed to see. Abstentions outnumber answers here on
purpose — CONTRIBUTING.md: test the refusal path at least as hard as the answer path.
"""

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from tamra.db.models import Message, MessageCitation
from tamra.generation import GeneratorError
from tamra.generation.providers import FakeGenerator

Api = Any

REGULATION = (
    "# ข้อบังคับมหาวิทยาลัยทดสอบ\n\n## หมวด 1 การลงทะเบียน\n\n"
    "ข้อ 8 นักศึกษาต้องลงทะเบียนเรียนไม่น้อยกว่า 9 หน่วยกิต\n\n"
    "ข้อ 9 ลงทะเบียนล่าช้าต้องชำระค่าปรับวันละ 50 บาท\n"
).encode()

MESSAGE_KEYS = {"id", "role", "content", "outcome", "retrieval_report", "citations", "created_at"}
CITATION_KEYS = {
    "marker",
    "document_id",
    "document_title",
    "chunk_id",
    "page_from",
    "page_to",
    "char_start",
    "char_end",
}


async def _chat(api: Api) -> str:
    response = await api.client.post("/api/v1/chat/sessions", json={})
    assert response.status_code == 201
    return str(response.json()["id"])


async def _ask(api: Api, chat: str, question: str = "ต้องลงทะเบียนกี่หน่วยกิต") -> dict:  # type: ignore[type-arg]
    response = await api.client.post(
        f"/api/v1/chat/sessions/{chat}/ask", json={"question": question}
    )
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _events(text: str) -> list[tuple[str, Any]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        out.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return out


async def test_a_cited_answer_is_returned_with_resolved_citations(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    """#18's integration walk: upload → ingest → ask → cited answer."""
    configure(relevance_floor=-1)
    uploaded = await api.upload(REGULATION)
    api.generator = FakeGenerator(["ต้องลงทะเบียนไม่น้อยกว่า 9 ", "หน่วยกิต [1]"])
    chat = await _chat(api)

    body = await _ask(api, chat)

    assert set(body) == {"session_id", "question", "answer"}
    answer = body["answer"]
    assert set(answer) == MESSAGE_KEYS
    assert answer["outcome"] == "answered"
    assert answer["content"] == "ต้องลงทะเบียนไม่น้อยกว่า 9 หน่วยกิต [1]"
    [citation] = answer["citations"]
    assert set(citation) == CITATION_KEYS
    assert citation["document_id"] == uploaded["document"]["id"]
    text = (await api.client.get(f"/api/v1/documents/{citation['document_id']}/text")).json()[
        "text"
    ]
    # The span resolves to exactly the text the model was shown as passage [1].
    cited = text[citation["char_start"] : citation["char_end"]]
    passage_one = api.generator.prompts[0][1].split("[1] ", 1)[1].split("\n", 1)[1]
    assert cited and passage_one.startswith(cited)
    report = answer["retrieval_report"]
    assert report["gate"] is None and report["gate_1"]["passed"] is True
    assert report["documents_in_scope"] == 1


async def test_gate_one_abstains_without_calling_the_model(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=2.0)  # no cosine can reach it
    await api.upload(REGULATION)
    api.generator = FakeGenerator("this must never be produced [1]")
    chat = await _chat(api)

    answer = (await _ask(api, chat, "วิธีทำต้มยำกุ้ง"))["answer"]

    assert answer["outcome"] == "abstained_no_evidence"
    assert answer["citations"] == []
    assert api.generator.prompts == []
    report = answer["retrieval_report"]
    assert report["gate"] == "gate_1"
    assert report["gate_1"]["passed"] is False and report["gate_1"]["floor"] == 2.0
    # Record 003: what it looked for, so "floor too high" and "corpus lacks it"
    # are distinguishable from the response alone.
    assert report["query"]["tokens"] and "normalised" in report["query"]
    assert report["near_misses"] and {"cosine", "document_title", "excerpt"} <= set(
        report["near_misses"][0]
    )


async def test_an_empty_corpus_abstains_at_gate_one(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=-1)
    chat = await _chat(api)
    answer = (await _ask(api, chat))["answer"]
    assert answer["outcome"] == "abstained_no_evidence"
    assert answer["retrieval_report"]["documents_in_scope"] == 0


async def test_an_uncited_answer_is_rejected_and_never_returned(
    api: Api,
    configure,
    db_engine: AsyncEngine,  # type: ignore[no-untyped-def]
) -> None:
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator("ต้องลงทะเบียน 12 หน่วยกิต ตามความรู้ทั่วไป")
    chat = await _chat(api)

    response = await api.client.post(
        f"/api/v1/chat/sessions/{chat}/ask", json={"question": "กี่หน่วยกิต"}
    )

    answer = response.json()["answer"]
    assert answer["outcome"] == "abstained_no_citation"
    assert answer["retrieval_report"]["gate"] == "gate_2"
    assert "12 หน่วยกิต" not in response.text
    async with db_engine.connect() as conn:
        stored = list(await conn.scalars(select(Message.content)))
    assert not any("12 หน่วยกิต" in s for s in stored)


async def test_an_answer_citing_only_invented_markers_is_rejected(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator("ต้องลงทะเบียน 9 หน่วยกิต [7]")
    chat = await _chat(api)
    answer = (await _ask(api, chat))["answer"]
    assert answer["outcome"] == "abstained_no_citation"
    assert answer["retrieval_report"]["gate_2"]["markers"] == []


async def test_invented_markers_are_stripped_from_an_otherwise_cited_answer(
    api: Api,
    configure,
    db_engine: AsyncEngine,  # type: ignore[no-untyped-def]
) -> None:
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator("ไม่น้อยกว่า 9 หน่วยกิต [1, 7] และค่าปรับ 50 บาท [9]")
    chat = await _chat(api)

    answer = (await _ask(api, chat))["answer"]

    assert answer["outcome"] == "answered"
    assert "[7]" not in answer["content"] and "[9]" not in answer["content"]
    assert [c["marker"] for c in answer["citations"]] == [1]
    async with db_engine.connect() as conn:
        assert await conn.scalar(select(func.count()).select_from(MessageCitation)) == 1


async def test_a_model_that_declines_is_an_abstention(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator("NO_ANSWER")
    chat = await _chat(api)
    answer = (await _ask(api, chat))["answer"]
    assert answer["outcome"] == "abstained_no_citation"
    assert answer["retrieval_report"]["gate_2"]["declined"] is True


async def test_a_generator_failure_is_503_and_stores_no_answer(
    api: Api,
    configure,
    db_engine: AsyncEngine,  # type: ignore[no-untyped-def]
) -> None:
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator(error=GeneratorError("ollama unreachable"))
    chat = await _chat(api)

    response = await api.client.post(
        f"/api/v1/chat/sessions/{chat}/ask", json={"question": "กี่หน่วยกิต"}
    )

    assert response.status_code == 503
    async with db_engine.connect() as conn:
        roles = list(await conn.scalars(select(Message.role)))
    assert roles == ["user"]


async def test_the_stream_withholds_an_answer_until_it_cites(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator(["ต้องลง", "ทะเบียน ", "9 หน่วยกิต ", "[", "1]", " ค่ะ"])
    chat = await _chat(api)

    response = await api.client.post(
        f"/api/v1/chat/sessions/{chat}/ask",
        json={"question": "กี่หน่วยกิต"},
        headers={"Accept": "text/event-stream"},
    )

    events = _events(response.text)
    names = [name for name, _ in events]
    assert names[:2] == ["question", "retrieval"] and names[-1] == "done"
    tokens = [payload["text"] for name, payload in events if name == "token"]
    # Nothing was sent before the marker completed; the first token carries it.
    assert tokens[0] == "ต้องลงทะเบียน 9 หน่วยกิต [1]"
    assert "".join(tokens) == "ต้องลงทะเบียน 9 หน่วยกิต [1] ค่ะ"
    assert names.index("citation") > names.index("token")
    assert events[-1][1]["outcome"] == "answered"


async def test_a_streamed_uncited_answer_sends_no_tokens_at_all(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator(["ต้องลงทะเบียน ", "12 หน่วยกิต"])
    chat = await _chat(api)

    response = await api.client.post(
        f"/api/v1/chat/sessions/{chat}/ask",
        json={"question": "กี่หน่วยกิต"},
        headers={"Accept": "text/event-stream"},
    )

    names = [name for name, _ in _events(response.text)]
    assert "token" not in names and "citation" not in names
    assert _events(response.text)[-1][1]["outcome"] == "abstained_no_citation"
    assert "12 หน่วยกิต" not in response.text


async def test_a_streamed_generator_failure_is_an_error_event(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=-1)
    await api.upload(REGULATION)
    api.generator = FakeGenerator(error=GeneratorError("down"))
    chat = await _chat(api)
    response = await api.client.post(
        f"/api/v1/chat/sessions/{chat}/ask",
        json={"question": "x"},
        headers={"Accept": "text/event-stream"},
    )
    assert _events(response.text)[-1][0] == "error"


async def test_the_transcript_keeps_both_turns_in_order(api: Api, configure) -> None:  # type: ignore[no-untyped-def]
    configure(relevance_floor=2.0)
    chat = await _chat(api)
    await _ask(api, chat, "คำถามแรก")
    detail = (await api.client.get(f"/api/v1/chat/sessions/{chat}")).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["title"] == "คำถามแรก"
    listing = (await api.client.get("/api/v1/chat/sessions")).json()
    assert [s["id"] for s in listing] == [chat]


async def test_unknown_sessions_are_404(api: Api) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await api.client.get(f"/api/v1/chat/sessions/{missing}")).status_code == 404
    response = await api.client.post(f"/api/v1/chat/sessions/{missing}/ask", json={"question": "x"})
    assert response.status_code == 404
