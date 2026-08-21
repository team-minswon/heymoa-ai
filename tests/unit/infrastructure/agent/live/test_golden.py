import copy
import hashlib
import re
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from langchain_core.language_models import BaseChatModel

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    RenderedLine,
    ShortlistedCandidate,
    TranscriptSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    DropReason,
    EvidenceRole,
    LineSource,
    Operation,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live.classifier import LiveContextClassifier
from heymoa.infrastructure.agent.live.schema import RawModelOutput
from heymoa.infrastructure.llm.prompts import StaticPrompts

FIXTURE = Path("tests/fixtures/live_context/cases.yml")
POLICY = ClassificationPolicy()
REQUIRED_CASE_NAMES = {
    "omitted_subject",
    "numeric_correction",
    "added_condition",
    "retraction",
    "reaffirmation",
    "question_resolution",
    "blocker_question_resolution",
    "next_agenda_question_resolution",
    "followup_question_does_not_resolve",
    "bare_backchannel",
    "explicit_reaffirmation",
    "unadopted_proposal_is_not_decision",
    "unrealized_risk_is_not_issue",
    "unvalidated_hypothesis_is_not_insight",
    "dissent_does_not_retract_target",
    "rationale_without_durable_object",
    "non_durable_backchannel",
    "dissent_and_issue_are_separate_units",
    "proposal_and_issue_are_separate_units",
    "rationale_and_insight_are_separate_units",
    "four_facets_do_not_partially_resolve",
    "evidence_overflow_does_not_resolve",
    "capacity_semantic_unit_limit",
}
REQUIRED_EXPECTED_KEYS = {
    "deltas",
    "drops",
    "rawDeltaCount",
    "semanticUnitCount",
    "partialInvalid",
    "rawDeltaSaturated",
    "semanticUnitSaturated",
}


class GoldenTokenizer(TokenCodec):
    @property
    def version(self) -> str:
        return "golden-tokenizer"

    def size_of(self, text: str) -> int:
        return len(text.split())

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        words = text.split()
        suffix = " ".join(words[-limit:])
        return suffix, text.rfind(suffix)


class GoldenModel:
    def __init__(self, output: RawModelOutput) -> None:
        self._output = output
        self.calls = 0
        self.structured_options: list[dict[str, object]] = []

    def with_structured_output(self, schema: object, **kwargs: object) -> "GoldenModel":
        assert schema is RawModelOutput
        self.structured_options.append(kwargs)
        return self

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, object]:
        self.calls += 1
        return {"raw": object(), "parsed": self._output, "parsing_error": None}


def _cases() -> list[dict[str, Any]]:
    raw = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    return [_effective_case(case) for case in raw["cases"]]


def _effective_case(raw: dict[str, Any]) -> dict[str, Any]:
    case = copy.deepcopy(raw)
    before_text = case.get("beforeText", case["snapshot"]["beforeSequence"][0]["text"])
    case["snapshot"]["beforeSequence"][0]["text"] = before_text
    case["context"]["windowTexts"] = [before_text]
    case["context"]["lineMap"][0]["endOffset"] = len(before_text)
    case["context"]["lineMap"][0]["renderedTextHash"] = hashlib.sha256(
        before_text.encode()
    ).hexdigest()
    batch_texts = case.get("batchTexts", [case.get("batchText")])
    assert all(isinstance(text, str) and text for text in batch_texts)
    segment_ids = ("0K9GVJT2C4Q0A", "0K9GVJT2C4Q0B", "0K9GVJT2C4Q0C", "0K9GVJT2C4Q0D")
    case["batchTexts"] = batch_texts
    case["snapshot"]["batch"] = [
        {"segmentId": segment_ids[index], "sequence": index + 2, "text": text}
        for index, text in enumerate(batch_texts)
    ]
    case["snapshot"]["maxSequence"] = len(batch_texts) + 1
    case["snapshot"]["toSequence"] = len(batch_texts) + 1
    case["context"]["batchTexts"] = batch_texts
    window_line = case["context"]["lineMap"][0]
    case["context"]["lineMap"] = [
        window_line,
        *(
            {
                "line": index + 2,
                "source": "BATCH",
                "segmentId": segment_ids[index],
                "sequence": index + 2,
                "startOffset": 0,
                "endOffset": len(text),
                "renderedTextHash": hashlib.sha256(text.encode()).hexdigest(),
            }
            for index, text in enumerate(batch_texts)
        ),
    ]
    return case


