"""통합 테스트 전용 설정. 공용 fixture는 tests/conftest.py에 있습니다.

**가짜 모델과 대역이 여기 있는 이유**는 두 테스트 파일이 같이 쓰기 때문입니다.
테스트 파일끼리 import하면 mypy가 모듈을 못 찾습니다 (`__init__.py`가 없습니다).
"""

import json
from collections.abc import Iterator, Sequence
from typing import Any

import httpx
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGenerationChunk

from heymoa_ai.infrastructure.store.embeddings import DIMENSIONS

OUR_NOTE = "0NOTE00000001"
OUR_TEXT = "결제 모듈 리팩터링을 다음 스프린트에 넣기로 했습니다"


class ScriptedChatModel(BaseChatModel):
    """대본대로 답합니다.

    도구 호출은 `tool_call_chunks`로 흘리고, 텍스트는 세 글자씩 쪼갭니다.
    `GenericFakeChatModel`이 스트리밍에서 `tool_calls`를 잃어서 직접 만듭니다.
    """

    replies: list[AIMessage] = []
    calls: int = 0
    prompts: list[list[BaseMessage]] = []

    bound: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "ScriptedChatModel":
        """무엇이 바인딩됐는지만 적어둡니다. 무엇을 부를지는 대본이 정합니다."""
        self.bound.extend(getattr(t, "name", str(t)) for t in tools)
        return self

    def _generate(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError("스트리밍만 씁니다")

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        self.prompts.append(list(messages))
        # 대본이 떨어지면 마지막 답을 반복합니다. 턴이 늘어날 때마다 대본을 늘리지
        # 않아도 되고, 도구 호출을 반복하지 않아서 루프가 안 생깁니다.
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        object.__setattr__(self, "calls", self.calls + 1)
        if reply.tool_calls:
            yield ChatGenerationChunk(
                message=AIMessageChunk(
                    content=reply.content,
                    tool_call_chunks=[
                        {
                            "name": call["name"],
                            "args": json.dumps(call["args"]),
                            "id": call["id"],
                            "index": 0,
                        }
                        for call in reply.tool_calls
                    ],
                )
            )
            return
        body = str(reply.content)
        for i in range(0, len(body), 3):
            yield ChatGenerationChunk(message=AIMessageChunk(content=body[i : i + 3]))


class _FakeEmbeddings:
    """질문과 문서를 같은 규칙으로 벡터화합니다.

    "결제"가 들어간 텍스트만 첫 차원을 1로 둬서, 검색이 그것을 위로 올립니다.
    """

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self._vector(text)

    @staticmethod
    def _vector(text: str) -> list[float]:
        head = 1.0 if "결제" in text else 0.0
        return [head, 1.0, *([0.0] * (DIMENSIONS - 2))]


def notes_body(note_ids: Sequence[str]) -> dict[str, Any]:
    return {
        "success": True,
        "data": {
            "notes": [
                {
                    "noteId": n,
                    "title": f"회의 {n[-1]}",
                    "meetingStatus": "ENDED",
                    "createdAt": "2026-07-22T00:00:00Z",
                    "hasAnalysis": True,
                }
                for n in note_ids
            ]
        },
        "error": None,
    }


class _Server:
    """heymoa-server 내부 조회 API 대역입니다.

    **우리 워크스페이스에는 `OUR_NOTE`만 있습니다.** 다른 노트는 DB에 있어도
    목록에 없어서 검색·읽기 필터에서 빠져야 합니다.
    """

    def __init__(self, note_ids: Sequence[str] = (OUR_NOTE,)) -> None:
        self.note_ids = list(note_ids)
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        if "/workspaces/" in request.url.path:
            return httpx.Response(200, json=notes_body(self.note_ids))
        return httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "noteId": OUR_NOTE,
                    "title": "스프린트 회의",
                    "meetingStatus": "ENDED",
                    "transcript": [{"text": OUR_TEXT, "startMs": 120000}],
                    "analysis": None,
                },
                "error": None,
            },
        )
