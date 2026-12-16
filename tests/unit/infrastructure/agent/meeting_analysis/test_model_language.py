import json
import re
from typing import Any
from unittest.mock import Mock

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
    LinkCandidateInputDto,
    LinkCandidateProposalDto,
    LinkHypothesisDto,
    LinkVerifyInputDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import (
    RelationPairDto,
    RelationPairsDto,
    RelationTargetDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_link import LinkAnswer, LinkCondition, LinkFate
from heymoa.infrastructure.agent.analysis.meeting import MeetingModels, build_meeting_models
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.rendering.meeting_summary import SummaryPhrases

SOURCE = LinkCandidateProposalDto(
    ProposalReferenceDto(Tsid(1), 1), ProposalKind.DECISION, "Use Redis", (), ()
)
TARGET = RelationTargetDto(
    Tsid(8), ProposalReferenceDto(Tsid(2), 1), ProposalKind.DECISION, "Use local memory", ()
)


class RecordingModel(Model):
    def with_structured_output(self, schema: Any, **options: Any) -> Any:
        self.schema = schema
        return super().with_structured_output(schema, **options)


def _build(output: dict[str, Any]) -> tuple[MeetingModels, RecordingModel]:
    policies = load_policies()
    english = load_policies(language=Language.EN)
    registry = Mock(spec=ModelRegistry)
    model = RecordingModel(output)
    registry.chat_model.return_value = model
    generator = build_meeting_models(
        policies.meeting_analysis,
        registry,
        StaticPrompts(
            dict.fromkeys(
                policies.prompt_fallbacks, "Return the requested structured result.\n{input}"
            )
        ),
        summary=SummaryPhrases.from_phrases(english.phrases, Language.EN),
        phrases=english.phrases,
    )
    return generator, model


def _has_korean(model: RecordingModel) -> bool:
    return (
        re.search("[가-힣]", json.dumps(model.schema, ensure_ascii=False) + str(model.messages))
        is not None
    )


@pytest.mark.parametrize(
    "english, expected",
    [
        ("supersedes", LinkFate.SUPERSEDES),
        ("conflicts", LinkFate.CONFLICTS_WITH),
        ("cancels", LinkFate.CANCELS),
        ("resolves", LinkFate.RESOLVES),
        ("succeeds", LinkFate.SUCCEEDS),
        ("new", LinkFate.NEW),
    ],
)
async def test_영어_관계_응답이_기존_정본_값으로_변환됩니다(
    english: str, expected: LinkFate
) -> None:
    generator, model = _build(
        {"items": [{"p": "P1", "c": "none", "fate": english, "reason": "succeeds"}]}
    )
    (draft,) = await generator.links.propose_links(LinkCandidateInputDto((SOURCE,), ()), Tsid(9))
    assert (draft.fate, draft.past, draft.reason, _has_korean(model)) == (
        expected,
        None,
        "succeeds",
        False,
    )


@pytest.mark.parametrize(
    "grade, linked, earlier",
    [
        ("immediate_predecessor", True, False),
        ("earlier_stage", False, True),
        ("unrelated", False, False),
    ],
)
async def test_영어_안건_단계를_기존_판정으로_옮깁니다(
    grade: str, linked: bool, earlier: bool
) -> None:
    generator, model = _build(
        {
            "pairs": [
                {"b": "B1", "a": "A1", "grade": grade, "reason": "Same topic", "against": "None"}
            ]
        }
    )
    sketch = AgendaSketchDto("Cache", ("Use Redis",))
    inputs = AgendaLinkInputDto((AgendaLinkHereDto(sketch, (0,)),), (sketch,))
    result = await generator.links.link_agendas(inputs, Tsid(9))
    assert (result, _has_korean(model)) == ((AgendaLinkDraftDto(0, 0, linked, earlier),), False)


@pytest.mark.parametrize("method", ["verify", "pairs"])
async def test_영어_조건_판정은_정본_답과_근거를_보존합니다(method: str) -> None:
    answer = {key.value: "unknown" for key in LinkCondition}
    answer.update(same_target="yes", replaces="no")
    generator, model = _build({"answers": [{"h": "H1", **answer, "reason": "yes"}]})
    if method == "verify":
        result = await generator.links.verify_links(
            LinkVerifyInputDto((LinkHypothesisDto(SOURCE, TARGET, LinkFate.SUPERSEDES),)), Tsid(9)
        )
    else:
        result = await generator.links.judge_pairs(
            RelationPairsDto(Tsid(10), (RelationPairDto(SOURCE, TARGET),)), Tsid(9)
        )
    assert (dict(result[0].answers), result[0].reason, _has_korean(model)) == (
        {
            key: LinkAnswer.YES
            if key is LinkCondition.SAME_TARGET
            else LinkAnswer.NO
            if key is LinkCondition.REPLACES
            else LinkAnswer.UNKNOWN
            for key in LinkCondition
        },
        "yes",
        False,
    )


async def test_정의되지_않은_영어_라벨은_모델_출력_오류입니다() -> None:
    generator, _ = _build(
        {"items": [{"p": "P1", "c": "none", "fate": "invented", "reason": "evidence"}]}
    )
    with pytest.raises(ValueError):
        await generator.links.propose_links(LinkCandidateInputDto((SOURCE,), ()), Tsid(9))