def _delta_contents(delta: dict[str, Any]) -> tuple[str, ...]:
    if "content" in delta:
        return (delta["content"],)
    return tuple(result["content"] for result in delta.get("results", ()))


def test_golden_fixture는_task6_필수_case_id의_독립_집합이다() -> None:
    names = [case["name"] for case in _cases()]

    assert len(names) == len(set(names))
    assert set(names) == REQUIRED_CASE_NAMES


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
def test_golden_fixture_expected는_공통_필수_필드를_모두_쓴다(
    case: dict[str, Any],
) -> None:
    expected = case["expected"]

    assert REQUIRED_EXPECTED_KEYS <= set(expected)


def test_golden_fixture는_placeholder가_아닌_self_contained명제를_쓴다() -> None:
    placeholders = re.compile(r"^(?:답변|결정|표현 가능한 답|용량 초과 답)\s*\d")
    contents = [
        content
        for case in _cases()
        for delta in case["rawOutput"]["deltas"]
        for content in _delta_contents(delta)
    ]

    assert not [content for content in contents if placeholders.match(content)]


def test_golden_fixture의_batch_input도_의미있는_합성발화다() -> None:
    generic = {"현재 합성 발화", "이전 합성 발화"}

    assert all(not (set(case["batchTexts"]) & generic) for case in _cases())
    assert all(
        [item["text"] for item in case["snapshot"]["batch"]] == case["batchTexts"]
        for case in _cases()
    )


def test_golden_fixture의_복합_question은_필수facet과_evidence를_보존한다() -> None:
    cases = {case["name"]: case for case in _cases()}

    added = cases["added_condition"]["rawOutput"]["deltas"][0]
    assert "보안팀" in added["content"]
    agenda = cases["next_agenda_question_resolution"]["rawOutput"]["deltas"][0]["results"][0]
    assert "다음 회의" in agenda["content"] and "장애" in agenda["content"]
    overflow = cases["evidence_overflow_does_not_resolve"]["rawOutput"]["deltas"][0]
    assert len({item["line"] for item in overflow["results"][0]["evidence"]}) == 4
    capacity_question = cases["capacity_semantic_unit_limit"]["snapshot"]["candidates"][1]
    assert "완료" in capacity_question["content"] and "blocker" in capacity_question["content"]


def test_golden_fixture의_no_delta와_result는_모호하지_않다() -> None:
    cases = {case["name"]: case for case in _cases()}

    resolved = cases["question_resolution"]["rawOutput"]["deltas"][0]["results"][0]
    assert "결제 API" in resolved["content"]
    for name in ("bare_backchannel", "non_durable_backchannel"):
        question = cases[name]["snapshot"]["candidates"][1]["content"]
        assert "누구" in question
    rationale = cases["rationale_without_durable_object"]
    assert rationale["beforeText"] and "이유" in rationale["batchText"]
    overflow = cases["evidence_overflow_does_not_resolve"]["rawOutput"]["deltas"]
    assert len(overflow) == 5
    assert all(len(delta["evidence"]) == 1 for delta in overflow[1:])


def test_golden_fixture의_문맥anchor와_question_scope가_실제입력에_맞는다() -> None:
    cases = {case["name"]: case for case in _cases()}

    for name in ("omitted_subject", "added_condition"):
        assert "결제 API" in cases[name]["beforeText"]
        assert "결제 API" in cases[name]["rawOutput"]["deltas"][0]["content"]
    question = cases["question_resolution"]["snapshot"]["candidates"][1]["content"]
    assert "결제 API" in question
    reaffirm = cases["explicit_reaffirmation"]["rawOutput"]["deltas"][0]
    assert reaffirm["contextAnchors"] == []


