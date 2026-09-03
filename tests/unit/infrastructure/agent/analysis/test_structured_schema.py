"""구조화 출력 스키마가 provider의 strict 모드를 통과하는 모양인가.

**이 검사가 없어서 프로덕션 분석이 6건 통째로 실패했습니다.** 단위 테스트는 전부 가짜
모델을 쓰는데 그것들은 스키마를 provider에 안 보냅니다. 그래서 스키마가 거절당하는 것은
실제 호출에서만 드러나고, 그 자리는 eval뿐인데 과금이라 매번 안 돕니다.

여기는 스키마와 그것이 실려 나가는 자리만 봅니다. 공짜이고, 같은 실패를 다시 겪지 않게
하는 유일한 자리입니다.
"""

import contextlib
import json
from typing import Any

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from heymoa.infrastructure.agent.analysis.section import bind_section_output, section_schema
from tests.factories.policies import limits


def _objects(node: Any) -> list[dict[str, Any]]:
    """스키마 안의 object를 전부 모읍니다. 중첩된 것 하나만 빠져도 400입니다."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for value in node.values():
            found.extend(_objects(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_objects(value))
    return found


def test_모든_object가_추가_속성을_막는다() -> None:
    """provider의 strict 모드가 `additionalProperties: false`를 요구합니다.

    pydantic은 `extra="forbid"`가 있을 때만 이것을 냅니다. 빠지면 모델을 부르는 순간
    400이고, 섹션 셋이 다 같은 스키마를 쓰므로 분석이 통째로 실패합니다.
    """
    objects = _objects(section_schema(limits()).model_json_schema())

    assert objects and all(o.get("additionalProperties") is False for o in objects)


def _sent_body() -> dict[str, Any]:
    """**실제로 나가는 HTTP 본문입니다.** 네트워크는 안 탑니다.

    인스턴스에 값이 붙는 것과 본문에 실리는 것이 다릅니다 — 스키마는 SDK 가 마지막에
    풀어서 싣기 때문에, 감싼 runnable 을 뒤져서는 어느 자리로 나가는지 안 보입니다.
    """
    sent: dict[str, Any] = {}

    def capture(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(
            200,
            request=request,
            json={"id": "resp_1", "object": "response", "status": "completed", "output": []},
        )

    model = ChatOpenAI(
        model="gpt-5.6-luna",
        api_key="not-called",
        base_url="https://gw.example/api/v1",
        use_responses_api=True,
        http_client=httpx.Client(transport=httpx.MockTransport(capture)),
    )
    # 응답은 안 봅니다. 이 테스트가 보는 것은 **나가는 본문**입니다.
    with contextlib.suppress(Exception):
        bind_section_output(model, section_schema(limits())).invoke(
            [SystemMessage("지시"), HumanMessage("전사")]
        )
    return sent


def test_스키마가_tool이_아니라_text_format으로_나간다() -> None:
    """**출력 모양이 하나뿐이라 모델이 고를 여지가 없습니다.** 함수 호출 봉투를 씌우면
    도구를 신고하는 엔드포인트로만 갈 수 있고, 접두사에 쓸데없는 도구 정의가 얹힙니다.
    """
    body = _sent_body()

    assert "tools" not in body
    assert body["text"]["format"]["type"] == "json_schema"


def test_엄격_모드로_나간다() -> None:
    """안 박으면 provider 가 스키마를 권고로 읽어서, 필드가 빠진 응답이 조용히 빈 섹션으로
    성공합니다."""
    assert _sent_body()["text"]["format"]["strict"] is True
