"""회의 뒤 짝 검사에서 새 출력의 번호·조건 답을 끝까지 전송합니다. 의미 품질은 판정하지 않습니다."""

import re
from typing import Any


def final_summary_output(name: str, schema: dict[str, Any], text: str) -> dict[str, Any] | None:
    if name == "SettleOutput":
        labels = _labels(schema["$defs"]["MemberOutput"]["properties"]["p"])
        return {
            "agendas": [{"id": 1, "title": "짝 확인용 안건", "status": "OPEN"}],
            "members": [{"p": label, "agenda": 1} for label in labels],
        }
    if name == "AgendaProseOutput":
        return {
            "title": "짝 확인용 안건",
            "agenda_summary": "짝 확인용 안건 핵심입니다.",
            "proposals": _labels(schema["properties"]["proposals"]["items"]),
        }
    if name == "MeetingOverviewOutput":
        return {"headline": "짝 확인용 회의 제목", "summary": "짝 확인용 회의 정리입니다."}
    if name == "LinkCandidateOutput":
        return _candidates(text)
    if name == "RelationPairOutput":
        return {"answers": [_answer(block) for block in _blocks(text, "H")]}
    if name == "AgendaLinkOutput":
        return _agendas(text)
    return None


def _labels(schema: dict[str, Any]) -> list[str]:
    return schema["enum"] if "enum" in schema else [schema["const"]]


def _blocks(text: str, prefix: str) -> list[str]:
    starts = [match.start() for match in re.finditer(rf"^{prefix}\d+(?: |$)", text, re.MULTILINE)]
    return [text[start:end] for start, end in zip(starts, [*starts[1:], len(text)], strict=True)]


def _candidates(text: str) -> dict[str, Any]:
    targets = dict(re.findall(r"^(C\d+) \((\w+)", text, re.MULTILINE))
    items = []
    for block in _blocks(text, "P"):
        source = re.match(r"(P\d+) \((\w+)\)", block)
        candidates = re.search(r"^  검색 후보: (.*)$", block, re.MULTILINE)
        chosen = re.findall(r"C\d+", candidates[1]) if candidates else []
        if source is None:
            raise ValueError("짝 모델이 현재 명제 번호를 읽지 못했습니다")
        candidate = chosen[0] if chosen else "없음"
        pair = (source[2], targets.get(candidate))
        items.append(
            {
                "p": source[1],
                "c": candidate,
                "fate": _FATES.get(pair, "새항목"),
                "reason": "짝 확인용 관계 후보입니다.",
            }
        )
    return {"items": items}


_FATES = {
    ("DECISION", "DECISION"): "충돌",
    ("DECISION", "ACTION_ITEM"): "취소",
    ("DECISION", "QUESTION"): "해결",
    ("DECISION", "ISSUE"): "해결",
    ("ACTION_ITEM", "ACTION_ITEM"): "이어짐",
}


def _kind(block: str, heading: str) -> str | None:
    found = re.search(rf"^\s*(?:{heading}).*?\((\w+)", block, re.MULTILINE)
    return found[1] if found else None


def _answer(block: str) -> dict[str, str]:
    source = _kind(block, "뒤 명제|현재 회의 명제")
    target = _kind(block, "앞 항목|이전 회의 명제|프로젝트 승격 항목")
    return {
        "h": block.split()[0],
        "same_target": "예",
        "team_decided": "예",
        "incompatible": "예" if (source, target) == ("DECISION", "DECISION") else "아니오",
        "replaces": "아니오",
        "cancels": "예" if (source, target) == ("DECISION", "ACTION_ITEM") else "아니오",
        "closed": "예" if target in {"QUESTION", "ISSUE"} else "아니오",
        "continues": "예",
        "reason": "짝 확인용 관계 조건의 답입니다.",
    }


def _agendas(text: str) -> dict[str, Any]:
    pairs = []
    for block in _blocks(text.split("[이번 안건]", 1)[-1], "B"):
        candidates = re.search(r"^  후보: (.*)$", block, re.MULTILINE)
        for candidate in re.findall(r"A\d+", candidates[1] if candidates else ""):
            pairs.append(
                {
                    "b": block.split()[0],
                    "a": candidate,
                    "grade": "바로 앞 단계",
                    "reason": "짝 확인용 안건 이어짐입니다.",
                    "against": "",
                }
            )
    return {"pairs": pairs}
