from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from langchain_core.language_models import BaseChatModel

from heymoa.application.dto.live import (
    ChangeDto,
    CitationDto,
    ClassificationResultDto,
    LiveSnapshotDto,
    ModelInputDto,
    ProposalDto,
    UtteranceDto,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.policies.nodes import Effort, NodeSpec
from heymoa.domain.value_objects.proposals.change import DropReason
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.live.classifier import LiveContextClassifier
from heymoa.infrastructure.agent.live.model_io.output import RawOutput
from heymoa.infrastructure.agent.live.model_io.phrases import LivePhrases
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import SnapshotShortlistIndex

PHRASES = LivePhrases.from_phrases(load_policies().phrases)

FIXTURE = Path("tests/fixtures/live_context/cases.yml")
POLICY = ClassificationPolicy()
"""`capacity_semantic_unit_limit`이 빠져 있습니다. wire 1칸에 의미 단위 여럿을 싣던
`RESOLVE`가 사라져서, 통일 shape에서는 `SEMANTIC_UNIT_LIMIT` drop에 도달할 수 없습니다.
상한이 스키마의 `maxItems`로 옮겨간 것이고, 판정 자체는 `test_resolve.py`가 지킵니다."""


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
    def __init__(self, output: object) -> None:
        self._output = output
        self.calls = 0
        self.structured_options: list[dict[str, object]] = []

    def with_structured_output(self, schema: object, **kwargs: object) -> "GoldenModel":
        assert isinstance(schema, dict)
        assert schema["name"] == "live_context"
        self.structured_options.append(kwargs)
        return self

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, object]:
        self.calls += 1
        return {"raw": object(), "parsed": self._output, "parsing_error": None}


def _cases() -> list[dict[str, Any]]:
    raw = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    return cast(list[dict[str, Any]], raw["cases"])


@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["name"])
@pytest.mark.asyncio
async def test_live_context_golden_case(case: dict[str, Any]) -> None:
    model = GoldenModel(RawOutput.model_validate(case["rawOutput"]))
    result = await _classify(case, model)

    expected = case["expected"]
    assert model.calls == 1
    assert model.structured_options[0]["method"] == "json_schema"
    assert [_delta(change, result.model_input) for change in result.changes] == expected["deltas"]
    assert [_drop(drop) for drop in result.drops] == expected["drops"]
    assert result.raw_delta_count == expected["rawDeltaCount"]
    assert result.semantic_unit_count == expected["semanticUnitCount"]
    assert result.partial_invalid is expected["partialInvalid"]
    assert result.raw_delta_saturated is expected["rawDeltaSaturated"]
    assert result.semantic_unit_saturated is expected["semanticUnitSaturated"]

    operations = {change.operation.value for change in result.changes}
    kinds = _kinds(result.changes)
    assert not (operations & set(expected.get("forbiddenOperations", [])))
    assert not (kinds & set(expected.get("forbiddenKinds", [])))
    if expected.get("expectedQuestionStatus") == "OPEN":
        assert "RESOLVE" not in operations


def _snapshot(raw: dict[str, Any]) -> LiveSnapshotDto:
    return LiveSnapshotDto(
        note_id=parse_tsid(raw["noteId"]),
        meeting_ended=raw["meetingEnded"],
        max_sequence=raw["maxSequence"],
        boundary_sequence=raw["boundarySequence"],
        from_sequence=raw["fromSequence"],
        to_sequence=raw["toSequence"],
        context_from_sequence=raw["window"][0]["sequence"] if raw["window"] else None,
        window=tuple(_utterance(item) for item in raw["window"]),
        batch=tuple(_utterance(item) for item in raw["batch"]),
        proposals=tuple(_proposal(item) for item in raw["proposals"]),
    )


def _utterance(raw: dict[str, Any]) -> UtteranceDto:
    return UtteranceDto(parse_tsid(raw["segmentId"]), raw["sequence"], raw["text"], None)


def _proposal(raw: dict[str, Any]) -> ProposalDto:
    return ProposalDto(
        id=parse_tsid(raw["id"]),
        revision=raw["revision"],
        kind=ProposalKind(raw["kind"]),
        content=raw["content"],
        closed=raw["closed"],
        created_sequence=raw["createdSequence"],
        last_evidence_sequence=raw["lastEvidenceSequence"],
    )


async def _classify(
    case: dict[str, Any], model: "GoldenModel | None" = None
) -> ClassificationResultDto:
    double = model or GoldenModel(RawOutput.model_validate(case["rawOutput"]))
    classifier = LiveContextClassifier(
        cast(BaseChatModel, double),
        NodeSpec(model="test/golden-model", effort=Effort.NONE, prompt=POLICY.prompt),
        StaticPrompts({POLICY.prompt: "golden prompt"}),
        GoldenTokenizer(),
        POLICY,
        phrases=PHRASES,
        index=SnapshotShortlistIndex(_snapshot(case["snapshot"]).proposals),
    )
    return await classifier.classify(_snapshot(case["snapshot"]), run_key="0K9GVJT2C4Q2E")


def _delta(change: ChangeDto, model_input: ModelInputDto) -> dict[str, Any]:
    """변경을 골든이 적어 둔 옛 wire 모양으로 폅니다. fixture 를 다시 찍지 않기 위한 번역입니다."""
    operation = change.operation.value
    common: dict[str, Any] = {"operation": operation, "outputOrdinal": change.output_ordinal}
    if change.target is None:
        assert change.kind is not None
        common.update(
            {
                "resultKind": change.kind.value,
                "content": change.content,
                "evidence": _evidence(change.citations, model_input),
                "contextAnchors": [],
            }
        )
        return common
    common.update(
        {
            "targetCandidateId": change.target.id.to_string(),
            "expectedTargetRevision": change.target.revision,
        }
    )
    if operation in {"AMEND", "CORRECT"}:
        common["content"] = change.content
    if operation == "RESOLVE":
        common["results"] = [
            {
                "resultOrdinal": item.result_ordinal,
                "resultKind": item.kind.value,
                "content": item.content,
                "evidence": _evidence(item.citations, model_input),
                "contextAnchors": [],
            }
            for item in change.results
        ]
        return common
    common.update({"evidence": _evidence(change.citations, model_input), "contextAnchors": []})
    return common


def _kinds(changes: tuple[ChangeDto, ...]) -> set[str]:
    kinds: set[str] = set()
    for change in changes:
        if change.kind is not None:
            kinds.add(change.kind.value)
        kinds.update(item.kind.value for item in change.results)
    return kinds


def _evidence(items: tuple[CitationDto, ...], model_input: ModelInputDto) -> list[dict[str, Any]]:
    """옛 골든의 줄 번호는 앞 맥락과 이번 발화를 한 번호 공간으로 셌습니다."""
    lines = {
        (u.segment_id.to_string(), u.sequence): number
        for number, u in enumerate((*model_input.window, *model_input.batch), start=1)
    }
    return [
        {
            "role": item.role.value,
            "line": lines[(item.utterance.segment_id.to_string(), item.utterance.sequence)],
            "segmentId": item.utterance.segment_id.to_string(),
        }
        for item in items
    ]


def _drop(drop: object) -> dict[str, Any]:
    value = cast(Any, drop)
    reason = value.reason
    return {
        "outputOrdinal": value.output_ordinal,
        "reason": reason.value if isinstance(reason, DropReason) else str(reason),
    }