def test_golden_fixture의_정정과_question_target이_의미계약에_맞는다() -> None:
    cases = {case["name"]: case for case in _cases()}

    omitted = cases["omitted_subject"]["rawOutput"]["deltas"][0]
    assert omitted["operation"] == "CORRECT"
    assert {item["role"] for item in omitted["evidence"]} == {"SUPPORTS", "REFUTES"}

    numeric = cases["numeric_correction"]
    assert numeric["snapshot"]["candidates"][0]["kind"] == "STATUS_REPORT"
    assert numeric["rawOutput"]["deltas"][0]["operation"] == "CORRECT"

    blocker = cases["blocker_question_resolution"]
    assert "blocker" in blocker["snapshot"]["candidates"][1]["content"]
    assert blocker["rawOutput"]["deltas"][0]["operation"] == "RESOLVE"

    agenda = cases["next_agenda_question_resolution"]
    assert "다음" in agenda["snapshot"]["candidates"][1]["content"]
    assert agenda["rawOutput"]["deltas"][0]["operation"] == "RESOLVE"


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
@pytest.mark.asyncio
async def test_live_context_golden_case(case: dict[str, Any]) -> None:
    model = GoldenModel(RawModelOutput.model_validate(case["rawOutput"]))
    classifier = LiveContextClassifier(
        cast(BaseChatModel, model),
        StaticPrompts({POLICY.prompt: "golden prompt"}),
        GoldenTokenizer(),
        POLICY,
        NodeSpec(model="golden-model", effort=Effort.LOW, prompt=POLICY.prompt),
    )

    result = await classifier.classify(
        _snapshot(case["snapshot"]), run_key=parse_tsid("0K9GVJT2C4Q2E")
    )

    expected = case["expected"]
    assert model.calls == 1
    assert model.structured_options == [
        {"method": "function_calling", "strict": False, "include_raw": True}
    ]
    assert [_line(line) for line in case["context"]["lineMap"]] == list(result.line_map)
    assert _shortlist_literal(case["shortlist"]) == list(result.shortlist)
    assert [_delta(delta) for delta in result.deltas] == expected["deltas"]
    assert [_drop(drop) for drop in result.drops] == expected["drops"]
    assert result.raw_delta_count == expected["rawDeltaCount"]
    assert result.semantic_unit_count == expected["semanticUnitCount"]
    assert result.partial_invalid is expected["partialInvalid"]
    assert result.raw_delta_saturated is expected["rawDeltaSaturated"]
    assert result.semantic_unit_saturated is expected["semanticUnitSaturated"]

    operations = {_operation(delta) for delta in result.deltas}
    kinds = _kinds(result.deltas)
    assert not (operations & set(expected.get("forbiddenOperations", [])))
    assert not (kinds & set(expected.get("forbiddenKinds", [])))
    if expected.get("expectedQuestionStatus") == "OPEN":
        assert "RESOLVE" not in operations


def _snapshot(raw: dict[str, Any]) -> ClassificationSnapshot:
    return ClassificationSnapshot(
        snapshot_key=raw["snapshotKey"],
        note_id=parse_tsid(raw["noteId"]),
        meeting_ended=raw["meetingEnded"],
        max_sequence=raw["maxSequence"],
        boundary_sequence=raw["boundarySequence"],
        from_sequence=raw["fromSequence"],
        to_sequence=raw["toSequence"],
        batch=tuple(_segment(segment) for segment in raw["batch"]),
        before_sequence=tuple(_segment(segment) for segment in raw["beforeSequence"]),
        candidates=tuple(_candidate(candidate) for candidate in raw["candidates"]),
    )


