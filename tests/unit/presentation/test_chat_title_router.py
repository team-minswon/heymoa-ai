"""채팅 제목 경로 — 다듬은 제목, 못 지으면 422, 입력 상한, 빈 답(APP-1430)."""

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from heymoa.application.interfaces.chat_title import ChatTitleModel, ChatTitleModelError
from heymoa.application.services.chat.title import ChatTitleService, clean_title
from tests.doubles.app import app_with

URL = "/internal/v1/agent-chats/titles"


class _Model(ChatTitleModel):
    def __init__(self, reply: str | Exception) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    async def draft(self, question: str, answer: str) -> str:
        self.calls.append((question, answer))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


async def _post(model: _Model, body: dict[str, Any]) -> Any:
    app = app_with(titles=ChatTitleService(model))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(URL, json=body)


async def test_제목을_돌려준다() -> None:
    response = await _post(
        _Model("출시 일정 변경 논의"), {"question": "출시일 바뀌었어?", "answer": "네"}
    )

    assert response.status_code == 200
    assert response.json() == {"title": "출시 일정 변경 논의"}


async def test_모델_출력을_다듬는다() -> None:
    raw = '제목: "출시 일정 변경 논의입니다요 그리고 긴 꼬리 🚀."\n둘째 줄'

    response = await _post(_Model(raw), {"question": "출시일 바뀌었어?", "answer": "네"})

    assert response.json() == {"title": "출시 일정 변경 논의입니다요 그리고"}


@pytest.mark.parametrize("reply", ["", "  \n ", '"🚀."', ChatTitleModelError("HTTPStatusError")])
async def test_비거나_실패하면_422(reply: str | Exception) -> None:
    response = await _post(_Model(reply), {"question": "출시일 바뀌었어?", "answer": "네"})

    assert response.status_code == 422
    assert response.json()["code"] == "TITLE_UNAVAILABLE"


@pytest.mark.parametrize(
    "body",
    [
        {"question": "가" * 1001, "answer": "네"},
        {"question": "질문", "answer": "가" * 1501},
        {"question": "", "answer": "네"},
    ],
)
async def test_입력_상한을_넘으면_400(body: dict[str, Any]) -> None:
    model = _Model("제목")

    response = await _post(model, body)

    assert response.status_code == 400
    assert model.calls == []


async def test_답이_비어도_질문만으로_짓는다() -> None:
    model = _Model("회의록 공유 방법")

    response = await _post(model, {"question": "회의록 어떻게 공유해?", "answer": ""})

    assert response.json() == {"title": "회의록 공유 방법"}
    assert model.calls == [("회의록 어떻게 공유해?", "")]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("오늘 회의 결정 사항과 미정 사항 구분", "오늘 회의 결정 사항과 미정 사항"),
        ("민수·서연 DB 스키마 의견 충돌 결론", "민수·서연 DB 스키마 의견 충돌"),
        (
            "띄어쓰기가전혀없는아주긴한국어제목입니다정말로",
            "띄어쓰기가전혀없는아주긴한국어제목입니다",
        ),
        ("회의록 요약", "회의록 요약"),
    ],
)
def test_한국어_제목은_20자_안의_마지막_띄어쓰기에서_자른다(raw: str, expected: str) -> None:
    assert clean_title(raw, english=False) == expected


def test_영어_질문은_6단어로_자른다() -> None:
    assert (
        clean_title("Title: Release schedule change and the follow up plan.", english=True)
        == "Release schedule change and the follow"
    )
