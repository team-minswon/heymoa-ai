import re

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
)
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.analysis.meeting_links import (
    agenda_link_output,
    link_candidate_output,
)
from heymoa.infrastructure.agent.analysis.outputs.relation_pairs import relation_pair_output
from heymoa.infrastructure.llm.prompts.localized_schema import localize_schema
from heymoa.infrastructure.llm.prompts.template import slot_names
from heymoa.infrastructure.policies.loading import load_policies


def test_영어와_한국어의_지시문_키가_같습니다() -> None:
    korean = load_policies()
    english = load_policies(language=Language.EN)
    assert english.prompt_fallbacks.keys() == korean.prompt_fallbacks.keys()


def test_새_영어_지시문은_원문과_같은_입력_슬롯을_유지합니다() -> None:
    korean = load_policies().prompt_fallbacks
    english = load_policies(language=Language.EN).prompt_fallbacks
    names = (
        "meeting/assignments",
        "meeting/deletion-reconnection",
        "meeting/relation-candidate",
        "meeting/relation-pairs",
        "meeting/relation-verify",
        "live/relate_inline",
        "live/agenda_close",
    )
    assert all(
        slot_names(english[name]) == slot_names(korean[name])
        and re.search("[가-힣]", english[name]) is None
        for name in names
    )


def test_관계_후보_지시문이_스키마의_영어_관계와_없음_값을_요구합니다() -> None:
    english = load_policies(language=Language.EN)
    model = link_candidate_output(1, 2)
    schema = localize_schema(model.__name__, model.model_json_schema(), english.phrases)
    fields = schema["$defs"]["LinkCandidateItemOutput"]["properties"]
    text = english.prompt_fallbacks["meeting/relation-candidate"]
    assert (
        set(re.findall(r"^- ([a-z_]+):", text, re.MULTILINE)),
        re.findall(r'Set c to "([^"]+)"', text),
    ) == (set(fields["fate"]["enum"]), [fields["c"]["enum"][-1]])


def test_관계_판정_지시문은_스키마의_일곱_질문과_영어_답을_요구합니다() -> None:
    english = load_policies(language=Language.EN)
    model = relation_pair_output(1)
    schema = localize_schema(model.__name__, model.model_json_schema(), english.phrases)
    fields = schema["$defs"]["RelationPairAnswer"]["properties"]
    questions = set(fields) - {"h", "reason"}
    for name in ("meeting/relation-pairs", "meeting/relation-verify"):
        text = english.prompt_fallbacks[name]
        assert (
            set(re.findall(r"^- ([a-z_]+):", text, re.MULTILINE)),
            re.findall(r"with ([a-z]+), ([a-z]+), or ([a-z]+)\.", text),
        ) == (questions, [tuple(fields["same_target"]["enum"])])


def test_기존_영어_안건_연결_지시문도_영어_스키마와_입력을_따릅니다() -> None:
    english = load_policies(language=Language.EN)
    sketch = AgendaSketchDto("Cache", ("Use Redis",))
    model = agenda_link_output(AgendaLinkInputDto((AgendaLinkHereDto(sketch, (0,)),), (sketch,)))
    schema = localize_schema(model.__name__, model.model_json_schema(), english.phrases)
    grades = schema["$defs"]["AgendaLinkPairOutput"]["properties"]["grade"]["enum"]
    text = english.prompt_fallbacks["meeting/agenda-chain"]
    grade_clause = text.split("grade (", 1)[1].split(", reason", 1)[0]
    assert (re.findall(r"`([^`]+)`", grade_clause), re.search("[가-힣]", text)) == (grades, None)
