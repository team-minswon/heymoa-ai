"""조회 페이지의 제어 정보와 본문을 배치하고 출력 잘림을 알립니다."""

import json
from collections.abc import Mapping
from typing import Any

from heymoa.infrastructure.tools.result import ToolResult, succeeded_with

__all__ = ["count_rows", "render_page"]


def render_page(
    data: Mapping[str, Any], rows: str | tuple[str, ...], max_chars: int
) -> tuple[str, ToolResult]:
    text = json.dumps(_page_metadata_first(data), ensure_ascii=False)
    notice = (
        "조회 응답이 출력 한도에서 잘려 일부 자료만 보입니다. "
        "server의 다음 위치는 보이지 않은 본문도 건너뜁니다. "
        "원 질문에 답했으면 멈춥니다. 전체 확인이 필요하면 같은 시작·필터·기존 페이지 위치에서 "
        "해당 목록·근거의 한도를 줄여 읽습니다. 한 항목 자체가 길면 보인 구간만 근거로 삼고 "
        "전문을 확인했다고 말하지 않습니다."
        if len(text) > max_chars
        else ""
    )
    return succeeded_with(text, found=count_rows(data, rows), notice=notice)


def count_rows(data: Any, keys: str | tuple[str, ...]) -> int | None:
    if not keys or not isinstance(data, Mapping):
        return None
    count = 0
    for key in (keys,) if isinstance(keys, str) else keys:
        rows = data.get(key)
        if not isinstance(rows, list):
            return None
        count += len(rows)
    return count


def _page_metadata_first(data: Mapping[str, Any]) -> dict[str, Any]:
    proposal = data.get("proposal")
    if isinstance(proposal, dict):
        data = dict(data) | {
            "proposal": {k: proposal[k] for k in ("proposalId", "revision") if k in proposal}
            | proposal
        }
    positions = {
        key: {k: v for k, v in page.items() if k != "items"}
        for key in ("relations", "evidence", "origins")
        if isinstance(page := data.get(key), dict)
    }
    control = (
        ({"pagePositions": positions} if positions else {})
        | {k: v for k, v in data.items() if not isinstance(v, dict | list)}
        | {
            k: data[k]
            for k in ("continuations", "matchedItemIds", "matchedProposalIds")
            if k in data
        }
    )
    references = {k: data[k] for k in ("references",) if k in data}
    body = {k: v for k, v in data.items() if isinstance(v, dict) and k != "references"} | {
        k: v for k, v in data.items() if isinstance(v, list)
    }
    if "continuations" in data:
        graph = {key: data[key] for key in ("relations", "items", "proposals") if key in data}
        return control | graph | body | references
    return control | references | body
