import json
import re
from copy import deepcopy
from typing import Any

import pytest
from pydantic import BaseModel

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
)
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.relations.meeting_link import LinkFate
from heymoa.infrastructure.agent.analysis.meeting_links import (
    agenda_link_output,
    link_candidate_output,
)
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.prose import MeetingOverviewOutput, prose_output
from heymoa.infrastructure.agent.analysis.outputs.relation_pairs import relation_pair_output
from heymoa.infrastructure.llm.prompts.localized_schema import localize_schema, restore_labels
from heymoa.infrastructure.policies.loading import load_policies

PHRASES = load_policies(language=Language.EN).phrases
SKETCH = AgendaSketchDto("Cache", ("Use Redis",))
AGENDA = AgendaLinkInputDto((AgendaLinkHereDto(SKETCH, (0,)),), (SKETCH,))


@pytest.mark.parametrize(
    "model",
    [
        AssignmentOutput,
        MeetingOverviewOutput,
        prose_output(2),
        relation_pair_output(2),
        link_candidate_output(2, 0),
        link_candidate_output(2, 3),
        agenda_link_output(AGENDA),
    ],
)
def test_영어_스키마에_한국어_설명이나_라벨이_없습니다(model: type[BaseModel]) -> None:
    localized = localize_schema(model.__name__, model.model_json_schema(), PHRASES)
    assert re.search("[가-힣]", json.dumps(localized, ensure_ascii=False)) is None


def test_번역해도_한국어_정본_스키마를_수정하지_않습니다() -> None:
    schema = AssignmentOutput.model_json_schema()
    before = deepcopy(schema)
    localize_schema(AssignmentOutput.__name__, schema, PHRASES)
    assert schema == before


@pytest.mark.parametrize("past", [0, 3])
def test_enum과_const의_없음을_복원하고_본문은_바꾸지_않습니다(past: int) -> None:
    model = link_candidate_output(1, past)
    schema = model.model_json_schema()
    value = {"items": [{"p": "P1", "c": "none", "fate": "succeeds", "reason": "succeeds"}]}
    localized = localize_schema(model.__name__, schema, PHRASES)
    (draft,) = model.model_validate(restore_labels(value, schema, localized)).to_drafts()
    assert (draft.past, draft.fate, draft.reason) == (None, LinkFate.SUCCEEDS, "succeeds")


@pytest.mark.parametrize("fate", ["unknown_relation", "이어짐"])
def test_영어_라벨_표에_없는_값은_거절합니다(fate: str) -> None:
    model = link_candidate_output(1, 1)
    schema = model.model_json_schema()
    value = {"items": [{"p": "P1", "c": "none", "fate": fate, "reason": "evidence"}]}
    with pytest.raises(ValueError):
        restore_labels(value, schema, localize_schema(model.__name__, schema, PHRASES))


def test_영어_라벨을_복원해도_후보밖_번호는_거절합니다() -> None:
    model = link_candidate_output(1, 1)
    schema = model.model_json_schema()
    value = {"items": [{"p": "P2", "c": "none", "fate": "new", "reason": "evidence"}]}
    with pytest.raises(ValueError):
        model.model_validate(
            restore_labels(value, schema, localize_schema(model.__name__, schema, PHRASES))
        )


def test_영어_스키마_문구가_빠지면_한국어로_대체하지_않습니다() -> None:
    with pytest.raises(KeyError):
        localize_schema(AssignmentOutput.__name__, AssignmentOutput.model_json_schema(), {})


def test_다른_라벨의_번역이_같으면_스키마를_만들지_않습니다() -> None:
    phrases = dict(PHRASES)
    key = "code/meeting/schema/RelationPairOutput/$defs/RelationPairAnswer/properties/same_target/enum/아니오"
    phrases[key] = "yes"
    model = relation_pair_output(1)
    with pytest.raises(ValueError, match="겹칩니다"):
        localize_schema(model.__name__, model.model_json_schema(), phrases)


def test_담당의_null과_숫자는_스키마_변환을_거쳐도_그대로입니다() -> None:
    schema = AssignmentOutput.model_json_schema()
    value: dict[str, Any] = {
        "assignments": [{"action_item": 1, "assignee": None, "due": None, "citations": [2]}]
    }
    localized = localize_schema(AssignmentOutput.__name__, schema, PHRASES)
    assert (
        AssignmentOutput.model_validate(restore_labels(value, schema, localized)).model_dump()
        == value
    )