def _segment(raw: dict[str, Any]) -> TranscriptSegment:
    return TranscriptSegment(parse_tsid(raw["segmentId"]), raw["sequence"], raw["text"])


def _candidate(raw: dict[str, Any]) -> CandidateHead:
    close_reason = raw["closeReason"]
    return CandidateHead(
        candidate_id=parse_tsid(raw["candidateId"]),
        ordinal=raw["ordinal"],
        revision=raw["revision"],
        kind=CandidateKind(raw["kind"]),
        status=CandidateStatus(raw["status"]),
        close_reason=None if close_reason is None else CloseReason(close_reason),
        content=raw["content"],
        created_sequence=raw["createdSequence"],
        last_evidence_sequence=raw["lastEvidenceSequence"],
        ai_semantic_revision_count=raw["aiSemanticRevisionCount"],
    )


def _line(raw: dict[str, Any]) -> RenderedLine:
    return RenderedLine(
        line=raw["line"],
        source=LineSource(raw["source"]),
        segment_id=parse_tsid(raw["segmentId"]),
        sequence=raw["sequence"],
        start_offset=raw["startOffset"],
        end_offset=raw["endOffset"],
        rendered_text_hash=raw["renderedTextHash"],
    )


def _shortlist_literal(raw: list[dict[str, Any]]) -> list[ShortlistedCandidate]:
    return [
        ShortlistedCandidate(
            item["ordinal"],
            parse_tsid(item["candidateId"]),
            SelectionChannel(item["channel"]),
        )
        for item in raw
    ]


def _delta(delta: object) -> dict[str, Any]:
    value = cast(Any, delta)
    operation = _operation(delta)
    common: dict[str, Any] = {
        "operation": operation,
        "outputOrdinal": value.output_ordinal,
    }
    if operation == "CREATE":
        common.update(
            {
                "resultKind": value.result_kind.value,
                "content": value.content,
                "evidence": _evidence(value.evidence),
                "contextAnchors": _anchors(value.context_anchors),
            }
        )
        return common
    common.update(
        {
            "targetCandidateId": value.target_candidate_id.to_string(),
            "expectedTargetRevision": value.expected_target_revision,
        }
    )
    if operation in {"AMEND", "CORRECT"}:
        common["content"] = value.content
    if operation == "RESOLVE":
        common["results"] = [
            {
                "resultOrdinal": item.result_ordinal,
                "resultKind": item.result_kind.value,
                "content": item.content,
                "evidence": _evidence(item.evidence),
                "contextAnchors": _anchors(item.context_anchors),
            }
            for item in value.results
        ]
        return common
    common.update(
        {
            "evidence": _evidence(value.evidence),
            "contextAnchors": _anchors(value.context_anchors),
        }
    )
    return common


def _operation(delta: object) -> str:
    operation = cast(Any, delta).operation
    return operation.value if isinstance(operation, Operation) else str(operation)


def _kinds(deltas: tuple[object, ...]) -> set[str]:
    kinds: set[str] = set()
    for delta in deltas:
        if hasattr(delta, "result_kind"):
            kinds.add(delta.result_kind.value)
        if hasattr(delta, "results"):
            kinds.update(item.result_kind.value for item in delta.results)
    return kinds


def _evidence(items: tuple[Any, ...]) -> list[dict[str, Any]]:
    return [
        {
            "role": item.role.value if isinstance(item.role, EvidenceRole) else str(item.role),
            "line": item.line.line,
            "segmentId": item.line.segment_id.to_string(),
        }
        for item in items
    ]


def _anchors(items: tuple[RenderedLine, ...]) -> list[dict[str, Any]]:
    return [{"line": item.line, "segmentId": item.segment_id.to_string()} for item in items]


def _drop(drop: object) -> dict[str, Any]:
    value = cast(Any, drop)
    reason = value.reason
    return {
        "outputOrdinal": value.output_ordinal,
        "reason": reason.value if isinstance(reason, DropReason) else str(reason),
    }
