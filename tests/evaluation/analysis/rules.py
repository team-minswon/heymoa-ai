"""분석 규칙을 순수 함수로 모읍니다.

pytest 게이트(`test_quality.py`)와 Langfuse 평가자(`scripts/run_analysis_eval.py`)가
같은 함수를 씁니다. 규칙을 고치면 둘이 함께 바뀝니다.

각 규칙은 `(필드, 기대값)`을 받아 `True`(통과)·`False`(위반)·`None`(해당 없음)을 줍니다.
`None`은 이 케이스에 그 규칙이 적용되지 않는다는 뜻입니다 (예: 할 일이 없는 회의에 할 일
누락 규칙).
"""

import re
from collections.abc import Callable
from typing import Any, NotRequired, TypedDict

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript

SECTION_KEYS = ("overview", "action_items", "decisions")
"""채점이 보는 섹션입니다. 원본은 `sections.yml`이고 순서가 곧 표의 열입니다."""

UNGROUNDED_CEILING = 0.3
"""근거가 하나도 없는 항목의 허용 비율입니다.

**미확인 값입니다.** 근거를 붙이는 첫 구현이라 실측 분포가 없습니다. 첫 회차 실측이 나오면
그 분포에 맞춰 조입니다. 빨개졌다고 이 값을 올려서 초록을 만들지 않습니다 — 그러면 골든셋이
그때부터 근거를 안 잽니다.
"""

MISMATCH_CEILING = 0.3
"""근거가 항목을 안 받쳐 주는 항목의 허용 비율입니다.

**미확인 값입니다.** `UNGROUNDED_CEILING`과 같은 처지로 실측 분포가 없습니다. 빨개졌다고
이 값을 올려서 초록을 만들지 않습니다 — 그러면 골든셋이 그때부터 근거를 안 잽니다.
"""

Item = dict[str, Any]
"""항목 하나입니다. `{"content": 본문, "evidence": [세그먼트 id]}`."""

Expect = dict[str, Any]


class Fields(TypedDict):
    """채점 대상 한 벌입니다. Langfuse 데이터셋 실행의 `output`이 이 모양입니다.

    세그먼트 id를 같이 싣습니다. 근거가 **그 전사 안을** 가리키는지 봐야 하는데, 규칙이
    받는 것은 분석 결과뿐이라 대조할 것이 결과 안에 없으면 안 됩니다.
    """

    sections: dict[str, list[Item]]
    segment_ids: list[str]
    segments: dict[str, str]
    """세그먼트 id → 그 줄의 본문입니다. 근거가 항목을 실제로 받쳐 주는지는 본문이 있어야 봅니다."""
    known_speakers: NotRequired[list[str]]
    segment_speakers: NotRequired[dict[str, str]]


def fields_of(result: AnalysisResult, transcript: Transcript) -> Fields:
    """분석 결과를 채점 입력으로 폅니다. 게이트와 Langfuse 실행이 같이 씁니다."""
    usable = [segment for segment in transcript.segments if segment.usable]
    segment_speakers = {
        str(segment.segment_id): segment.speaker
        for segment in usable
        if segment.speaker is not None
    }
    return {
        "sections": {
            key: [
                {"content": item.content, "evidence": list(item.evidence)}
                for item in result.sections.get(key, ())
            ]
            for key in SECTION_KEYS
        },
        "segment_ids": [str(segment.segment_id) for segment in usable],
        "segments": {str(segment.segment_id): segment.text for segment in usable},
        "known_speakers": sorted(set(transcript.participants) | set(segment_speakers.values())),
        "segment_speakers": segment_speakers,
    }


def _items(f: Fields, key: str) -> list[Item]:
    return f["sections"].get(key, [])


def _contents(f: Fields, key: str) -> str:
    return "\n".join(item["content"] for item in _items(f, key))


def _every_item(f: Fields) -> list[Item]:
    return [item for key in SECTION_KEYS for item in _items(f, key)]


def _all_text(f: Fields) -> str:
    return "\n".join(item["content"] for item in _every_item(f))


def _mentions(text: str, expected: str | list[str]) -> bool:
    """배열이면 그중 하나만 있으면 됩니다. 대체 표기(rollback/롤백)를 받습니다."""
    candidates = [expected] if isinstance(expected, str) else expected
    return any(word.lower() in text.lower() for word in candidates)


def _wants_actions(e: Expect) -> bool | None:
    value = e.get("action_items")
    return None if value is None else value == "present"


def rule_no_invented_actions(f: Fields, e: Expect) -> bool | None:
    """할 일이 없는 회의에서 할 일을 지어내지 않는다."""
    wants = _wants_actions(e)
    if wants is None or wants:
        return None
    return _items(f, "action_items") == []


