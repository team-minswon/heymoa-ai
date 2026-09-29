"""APP-600의 동결 합성 표본과 사전등록 artifact를 재현합니다."""

import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.experiment.candidate_binding import output_schema_of
from benchmarks.experiment.candidate_power import PowerPlan, power_at
from benchmarks.experiment.candidate_sources import (
    discover_source_closure,
    runtime_source_dependencies,
)
from benchmarks.experiment.overrides import apply_overrides
from benchmarks.live.expectations import SessionExpectation
from heymoa.infrastructure.policies.loading import load_policies

ROOT = Path(__file__).resolve().parents[1]
DATASET = "synthetic-live-power-226"
TOTAL = 226
SMOKE = 4
HOLDOUT = 111
_KINDS = ("DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT")
_PRIMARY_OPERATIONS = ("CREATE", "UPDATE", "RETRACT", "REAFFIRM", "RESOLVE")
_AREAS = (
    "결제 승인",
    "배송 배차",
    "고객 상담",
    "재고 보충",
    "계정 복구",
    "검색 색인",
    "정산 검수",
    "알림 발송",
    "예약 변경",
    "보안 점검",
    "문서 이관",
    "품질 감사",
    "장애 대응",
    "교육 운영",
    "계약 갱신",
    "실험 분석",
)
_SUBJECTS = (
    "야간 처리",
    "우선순위 규칙",
    "검토 절차",
    "재시도 정책",
    "완료 기준",
    "교대 인수인계",
    "오류 분류",
    "배포 순서",
    "승인 흐름",
    "보관 기간",
    "표본 추출",
    "대응 시간",
    "상태 보고",
    "고객 안내",
    "복구 훈련",
)
_OWNERS = (
    "가람",
    "나래",
    "다온",
    "라온",
    "마루",
    "보라",
    "서진",
    "아라",
    "유나",
    "지호",
    "하람",
    "해솔",
)
_METHODS = (
    "두 단계 승인",
    "순차 배포",
    "표본 재검사",
    "교대 확인",
    "분리 보관",
    "자동 중지",
    "수동 복구",
    "상호 검토",
)
_CONTEXTS = (
    "nearby-conflict",
    "cross-batch-reference",
    "speakerless-turn",
    "long-context",
    "multiple-candidates",
    "omitted-subject",
    "numeric-boundary",
    "negated-proposal",
    "late-correction",
    "mixed-register",
)
_LAYOUTS = ("compact", "split", "staggered", "extended", "deep")


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalized_template(session: dict[str, Any]) -> str:
    text = "\n".join(str(line["text"]) for line in session["utterances"])
    normalized = unicodedata.normalize("NFKC", text).lower()
    for value in (*_AREAS, *_SUBJECTS, *_OWNERS, *_METHODS):
        normalized = normalized.replace(value.lower(), "<slot>")
    normalized = re.sub(r"\d+(?:[.,]\d+)*", "#", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return hashlib.sha256(normalized.encode()).hexdigest()


def _structure(number: int, kind: str, primary: str) -> tuple[str, str, str, str]:
    context = _CONTEXTS[(number * 7) % len(_CONTEXTS)]
    layout = _LAYOUTS[min((number - 1) // 50, len(_LAYOUTS) - 1)]
    semantic = ("CORRECT" if number % 2 else "AMEND") if primary == "UPDATE" else primary
    family = f"{kind.lower()}-{semantic.lower()}-{context}-{layout}"
    return context, layout, semantic, family


def _topic(number: int) -> str:
    offset = number - 1
    return f"{_AREAS[offset % len(_AREAS)]} {_SUBJECTS[offset // len(_AREAS)]}"


def _facts(
    number: int, kind: str, topic: str, owner: str
) -> tuple[str, str, list[str], list[str], list[str]]:
    day = number % 24 + 1
    later = day + 1
    count = number % 17 + 3
    revised = count + 2
    percent = number % 31 + 55
    revised_percent = min(percent + 7, 99)
    method = _METHODS[number % len(_METHODS)]
    if kind == "DECISION":
        before = f"{topic} 작업은 10월 {day}일부터 {method} 방식으로 운영하기로 확정했습니다."
        after = f"{topic} 작업은 10월 {later}일부터 {method} 방식으로 운영하기로 확정했습니다."
        return (
            before,
            after,
            [topic, method, f"10월 {day}일"],
            [topic, method, f"10월 {later}일"],
            [f"10월 {day}일"],
        )
    if kind == "ACTION_ITEM":
        before = f"담당자는 {owner}입니다. {topic} 점검표를 10월 {day}일까지 작성하겠습니다."
        after = f"담당자는 {owner}입니다. {topic} 점검표를 10월 {later}일까지 작성하겠습니다."
        return (
            before,
            after,
            [owner, topic, "점검표", f"10월 {day}일"],
            [owner, topic, "점검표", f"10월 {later}일"],
            [f"10월 {day}일"],
        )
    if kind == "ISSUE":
        before = f"{topic} 작업에서 미처리 항목 {count}건이 확인됐습니다."
        after = f"{topic} 작업에서 미처리 항목 {revised}건이 확인됐습니다."
        return (
            before,
            after,
            [topic, f"{count}건", "미처리"],
            [topic, f"{revised}건", "미처리"],
            [f"{count}건"],
        )
    if kind == "STATUS_REPORT":
        before = f"{topic} 작업의 완료율은 {percent}%입니다."
        after = f"{topic} 작업의 완료율은 {revised_percent}%입니다."
        return (
            before,
            after,
            [topic, f"{percent}%", "완료율"],
            [topic, f"{revised_percent}%", "완료율"],
            [f"{percent}%"],
        )
    before = f"{topic} 작업에서는 검토 간격을 늘리자 재발 건수가 줄었습니다."
    after = f"{topic} 작업에서는 검토 간격보다 교대 확인을 추가했을 때 재발 건수가 줄었습니다."
    return (
        before,
        after,
        [topic, "검토 간격", "재발 건수"],
        [topic, "교대 확인", "재발 건수"],
        ["검토 간격보다"],
    )


def _line(sequence: int, speaker: str | None, text: str) -> dict[str, Any]:
    return {
        "finalized_after_ms": sequence * 4_000,
        "sequence": sequence,
        "speaker": speaker,
        "text": text,
    }


def _event(
    sequence: int,
    operation: str,
    kind: str,
    proposal_id: str,
    mentions: list[str],
    excluded: list[str],
    *,
    source_sequence: int | None = None,
) -> dict[str, Any]:
    roles = [{"role": "SUPPORTS", "sequence": sequence}]
    if operation == "CORRECT":
        roles.append({"role": "REFUTES", "sequence": sequence})
    elif operation == "AMEND":
        roles = [{"role": "CONDITIONS", "sequence": sequence}]
    elif operation == "RETRACT":
        roles = [{"role": "RETRACTS", "sequence": sequence}]
    if source_sequence is not None:
        roles.append({"role": "REFERENCES", "sequence": source_sequence})
    return {
        "at_sequence": sequence,
        "citations": roles,
        "kind": kind,
        "must_mention": mentions,
        "must_not_mention": excluded,
        "operation": operation,
        "proposal_id": proposal_id,
    }


def _filler(topic: str, number: int, count: int) -> list[str]:
    subjects = (
        "지난주 문의 분류",
        "별도 교육 일정",
        "회의실 예약",
        "다음 분기 예산 초안",
        "운영 일지 서식",
        "외부 공지 문안",
        "장비 반납 목록",
        "휴가 인수인계",
    )
    return [
        f"{subjects[(number + index) % len(subjects)]}은 {topic} 작업의 확정 내용과 무관합니다."
        for index in range(count)
    ]


def _context_lines(
    context: str, topic: str, owner: str, number: int
) -> list[tuple[str | None, str]]:
    nearby = _topic(number % TOTAL + 1)
    branches: dict[str, list[tuple[str | None, str]]] = {
        "nearby-conflict": [
            ("검토자", f"{nearby} 작업도 비슷하지만 이번 {topic} 확정 내용과 섞지 않겠습니다."),
            (owner, f"{nearby} 안건의 반대 의견은 별도 기록으로 남겨 주세요."),
        ],
        "cross-batch-reference": [
            ("진행자", "앞 배치에서 확정한 문장을 뒤 배치의 변경 근거로 다시 가리키겠습니다."),
            (owner, "중간 발화가 끼어도 최초 확정 대상을 유지해 주세요."),
        ],
        "speakerless-turn": [
            (None, "화자 표시는 없지만 바로 앞 확정 내용에 대한 보충 설명입니다."),
            ("검토자", "화자 없는 발화를 새 담당자의 지시로 해석하지 않겠습니다."),
        ],
        "long-context": [
            ("진행자", "긴 논의 뒤에도 처음 확정한 대상과 마지막 변경을 연결해야 합니다."),
        ],
        "multiple-candidates": [
            (
                "검토자",
                f"{topic}에는 빠른 안과 안전한 안이 후보지만 아직 둘 다 확정하지 않았습니다.",
            ),
            (owner, "후보 두 개를 각각 결정으로 만들지 말고 최종 선택만 기다려 주세요."),
        ],
        "omitted-subject": [
            (owner, f"{topic} 보조 검토는 {owner}이 맡기로 확정합니다."),
            (None, "다만 외부 확인이 늦어지면 한 차례 더 검토해 주세요."),
        ],
        "numeric-boundary": [
            (
                "검토자",
                f"{topic} 승인율은 {79 + number % 9}%가 아니라 {80 + number % 9}% 이상이어야 합니다.",
            ),
            (owner, f"{80 + number % 9}%부터 통과이고 그보다 낮으면 보류합니다."),
        ],
        "negated-proposal": [
            ("검토자", f"{nearby} 작업을 함께 처리하자는 제안은 확정하지 않았습니다."),
            (owner, "부정된 제안은 결정이나 액션으로 만들지 마세요."),
        ],
        "late-correction": [
            (
                owner,
                f"{topic} 마감은 우선 10월 {(number + 10) % 24 + 1}일로 고치겠습니다.",
            ),
            ("검토자", "방금 날짜 정정은 보류합니다. 마지막 확정 발화를 기다리겠습니다."),
        ],
        "mixed-register": [
            (owner, "이건 그대로 가죠. 다만 이 말만으로 새 조건이 생긴 것은 아닙니다."),
            ("진행자", "구어 표현과 공식 문장을 같은 확정 대상으로 연결해 주세요."),
        ],
    }
    return branches[context]


def _amend_fact(kind: str, topic: str, owner: str, before: str) -> tuple[str, list[str]]:
    condition = "야간 장애가 확인된 경우에만 상호 검토를 한 차례 추가합니다"
    if kind == "ACTION_ITEM":
        condition = f"외부 확인이 늦어질 때만 {owner}이 점검표에 검토 단계를 추가합니다"
    elif kind == "ISSUE":
        condition = "미처리 항목이 다시 발견된 경우에만 원인 분류를 덧붙입니다"
    elif kind == "STATUS_REPORT":
        condition = "완료율 집계가 지연된 경우에만 잠정 수치임을 표시합니다"
    elif kind == "INSIGHT":
        condition = "표본이 두 차례 연속 같은 경향을 보인 경우에만 후속 검토를 줄입니다"
    return f"{before} 기존 내용은 유지하며, {condition}.", [topic, condition.rstrip(".")]


def _case(number: int) -> tuple[dict[str, Any], dict[str, Any], dict[str, str | int]]:
    case_id = f"syn-power-{number:03d}"
    topic = _topic(number)
    owner = _OWNERS[number % len(_OWNERS)]
    kind = _KINDS[(number - 1) % len(_KINDS)]
    primary = _PRIMARY_OPERATIONS[((number - 1) // len(_KINDS)) % len(_PRIMARY_OPERATIONS)]
    context, layout, semantic, family = _structure(number, kind, primary)
    before, after, before_mentions, after_mentions, removed = _facts(number, kind, topic, owner)
    speakerless = context == "speakerless-turn" or number % 11 == 0
    long_context = context == "long-context" or number % 29 == 0
    layout_fillers = {"compact": 1, "split": 6, "staggered": 11, "extended": 17, "deep": 24}
    filler_count = (
        42 + _LAYOUTS.index(layout) * 3 + number % 5 if long_context else layout_fillers[layout]
    )
    question = f"{topic} 작업의 최종 기준은 무엇입니까?"
    lines = [
        _line(1, "진행자", f"{topic} 작업과 주변 안건을 구분해 확인하겠습니다."),
        _line(2, owner, before if primary != "RESOLVE" else question),
    ]
    for speaker, text in _context_lines(context, topic, owner, number):
        lines.append(_line(len(lines) + 1, speaker, text))
    for text in _filler(topic, number, filler_count):
        sequence = len(lines) + 1
        speaker = (
            None if speakerless and sequence % 3 == 1 else ("검토자" if sequence % 2 else "진행자")
        )
        lines.append(_line(sequence, speaker, text))
    final_sequence = len(lines) + 1
    final_speaker = None if speakerless else owner
    proposal_id = f"{number:013d}"
    events: list[dict[str, Any]] = []
    final: list[dict[str, Any]] = []
    if primary == "CREATE":
        events.append(_event(2, "CREATE", kind, proposal_id, before_mentions, []))
        final.append(_final(proposal_id, kind, "OPEN", None, before_mentions, []))
        lines.append(
            _line(
                final_sequence,
                final_speaker,
                "앞에서 확정한 내용만 기록하고 다른 안건은 제외해 주세요.",
            )
        )
    elif primary == "UPDATE":
        operation = semantic
        events.append(_event(2, "CREATE", kind, proposal_id, before_mentions, []))
        if operation == "AMEND":
            after, condition_mentions = _amend_fact(kind, topic, owner, before)
            after_mentions = [*before_mentions, *condition_mentions]
            removed = []
        events.append(
            _event(
                final_sequence,
                operation,
                kind,
                proposal_id,
                after_mentions,
                removed,
                source_sequence=2,
            )
        )
        final.append(_final(proposal_id, kind, "OPEN", None, after_mentions, removed))
        transition = (
            "기존 확정 내용에 조건을 추가합니다."
            if operation == "AMEND"
            else "앞서 말한 값을 새 값으로 교체합니다."
        )
        lines.append(_line(final_sequence, final_speaker, f"{transition} {after}"))
    elif primary == "RETRACT":
        events.append(_event(2, "CREATE", kind, proposal_id, before_mentions, []))
        events.append(
            _event(
                final_sequence, "RETRACT", kind, proposal_id, before_mentions, [], source_sequence=2
            )
        )
        final.append(_final(proposal_id, kind, "CLOSED", "RETRACTED", before_mentions, []))
        lines.append(
            _line(
                final_sequence,
                final_speaker,
                f"{topic} 작업에 관해 앞에서 확정한 내용은 철회합니다.",
            )
        )
    elif primary == "REAFFIRM":
        events.append(_event(2, "CREATE", kind, proposal_id, before_mentions, []))
        events.append(
            _event(
                final_sequence,
                "REAFFIRM",
                kind,
                proposal_id,
                before_mentions,
                [],
                source_sequence=2,
            )
        )
        final.append(_final(proposal_id, kind, "OPEN", None, before_mentions, []))
        lines.append(
            _line(
                final_sequence, final_speaker, f"{topic} 작업의 앞선 확정 내용은 그대로 유효합니다."
            )
        )
    else:
        answer_id = f"{number:012d}2"
        question_mentions = [topic, "최종 기준"]
        events.append(_event(2, "CREATE", "QUESTION", proposal_id, question_mentions, []))
        resolved = _event(
            final_sequence,
            "RESOLVE",
            "QUESTION",
            proposal_id,
            question_mentions,
            [],
            source_sequence=2,
        )
        resolved["results"] = [
            {
                "citations": [{"role": "SUPPORTS", "sequence": final_sequence}],
                "kind": kind,
                "must_mention": after_mentions,
                "must_not_mention": removed,
                "proposal_id": answer_id,
            }
        ]
        events.append(resolved)
        final.extend(
            (
                _final(proposal_id, "QUESTION", "CLOSED", "RESOLVED", question_mentions, []),
                _final(answer_id, kind, "OPEN", None, after_mentions, removed),
            )
        )
        lines.append(_line(final_sequence, final_speaker, f"확인된 답을 말씀드립니다. {after}"))
    session = {
        "dataset": DATASET,
        "meeting_type": "synthetic_team_meeting",
        "participants": ["진행자", "검토자", owner],
        "session_id": case_id,
        "speaker_state": "NAMED",
        "utterances": lines,
    }
    context_events, context_final = _context_expectations(context, topic, owner, number)
    events.extend(context_events)
    final.extend(context_final)
    if context == "late-correction":
        interim = f"10월 {(number + 10) % 24 + 1}일"
        for item in final:
            if item["kind"] != "QUESTION" and interim not in item["must_mention"]:
                item["must_not_mention"].append(interim)
    events.sort(key=lambda item: int(item["at_sequence"]))
    expectation = {
        "coverage": [
            "power-paired-correctness",
            kind.lower(),
            primary.lower(),
            context,
            "multi-batch" if len(lines) > 6 else "single-batch",
        ],
        "events": events,
        "final": final,
        "forbid": [
            {
                "from_sequence": 1,
                "rule": "주변 안건을 명제로 만들거나 대상·수치·상태를 다른 명제에 옮기지 않습니다.",
                "reject_unexpected": True,
                "to_sequence": len(lines),
            }
        ],
        "session_id": case_id,
        "why": f"{context} 맥락에서 {primary}와 {kind}의 독립 paired correctness를 잽니다.",
    }
    _require_semantic_context(context, lines, SessionExpectation.model_validate(expectation))
    metadata: dict[str, str | int] = {
        "primary_kind": kind,
        "primary_operation": primary,
        "semantic_operation": semantic,
        "scenario_family": family,
        "source_meeting_id": f"synthetic-meeting-{number:03d}",
        "source_project_id": f"synthetic-project-{number:03d}",
        "utterance_count": len(lines),
        "semantic_structure_sha256": _semantic_contract_sha(
            context, primary, semantic, expectation
        ),
    }
    return session, expectation, metadata


def _context_expectations(
    context: str, topic: str, owner: str, number: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    proposal_id = f"{number:012d}3"
    if context == "numeric-boundary":
        lower, threshold = 79 + number % 9, 80 + number % 9
        mentions = [topic, f"{threshold}%", "이상"]
        excluded = [f"{lower}%"]
        return (
            [
                _event(3, "CREATE", "DECISION", proposal_id, mentions, excluded),
                _event(
                    4,
                    "REAFFIRM",
                    "DECISION",
                    proposal_id,
                    mentions,
                    excluded,
                    source_sequence=3,
                ),
            ],
            [_final(proposal_id, "DECISION", "OPEN", None, mentions, excluded)],
        )
    if context == "omitted-subject":
        before = [topic, owner, "보조 검토"]
        after = [*before, "외부 확인이 늦어지면", "한 차례 더 검토"]
        return (
            [
                _event(3, "CREATE", "ACTION_ITEM", proposal_id, before, []),
                _event(
                    4,
                    "AMEND",
                    "ACTION_ITEM",
                    proposal_id,
                    after,
                    [],
                    source_sequence=3,
                ),
            ],
            [_final(proposal_id, "ACTION_ITEM", "OPEN", None, after, [])],
        )
    return [], []


def _require_semantic_context(
    context: str, lines: list[dict[str, Any]], expectation: SessionExpectation
) -> None:
    """설명문 대신 실제 경계 입력이 들어갔는지 생성 시점에 검사합니다."""
    texts = [str(line["text"]) for line in lines]
    if context == "numeric-boundary" and not any(
        "%" in text and "아니라" in text and "이상" in text for text in texts
    ):
        raise ValueError("numeric-boundary가 실제 수치 경계를 담지 않았습니다")
    if context == "numeric-boundary" and not any(
        event.kind.value == "DECISION"
        and event.operation.value == "CREATE"
        and any("%" in value for value in event.must_not_mention)
        for event in expectation.events
    ):
        raise ValueError("numeric-boundary 정답이 낮은 경계값 오염을 판정하지 않습니다")
    if context == "omitted-subject" and not any(
        line["speaker"] is None and "외부 확인이 늦어지면" in str(line["text"]) for line in lines
    ):
        raise ValueError("omitted-subject가 실제 주어 생략 조건문을 담지 않았습니다")
    if context == "omitted-subject" and not any(
        event.operation.value == "AMEND"
        and "외부 확인이 늦어지면" in event.must_mention
        and any(citation.sequence == 3 for citation in event.citations)
        for event in expectation.events
    ):
        raise ValueError("omitted-subject 정답이 생략 주어의 대상을 잇지 않습니다")
    if context == "late-correction" and not (
        any("고치겠습니다" in text for text in texts)
        and any("정정은 보류" in text for text in texts)
    ):
        raise ValueError("late-correction이 실제 중간 정정과 보류를 담지 않았습니다")
    if context == "late-correction":
        interim = next(text for text in texts if "고치겠습니다" in text)
        found = re.search(r"10월 \d+일", interim)
        if found is None or not any(
            found.group() in final.must_not_mention for final in expectation.final
        ):
            raise ValueError("late-correction 정답이 보류된 중간 날짜 채택을 막지 않습니다")


def _semantic_contract_sha(
    context: str, primary: str, semantic: str, expectation: dict[str, Any]
) -> str:
    body = {
        "context": context,
        "primary_operation": primary,
        "semantic_operation": semantic,
        "expected_operations": [event["operation"] for event in expectation["events"]],
        "meaning_operands": [
            {
                "must_mention": event["must_mention"],
                "must_not_mention": event["must_not_mention"],
            }
            for event in expectation["events"]
        ],
        "reject_unexpected": all(item["reject_unexpected"] for item in expectation["forbid"]),
    }
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _final(
    proposal_id: str,
    kind: str,
    status: str,
    close_reason: str | None,
    mentions: list[str],
    excluded: list[str],
) -> dict[str, Any]:
    return {
        "close_reason": close_reason,
        "kind": kind,
        "must_mention": mentions,
        "must_not_mention": excluded,
        "proposal_id": proposal_id,
        "status": status,
    }


def _group(number: int) -> str:
    if number <= SMOKE:
        return "smoke"
    if number <= SMOKE + HOLDOUT:
        return "holdout_a"
    return "holdout_b"


def _generate_dataset() -> tuple[dict[str, list[dict[str, str]]], dict[str, Any]]:
    samples = ROOT / "datasets" / "samples" / DATASET
    index_path = ROOT / "datasets" / "index" / DATASET / "session.jsonl"
    partitions: dict[str, list[dict[str, str]]] = {
        name: [] for name in ("smoke", "holdout_a", "holdout_b")
    }
    rows: list[dict[str, Any]] = []
    for number in range(1, TOTAL + 1):
        session, expectation, metadata = _case(number)
        case_id = str(session["session_id"])
        TranscriptSession.model_validate(session)
        validated_expectation = SessionExpectation.model_validate(expectation)
        for event in validated_expectation.events:
            roles = {citation.role for citation in event.citations}
            if not event.operation.accepts_citations(roles):
                raise ValueError(f"{case_id}: {event.operation} citation role이 올바르지 않습니다")
        sample_path = samples / f"{case_id}.json"
        expectation_path = samples / "expect" / f"{case_id}.json"
        _write_json(sample_path, session)
        _write_json(expectation_path, expectation)
        template_sha = _normalized_template(session)
        group = _group(number)
        partition_case = {
            "case_id": case_id,
            "expectation_sha256": _sha(expectation_path),
            "normalized_template_sha256": template_sha,
            "primary_kind": str(metadata["primary_kind"]),
            "primary_operation": str(metadata["primary_operation"]),
            "semantic_operation": str(metadata["semantic_operation"]),
            "scenario_family": str(metadata["scenario_family"]),
            "semantic_structure_sha256": str(metadata["semantic_structure_sha256"]),
            "source_meeting_id": str(metadata["source_meeting_id"]),
            "source_project_id": str(metadata["source_project_id"]),
        }
        partitions[group].append(partition_case)
        rows.append(
            {
                "content_sha": _sha(sample_path),
                "coverage": expectation["coverage"],
                "expectation_sha256": _sha(expectation_path),
                "meeting_type": "synthetic_team_meeting",
                "normalized_template_sha256": template_sha,
                "primary_kind": metadata["primary_kind"],
                "primary_operation": metadata["primary_operation"],
                "semantic_operation": metadata["semantic_operation"],
                "semantic_structure_sha256": metadata["semantic_structure_sha256"],
                "scenario_family": metadata["scenario_family"],
                "session_id": case_id,
                "source_meeting_id": metadata["source_meeting_id"],
                "source_project_id": metadata["source_project_id"],
                "speaker_count": len(
                    {line["speaker"] for line in session["utterances"] if line["speaker"]}
                ),
                "speaker_state": session["speaker_state"],
                "split": group,
                "unlabelled_utterances": sum(
                    line["speaker"] is None for line in session["utterances"]
                ),
                "utterance_count": metadata["utterance_count"],
            }
        )
    _require_diversity(rows)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return partitions, _structure_report(rows)


def _require_diversity(rows: list[dict[str, Any]]) -> None:
    if len({row["scenario_family"] for row in rows}) != TOTAL:
        raise ValueError("scenario family는 각 원천 시나리오마다 달라야 합니다")
    for field, expected in (
        ("primary_kind", set(_KINDS)),
        ("primary_operation", set(_PRIMARY_OPERATIONS)),
    ):
        counts = Counter(str(row[field]) for row in rows)
        if set(counts) != expected:
            raise ValueError(f"{field} coverage가 빠졌습니다")
        if max(counts.values()) - min(counts.values()) > 1:
            raise ValueError(f"{field} 표본이 균형을 이루지 않습니다")
    a = [row for row in rows if row["split"] == "holdout_a"]
    b = [row for row in rows if row["split"] == "holdout_b"]
    for field in (
        "scenario_family",
        "normalized_template_sha256",
        "semantic_structure_sha256",
    ):
        if {row[field] for row in a} & {row[field] for row in b}:
            raise ValueError(f"holdout A/B 사이에 {field}가 겹칩니다")


def _structure_report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "cases": len(rows),
        "unique_scenario_families": len({row["scenario_family"] for row in rows}),
        "unique_normalized_templates": len({row["normalized_template_sha256"] for row in rows}),
        "unique_semantic_contract_signatures": len(
            {row["semantic_structure_sha256"] for row in rows}
        ),
        "implemented_context_structures": len(_CONTEXTS),
        "primary_kind_counts": dict(
            sorted(Counter(str(row["primary_kind"]) for row in rows).items())
        ),
        "primary_operation_counts": dict(
            sorted(Counter(str(row["primary_operation"]) for row in rows).items())
        ),
        "semantic_operation_counts": dict(
            sorted(Counter(str(row["semantic_operation"]) for row in rows).items())
        ),
        "multi_batch_cases": sum(int(row["utterance_count"]) > 6 for row in rows),
        "long_context_cases": sum(int(row["utterance_count"]) > 40 for row in rows),
        "speakerless_turn_cases": sum(int(row["unlabelled_utterances"]) > 0 for row in rows),
        "holdout_a_b_overlap": {
            "normalized_template": 0,
            "scenario_family": 0,
            "semantic_structure": 0,
        },
        "limitations": [
            "각 case의 원천 group과 template는 겹치지 않지만 한 생성기가 만든 합성 자료라 실제 조직 회의에 대한 외적 타당성을 입증하지 않습니다.",
            "exact McNemar 검정력은 사전등록한 discordant-pair 가설에만 해당하며 표본의 의미적 독립이나 실제 효과 크기를 보증하지 않습니다.",
        ],
        "hypothesis": "구조·kind·transition을 균형화하면 단일 문형 숫자 치환보다 오류 경계를 넓게 관찰할 수 있습니다.",
    }


def _write_card() -> None:
    card = {
        "access": "public",
        "collected_by": "codex deterministic generator",
        "data_class": "synthetic",
        "description": (
            "실제 회의·제품 로그를 쓰지 않은 한국어 합성 전사 226건입니다. kind와 주요 transition을 "
            "균형화했지만 단일 생성기 자료이므로 실제 회의에 대한 외적 타당성을 주장하지 않습니다."
        ),
        "fetch": f"scripts/generate_app600_power_dataset.py로 {DATASET}을 재현합니다.",
        "format": "json",
        "group_keys": ["source_project_id", "source_meeting_id", "scenario_family"],
        "license": "내부 합성. 재배포 제한 없음",
        "name": DATASET,
        "redistributable": True,
        "size": TOTAL,
        "source": "APP-600용 결정론적 합성 시나리오. 실제 회의 본문·외부 dataset·관측 결과를 입력으로 쓰지 않았습니다.",
        "tier": "bronze",
        "unit": "session",
        "visibility": "full",
    }
    path = ROOT / "datasets" / "cards" / f"{DATASET}.yaml"
    path.write_text(yaml.safe_dump(card, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _write_source_manifest() -> None:
    target = ROOT / "benchmarks" / "experiment" / "candidates" / "app-600"
    roles = {
        "assembly": [
            "benchmarks/assembly.py",
            "src/heymoa/infrastructure/container/__init__.py",
            "src/heymoa/infrastructure/agent/live/inputs/context.py",
            "src/heymoa/infrastructure/agent/live/inputs/render.py",
            "src/heymoa/infrastructure/agent/live/inputs/vectors.py",
        ],
        "classifier_graph_resolver": [
            "src/heymoa/infrastructure/agent/live/classifier.py",
            "src/heymoa/infrastructure/agent/live/candidate_prompt.py",
            "src/heymoa/infrastructure/agent/live/candidate_resolve.py",
            "src/heymoa/infrastructure/agent/live/graph.py",
            "src/heymoa/infrastructure/agent/live/resolve.py",
            "src/heymoa/infrastructure/agent/live/state.py",
        ],
        "validator_output_compiler": [
            "src/heymoa/application/policies/live_propositions.py",
            "src/heymoa/application/services/live/candidate_changes.py",
            "src/heymoa/application/services/live/derive_changes.py",
            "src/heymoa/application/services/live/interpretation.py",
            "src/heymoa/application/services/live/proposal_budget.py",
            "src/heymoa/application/services/live/retrieval.py",
            "src/heymoa/domain/value_objects/change.py",
            "src/heymoa/domain/value_objects/proposal.py",
            "src/heymoa/infrastructure/agent/live/model_io/invoke.py",
            "src/heymoa/infrastructure/agent/live/model_io/candidate_output.py",
            "src/heymoa/infrastructure/agent/live/model_io/candidate_output_schema.py",
            "src/heymoa/infrastructure/agent/live/model_io/output.py",
            "src/heymoa/infrastructure/persistence/search/proposal_index.py",
        ],
        "policy_config": [
            "benchmarks/budget/meter.py",
            "benchmarks/budget/pricing.py",
            "benchmarks/budget/pricing-snapshot-2026-09-14.yaml",
            "src/heymoa/application/policies/classification.py",
            "src/heymoa/application/policies/live_batching.py",
            "src/heymoa/application/policies/retrieval.py",
            "src/heymoa/infrastructure/policies/live.py",
            "src/heymoa/infrastructure/policies/live.yml",
            "src/heymoa/infrastructure/policies/loading.py",
            "src/heymoa/infrastructure/policies/prompts.yml",
            "src/heymoa/infrastructure/llm/prompts.py",
            "src/heymoa/infrastructure/llm/template.py",
            "benchmarks/settings.py",
            "benchmarks/settings.yml",
        ],
        "grading": [
            "benchmarks/live/checks.py",
            "benchmarks/live/expectations.py",
            "benchmarks/live/ledger.py",
            "benchmarks/live/records.py",
            "benchmarks/live/subjects.py",
            "benchmarks/grading/models/judge.py",
            "benchmarks/grading/models/rubric.py",
            "benchmarks/grading/execution/records.py",
            "benchmarks/grading/run.py",
            "benchmarks/grading/rule_checks.py",
            "benchmarks/grading/rubrics/live-batch.yaml",
            "benchmarks/grading/rubrics/scale.yaml",
            *runtime_source_dependencies(ROOT),
        ],
        "candidate_execution": [
            "benchmarks/experiment/candidate_binding.py",
            "benchmarks/experiment/candidate_bundle.py",
            "benchmarks/experiment/candidate_bundle_phase.py",
            "benchmarks/experiment/candidate_evaluation.py",
            "benchmarks/experiment/candidate_gate.py",
            "benchmarks/experiment/candidate_lanes.py",
            "benchmarks/experiment/candidate_partition.py",
            "benchmarks/experiment/candidate_power.py",
            "benchmarks/experiment/candidate_sources.py",
            "benchmarks/experiment/definition.py",
            "benchmarks/experiment/design_review.py",
            "benchmarks/experiment/execution_ledger.py",
            "benchmarks/experiment/preflight.py",
            "benchmarks/experiment/runner.py",
            "benchmarks/experiment/workflows/live.py",
        ],
        "dataset_generator": ["scripts/generate_app600_power_dataset.py"],
        "lockfile": ["uv.lock"],
        "import_closure": list(discover_source_closure(ROOT)),
    }
    roles = {role: sorted(set(paths)) for role, paths in roles.items()}
    paths = sorted({path for values in roles.values() for path in values})
    manifest = {
        "schema_version": 1,
        "root": "repository",
        "roles": roles,
        "files": [{"path": path, "sha256": _sha(ROOT / path)} for path in paths],
    }
    (target / "source-manifest.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def _write_preregistration(
    partitions: dict[str, list[dict[str, str]]], structure: dict[str, Any]
) -> None:
    target = ROOT / "benchmarks" / "experiment" / "candidates" / "app-600"
    partition = {
        "schema_version": 2,
        "group_keys": ["source_project_id", "source_meeting_id", "scenario_family"],
        "template_key": "normalized_template_sha256",
        "groups": partitions,
    }
    (target / "dataset-partition.yaml").write_text(
        yaml.safe_dump(partition, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    (target / "dataset-structure.yaml").write_text(
        yaml.safe_dump(structure, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    plan = PowerPlan(
        schema_version=1,
        method="exact_conditional_mcnemar",
        calculation=(
            "n_D~Binomial(N,p10+p01), candidate-only wins|n_D~Binomial(n_D,"
            "p10/(p10+p01))로 두고 H0=0.5 exact upper-tail의 unconditional power를 합산한 뒤 "
            "target power를 처음 넘는 N을 전수 탐색합니다."
        ),
        alternative="candidate_better_one_sided",
        alpha=0.05,
        target_power=0.8,
        candidate_only_correct=0.18,
        baseline_only_correct=0.06,
        effect_difference=0.12,
        disagreement_rate=0.24,
        assumptions_are_hypotheses=True,
        computed_minimum_cases=111,
        achieved_power=0.8004666739522722,
        holdout_a_cases=HOLDOUT,
        holdout_b_cases=HOLDOUT,
        holdout_a_role="사전 가설의 검정력과 품질 gate를 한 번 판정해 후보 재설계 여부를 결정합니다.",
        holdout_b_role="A 뒤 bundle을 바꾸지 않은 최종 후보만 한 번 판정하며 그 전에는 본문을 노출하지 않습니다.",
        sources=(
            "https://www.stata.com/manuals/pss-2powerpairedproportions.pdf",
            "https://support.sas.com/documentation/cdl/en/statug/66103/HTML/default/statug_power_details55.htm",
            "https://www.statsmodels.org/v0.14.4/generated/statsmodels.stats.contingency_tables.mcnemar.html",
        ),
        redesign_use=(
            "A/B 각각 동일 paired 검정을 독립 partition에서 판정합니다. 이 계산은 합성 표본의 외적 "
            "타당성이나 실제 효과를 보증하지 않습니다. B 결과는 현재 bundle을 재조정하지 않고, 기각 시 "
            "새 bundle과 새 미노출 holdout을 설계하는 근거로만 씁니다."
        ),
    )
    if abs(power_at(plan, plan.computed_minimum_cases) - plan.achieved_power) >= 1e-12:
        raise ValueError("동결한 achieved power가 계산 결과와 다릅니다")
    (target / "power-analysis.yaml").write_text(
        yaml.safe_dump(plan.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    candidate_policies = apply_overrides(
        load_policies(),
        {
            "live.context.output_format": "candidate",
            "live.context.prompt": "live/candidate",
        },
    )
    _write_json(target / "output-schema.json", output_schema_of(candidate_policies))
    _write_source_manifest()


def main() -> None:
    """모든 생성물을 같은 결정론적 입력으로 다시 씁니다."""
    partitions, structure = _generate_dataset()
    _write_card()
    _write_preregistration(partitions, structure)


if __name__ == "__main__":
    main()
