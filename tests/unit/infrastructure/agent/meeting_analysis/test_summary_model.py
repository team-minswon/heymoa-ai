"""요약 어댑터는 라벨·번호를 옮길 뿐 해석하지 않고, 렌더는 클러스터 밖을 싣지 않습니다."""

import json
from typing import Any

import pytest
from tests.unit.application.meeting_analysis.test_meeting_clusters import RELATIONS
from tests.unit.application.meeting_analysis.test_meeting_clusters import meeting as cluster_meeting
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import RelationResult
from heymoa.application.dto.meeting_analysis.summary import SummaryInput
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.meeting_analysis import SummaryLimits
from heymoa.application.services.meeting_clusters import build_clusters
from heymoa.application.services.meeting_relation_graph import build_relation_graph
from heymoa.infrastructure.agent.analysis.outputs.summary import build_summary_output
from heymoa.infrastructure.rendering.meeting_summary import summary_content

meeting = cluster_meeting

LIMITS = SummaryLimits(
    max_lead_sentences=2,
    max_paragraph_sentences=3,
    max_sentence_characters=80,
    max_headline_characters=20,
    max_cluster_members=8,
    max_regenerations=1,
    merge_rejected_splits=True,
)


def summary_input(meeting: MeetingInput) -> SummaryInput:
    graph = build_relation_graph(meeting, RelationResult((), RELATIONS), None)
    return SummaryInput(meeting, graph.result, build_clusters(meeting, graph))


def output(**changes: Any) -> dict[str, Any]:
    return {
        "headline": {"text": "캐시 도입 결정", "clusters": [1]},
        "lead": [{"text": "캐시 도입을 결정했습니다.", "clusters": [1]}],
        "paragraphs": [
            {
                "cluster": 1,
                "topic": "주제",
                "sentences": [
                    {"text": "결정을 실행으로 옮깁니다.", "proposals": ["D1"], "relations": [1]}
                ],
            }
        ],
        **changes,
    }


async def test_출력의_라벨과_번호를_그대로_초안으로_옮깁니다(meeting: MeetingInput) -> None:
    drafts = await build(Model(output())).generate_summary(summary_input(meeting), Tsid(9))
    sentence = drafts.paragraphs[0].sentences[0]
    assert (drafts.headline.clusters, sentence.proposals, sentence.relations) == (
        (1,),
        ("D1",),
        (1,),
    )


def test_렌더는_클러스터_구성원과_그_인용_발화만_싣습니다(meeting: MeetingInput) -> None:
    content = summary_content(summary_input(meeting))
    cluster = content["clusters"][0]
    labels = {m["label"] for m in cluster["members"]} | {cluster["agenda"]["label"]}
    assert (labels, [u["sequence"] for u in cluster["utterances"]]) == (
        {"A1", "D1", "T1", "I1", "S1", "N1"},
        [1, 2, 3, 4, 5, 6],
    )


def test_렌더의_관계_번호는_클러스터_표_안의_순번입니다(meeting: MeetingInput) -> None:
    inputs = summary_input(meeting)
    rendered = summary_content(inputs)["clusters"][0]["relations"]
    assert [r["number"] for r in rendered] == list(
        range(1, len(inputs.clustering.clusters[0].relations) + 1)
    )


def test_골격과_미결이_렌더에_실립니다(meeting: MeetingInput) -> None:
    cluster = summary_content(summary_input(meeting))["clusters"][0]
    assert (cluster["skeleton"]["decisions"], cluster["skeleton"]["actions"], cluster["open"]) == (
        [{"proposal": "D1", "insights": ["N1"]}],
        [{"proposal": "T1", "progress": ["S1"]}],
        ["I1"],
    )


def test_출력_스키마는_정책_상한을_싣습니다() -> None:
    schema = build_summary_output(LIMITS).model_json_schema()
    defs = schema["$defs"]
    assert (
        defs["HeadlineOutput"]["properties"]["text"]["maxLength"],
        schema["properties"]["lead"]["maxItems"],
        defs["ParagraphOutput"]["properties"]["sentences"]["maxItems"],
        defs["SentenceOutput"]["properties"]["text"]["maxLength"],
    ) == (20, 2, 3, 80)


async def test_상한을_넘는_출력은_읽히지_않은_출력입니다(meeting: MeetingInput) -> None:
    too_long = output(headline={"text": "가" * 61, "clusters": [1]})
    with pytest.raises(ValueError):
        await build(Model(too_long)).generate_summary(summary_input(meeting), Tsid(9))


def test_렌더_JSON_은_라벨_밖_식별자를_노출하지_않습니다(meeting: MeetingInput) -> None:
    rendered = json.dumps(summary_content(summary_input(meeting)), ensure_ascii=False)
    assert "revision" not in rendered and "0000000000" not in rendered


async def test_교정_지시는_입력_뒤에_붙고_앞부분은_첫_호출과_같습니다(
    meeting: MeetingInput,
) -> None:
    """앞부분이 같아야 다시 만드는 호출이 첫 호출의 캐시를 씁니다."""
    model = Model(output())
    generator = build(model)
    await generator.generate_summary(summary_input(meeting), Tsid(9))
    first = list(model.messages)
    rule = "단락은 클러스터마다 하나 이상이어야 하고 순번이 짝이 맞아야 합니다"
    await generator.generate_summary(summary_input(meeting), Tsid(9), rule)
    assert (model.messages[:-1], rule in model.messages[-1].content) == (first, True)