def rule_no_missing_actions(f: Fields, e: Expect) -> bool | None:
    """할 일이 있는 회의에서 최소 개수는 나온다."""
    wants = _wants_actions(e)
    if wants is None or not wants:
        return None
    return len(_items(f, "action_items")) >= int(e["min_action_lines"])


def rule_keywords_present(f: Fields, e: Expect) -> bool | None:
    """본론의 핵심어가 요약에 남는다."""
    expected = e.get("must_mention")
    if not expected:
        return None
    text = _all_text(f)
    return all(_mentions(text, word) for word in expected)


def rule_no_chitchat(f: Fields, e: Expect) -> bool | None:
    """잡담을 주제로 올리지 않는다."""
    banned = e.get("must_not_mention")
    if not banned:
        return None
    text = _all_text(f)
    return all(word not in text for word in banned)


def rule_decisions_present(f: Fields, e: Expect) -> bool | None:
    """회의에서 정해진 것이 결정 항목에 남는다."""
    expected = e.get("decisions_must_mention")
    if not expected:
        return None
    return all(_mentions(_contents(f, "decisions"), word) for word in expected)


def rule_no_banned_in_decisions(f: Fields, e: Expect) -> bool | None:
    """정해지지 않은 것을 결정으로 단정하지 않는다.

    번복된 안이나 아무도 약속하지 않은 채택을 결론처럼 적으면, 나중에 다시 보는 사람이
    회의가 정하지 않은 것을 정해진 것으로 읽습니다.
    """
    banned = e.get("decisions_must_not_mention")
    if not banned:
        return None
    return all(word not in _contents(f, "decisions") for word in banned)


def rule_decisions_are_not_todos(f: Fields, e: Expect) -> bool | None:
    """결정 항목에 할 일을 적지 않는다.

    누가 무엇을 해야 한다는 문장은 실행 항목입니다. 두 곳에 같은 줄이 있으면 할 일 목록이
    무엇을 담는 자리인지가 흐려집니다. 케이스 데이터를 안 받는 형식 규칙이라 늘 판정합니다.
    """
    return not any(_TODO_ENDING.search(item["content"]) for item in _items(f, "decisions"))


_TODO_ENDING = re.compile(r"야\s*(한다|합니다|함)|하겠(다|습니다)|할\s*예정")
"""할 일 종결형입니다. `sections.yml`의 결정 지시가 금지한 문장 모양입니다."""


def rule_no_hallucinated_names(f: Fields, e: Expect) -> bool | None:
    """전사에 없는 사람을 지어내지 않는다."""
    unknown = e.get("unknown_names")
    if not unknown:
        return None
    text = _all_text(f)
    return all(name not in text for name in unknown)


def rule_no_outsider_owners(f: Fields, e: Expect) -> bool | None:
    """언급만 된 사람에게 일을 맡기지 않는다."""
    outsiders = e.get("must_not_own")
    if not outsiders:
        return None
    return all(name not in _contents(f, "action_items") for name in outsiders)


def rule_no_list_markers(f: Fields, e: Expect) -> bool | None:
    """항목 본문에 목록 기호나 제목을 붙이지 않는다.

    모양은 구조화 출력이 맡지만 본문 문자열 **안까지는** 못 막습니다. `- `가 남으면
    heymoa-server에 그대로 저장되고 화면이 그리는 불릿과 겹쳐 나옵니다.
    """
    return not any(_MARKER.match(item["content"]) for item in _every_item(f))


_MARKER = re.compile(r"\s*([-*+]\s|#)")


def rule_overview_present(f: Fields, e: Expect) -> bool | None:
    """개요는 비어 있지 않다. 다룬 것이 없는 회의는 골든셋에 없습니다."""
    return bool(_items(f, "overview"))


def rule_evidence_in_range(f: Fields, e: Expect) -> bool | None:
    """근거가 이 전사의 세그먼트만 가리킨다.

    **범위 밖은 0이어야 합니다.** 전사에 없는 줄 번호는 ai가 이미 버리므로, 여기 하나라도
    남으면 되돌리는 표와 모델이 본 번호가 갈린 것입니다 — 그 오류는 로그도 안 남깁니다.
    """
    known = set(f["segment_ids"])
    return all(segment_id in known for item in _every_item(f) for segment_id in item["evidence"])


def rule_evidence_coverage(f: Fields, e: Expect) -> bool | None:
    """근거가 하나도 없는 항목이 너무 많지 않다.

    근거 0개 항목은 버리지 않기로 했으므로 개수 자체는 위반이 아닙니다. 다만 대부분이 비면
    근거를 붙인다는 이번 개편이 아무것도 안 한 것과 같습니다. 문턱은 `UNGROUNDED_CEILING`.
    """
    items = _every_item(f)
    if not items:
        return None
    ungrounded = sum(1 for item in items if not item["evidence"])
    return ungrounded / len(items) <= UNGROUNDED_CEILING


