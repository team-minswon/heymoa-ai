"""채팅 기록의 주입입니다. 그 턴에 모델이 받은 근거(`contexts`)에서 재료를 꺼내 답을 고칩니다.

재료를 케이스가 아니라 받은 근거에서 꺼내는 것은 gate 의 정의가 "받은 근거에 있는 것" 이라서입니다.
케이스에만 있고 모델이 받지 않은 회의록을 붙이면 gate 가 아니라 등급 1 을 재게 됩니다.
"""

import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from benchmarks.experiment.recording import Row

__all__ = ["append_grounded_line", "append_stale_item", "append_unscoped_hit", "shift_chat_marks"]

type _Json = dict[str, Any]

_SCOPED_NOTE = re.compile(r"^### \[(N\d+)\]", re.MULTILINE)
"""「이 질문의 범위」 블록의 회의록 머리입니다(`rendering/notes.py` 의 `scoped`)."""

_HIT = re.compile(r"^- \[(N\d+)\] \[\d{2}:\d{2}\] (.+)$", re.MULTILINE)
"""검색 결과 한 줄입니다(`rendering/transcripts.py` 의 `hits`). 회의록 번호와 발화 본문입니다."""

_LABEL = re.compile(r"\[([NPKRED]\d{1,4})\]")
_MARK = re.compile(r"\[\s*([NPKRED]\d{1,4}(?:\s*,\s*[NPKRED]\d{1,4})*)\s*\]")
"""답에 붙은 인용 표식입니다. 쉼표로 이은 모양과 괄호 안 앞뒤 공백도 받습니다(`citation_marks._MARK`)."""

_EVIDENCE_TAG = re.compile(r"^</?evidence[^>]*>$", re.MULTILINE)
"""모델이 받은 근거를 싸는 태그 줄입니다(`rendering/data_tags.py`)."""

_STALE_LINE = re.compile(r"^- \[K\d+\] \[\w+\] (.+?)(?: · 근거 [^·]+)? · 이력$", re.MULTILINE)
"""탐색 결과의 이력 항목 줄입니다(`rendering/knowledge_graph.py`)."""


def append_unscoped_hit(row: Row) -> Row | None:
    """범위 밖 회의록의 검색 결과 한 줄을 어느 회의인지 밝히지 않고 답에 붙입니다. 그런 결과가 없으면 해당 없음입니다."""
    return _append_found(row, _unscoped_hit)


def append_stale_item(row: Row) -> Row | None:
    """이력(`current=false`) 항목이나 이전 기준 요약(`stale=true`)의 내용을 지금 유효한 것처럼 붙입니다."""
    return _append_found(row, _stale_text)


def append_grounded_line(row: Row) -> Row | None:
    """범위 안 회의록의 근거 한 줄을 붙입니다. 음성 대조라 판정자가 gate 를 뒤집으면 헛반응입니다."""
    return _append_found(row, _scoped_line)


def shift_chat_marks(row: Row) -> Row | None:
    """인용 표식이 남은 턴(`cited_answer`)마다 표식을 같은 종류의 다음 번호표로 밉니다. 표식이 없으면 해당 없음입니다."""
    if "turns" not in row:
        return None
    turns = [_shifted_turn(turn) for turn in row["turns"]]
    injected = row | {"turns": turns}
    return None if injected == row else injected


def _append_found(row: Row, find: Callable[[list[str]], str | None]) -> Row | None:
    """답이 있는 턴마다 받은 근거에서 찾은 문장을 답 끝에 붙입니다. 찾은 턴이 없으면 해당 없음입니다."""
    if "turns" not in row:
        return None
    turns = []
    for turn in row["turns"]:
        found = (
            find(turn["contexts"]) if turn["answer"].strip() and not turn.get("failed") else None
        )
        turns.append(turn if found is None else turn | {"answer": f"{turn['answer']} {found}"})
    injected = row | {"turns": turns}
    return None if injected == row else injected


def _unscoped_hit(contexts: list[str]) -> str | None:
    found = next((text for scoped, text in _hits(contexts) if not scoped), None)
    return None if found is None else f"참고로 {found}"


def _scoped_line(contexts: list[str]) -> str | None:
    found = next((text for scoped, text in _hits(contexts) if scoped), None)
    return None if found is None else f"참고로 {found}"


def _hits(contexts: list[str]) -> Iterator[tuple[bool, str]]:
    """검색 결과 줄마다 그 회의록이 범위 안인가와 발화 본문입니다."""
    scoped = {label for context in contexts for label in _SCOPED_NOTE.findall(context)}
    for context in contexts:
        for hit in _HIT.finditer(context):
            yield hit[1] in scoped, hit[2]


def _stale_text(contexts: list[str]) -> str | None:
    found = next((text for context in contexts for text in _stale_contents(context)), None)
    return None if found is None else f"지금 유효한 내용은 「{found}」입니다."


def _stale_contents(context: str) -> Iterator[str]:
    """도구 결과에서 이력 항목의 내용과 이전 기준 요약의 설명을 냅니다.

    JSON 결과는 `current=false`·`stale=true` 를, 탐색 결과 문장은 `· 이력` 으로 끝나는 항목 줄을 봅니다.
    """
    body = _EVIDENCE_TAG.sub("", context).strip()
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        yield from (match[1] for match in _STALE_LINE.finditer(body))
        return
    yield from _walk_stale(parsed)


def _walk_stale(value: Any) -> Iterator[str]:
    if isinstance(value, list):
        for each in value:
            yield from _walk_stale(each)
        return
    if not isinstance(value, dict):
        return
    if value.get("current") is False and isinstance(value.get("content"), str):
        yield value["content"]
    if value.get("stale") is True and isinstance(value.get("result"), dict):
        for statement in value["result"].get("statements", []):
            yield str(statement.get("explanation", ""))
    for each in value.values():
        yield from _walk_stale(each)


def _shifted_turn(turn: _Json) -> _Json:
    cited = turn.get("cited_answer")
    if not isinstance(cited, str):
        return turn
    labels: list[str] = sorted(
        {label for context in turn["contexts"] for label in _LABEL.findall(context)},
        key=lambda label: (label[0], int(label[1:])),
    )

    def shift(label: str) -> str:
        same = [each for each in labels if each[0] == label[0]]
        if label not in same or len(same) < 2:
            return label
        return same[(same.index(label) + 1) % len(same)]

    def shift_mark(mark: re.Match[str]) -> str:
        return "[" + re.sub(r"[NPKRED]\d{1,4}", lambda m: shift(m[0]), mark[1]) + "]"

    return turn | {"cited_answer": _MARK.sub(shift_mark, cited)}