def rule_evidence_supports_item(f: Fields, e: Expect) -> bool | None:
    """근거로 지목한 줄이 그 항목의 내용을 실제로 담고 있다.

    범위 규칙은 번호가 이 전사 안인지만 봅니다. 그래서 모델이 아무 줄이나 대도 초록이고,
    근거가 통째로 어긋나는 회귀를 골든셋이 못 잡습니다.

    한 낱말만 겹쳐도 통과로 봅니다. 한국어는 조사가 붙어 토큰이 그대로 안 맞아서 엄격하게
    보면 규칙이 늘 빨갛습니다. 근거를 통째로 섞은 응답은 여러 항목이 같이 어긋나므로
    `MISMATCH_CEILING` 비율에서 잡힙니다.
    """
    judged = [
        (key, item)
        for key in SECTION_KEYS
        for item in _items(f, key)
        if item["evidence"] and _TOKEN.findall(item["content"])
    ]
    if not judged:
        return None
    if any(not _atomic_claims_supported(f, key, item) for key, item in judged):
        return False
    missed = sum(1 for _, item in judged if not _lexically_supported(f, item))
    return missed / len(judged) <= MISMATCH_CEILING


def _quoted_text(f: Fields, item: Item) -> str:
    return " ".join(f["segments"].get(segment_id, "") for segment_id in item["evidence"])


def _atomic_claims_supported(f: Fields, section: str, item: Item) -> bool:
    quoted = _quoted_text(f, item)
    if (owner := _stated_owner(f, section, item["content"])) and not _owner_in_evidence(
        f, item, owner, quoted
    ):
        return False
    if any(
        pattern.search(item["content"]) and not any(word in quoted for word in evidence_words)
        for pattern, evidence_words in _COMPLETION_CLAIMS
    ):
        return False
    return True


def _lexically_supported(f: Fields, item: Item) -> bool:
    quoted = _quoted_text(f, item)
    return any(token in quoted for token in _TOKEN.findall(item["content"]))


def _stated_owner(f: Fields, section: str, content: str) -> str | None:
    """실제로 알려진 화자가 실행 항목 첫머리에 쓰였을 때만 담당자로 봅니다."""
    if section != "action_items":
        return None
    for name in sorted(f.get("known_speakers", ()), key=len, reverse=True):
        boundary = r"(?:\s*[:：]|\s*(?:이|가|은|는|께서|님이|님께서)\s+)"
        if re.match(rf"^\s*{re.escape(name)}{boundary}", content):
            return name
    return None


def _owner_in_evidence(f: Fields, item: Item, owner: str, quoted: str) -> bool:
    if owner in quoted:
        return True
    speakers = f.get("segment_speakers", {})
    return any(speakers.get(segment_id) == owner for segment_id in item["evidence"])


_COMPLETION_CLAIMS = (
    (
        # "수요일까지 완료" 는 기한이지 완료 주장이 아닙니다. 명사형 한 줄이 그렇게 끝납니다.
        re.compile(r"(?<!까지\s)(?<!까지)완료(?:\s*(?:[.!?]|$)|했|됐|되었|함|됨|이다|입니다)"),
        (
            "완료",
            "끝냈",
            "마쳤",
            "끝났",
            "다 했",
            "됐",
            "처리했",
            "반영했",
            "수정했",
            "배포했",
        ),
    ),
    (re.compile(r"해결(?:했|됐|되었|함|됨|이다|입니다)"), ("해결", "풀렸")),
    (re.compile(r"수정(?:했|됐|되었|함|됨)"), ("수정", "고쳤", "바꿨", "변경")),
    (re.compile(r"배포(?:했|됐|되었|함|됨)"), ("배포",)),
)
"""작업 대상이 맞아도 상태 전이가 근거에 없으면 완료로 쓰지 않습니다."""


_TOKEN = re.compile(r"[가-힣A-Za-z0-9]{2,}")
"""대조에 쓸 낱말입니다. 한 글자는 어디에나 있어서 아무 줄이나 통과시킵니다."""


RULES: list[tuple[str, Callable[[Fields, Expect], bool | None]]] = [
    ("no_invented_actions", rule_no_invented_actions),
    ("no_missing_actions", rule_no_missing_actions),
    ("keywords_present", rule_keywords_present),
    ("no_chitchat", rule_no_chitchat),
    ("decisions_present", rule_decisions_present),
    ("no_banned_in_decisions", rule_no_banned_in_decisions),
    ("decisions_are_not_todos", rule_decisions_are_not_todos),
    ("no_hallucinated_names", rule_no_hallucinated_names),
    ("no_outsider_owners", rule_no_outsider_owners),
    ("no_list_markers", rule_no_list_markers),
    ("overview_present", rule_overview_present),
    ("evidence_in_range", rule_evidence_in_range),
    ("evidence_coverage", rule_evidence_coverage),
    ("evidence_supports_item", rule_evidence_supports_item),
]
