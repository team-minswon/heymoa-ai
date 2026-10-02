import hashlib
from dataclasses import fields, is_dataclass, replace
from pathlib import Path

import pytest

import benchmarks.grading.claims.model_io.rendering as rendering_module
from benchmarks.experiment.definition import Workflow
from benchmarks.grading.claims.model_io import inputs
from benchmarks.grading.claims.model_io.inputs import Exchange, RelationFamily
from benchmarks.grading.claims.model_io.rendering import (
    lane_prompt_texts,
    render_coverage,
    render_decomposition,
    render_label,
    render_pair,
    render_relation,
)
from benchmarks.grading.claims.templates import (
    ClaimPromptSnapshot,
    ClaimTask,
    load_kind_descriptions,
    load_relation_kinds,
)
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.policies.loading import load_policies
from tests.unit.benchmarks.grading.claims.fixtures.samples import (
    COVERAGE,
    DECOMPOSITION,
    PAIR,
    label,
    relation,
)

RENDERED = {
    "분해": render_decomposition(DECOMPOSITION),
    "라벨": render_label(label()),
    "포함": render_coverage(COVERAGE),
    "관계": render_relation(relation(RelationFamily.PROJECT, "REPLACES")),
    "짝비교": render_pair(PAIR, PAIR.first, PAIR.second),
}


@pytest.mark.parametrize("task", list(RENDERED))
def test_채울_자리가_남지_않는다(task: str) -> None:
    assert "{" not in RENDERED[task]


def test_모든_claim_render는_검증한_prompt_snapshot만_소비한다(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = ClaimPromptSnapshot.load()

    def reopened(*args: object, **kwargs: object) -> str:
        raise AssertionError("검증 뒤 prompt 파일을 다시 열었습니다")

    monkeypatch.setattr(rendering_module, "load_prompt", reopened)
    monkeypatch.setattr(rendering_module, "load_relation_kinds", reopened)

    rendered = (
        render_decomposition(DECOMPOSITION, snapshot),
        render_label(label(), snapshot),
        render_coverage(COVERAGE, snapshot),
        render_relation(relation(RelationFamily.PROJECT, "REPLACES"), snapshot),
        render_pair(PAIR, PAIR.first, PAIR.second, snapshot),
    )
    assert all(value for value in rendered)


def test_라벨_지시에_해당_lane_의_근거_범위_문장이_실린다() -> None:
    assert "이 배치의 마지막 발화까지입니다" in render_label(label(Workflow.LIVE))


def test_라벨_지시에_다른_lane_의_근거_범위_문장은_안_실린다() -> None:
    assert "회의 끝까지의 전사입니다" not in render_label(label(Workflow.LIVE))


_APP_600_LABEL = Path(__file__).with_name("fixtures") / "label-app-600.md"
"""APP-600 이 동결한 커밋(d4b7cecd)의 `label.md` 입니다. `git show d4b7cecd:<경로>` 그대로입니다."""


def _with_label(text: str) -> ClaimPromptSnapshot:
    return ClaimPromptSnapshot(ClaimPromptSnapshot.load().texts | {"label": text})


def test_고정값은_app_600_이_묶은_label_bytes_다() -> None:
    digest = hashlib.sha256(_APP_600_LABEL.read_bytes()).hexdigest()
    assert digest == "4dcd8e8b49f3b67417f38ea349c0d8b3341932af9c9d9b19654a62585da28d13"


def test_실시간_lane_의_label_은_app_600_동결본과_바이트까지_같다() -> None:
    frozen = lane_prompt_texts(_with_label(_APP_600_LABEL.read_text("utf-8")), Workflow.LIVE)
    assert lane_prompt_texts(ClaimPromptSnapshot.load(), Workflow.LIVE) == frozen


def test_lane_별_label_에는_다른_lane_의_근거_범위_줄이_없다() -> None:
    text = lane_prompt_texts(ClaimPromptSnapshot.load(), Workflow.LIVE)["label"]
    assert "- 채팅:" not in text


def test_lane_별_label_은_그_lane_문장을_채우고_나머지_자리는_남긴다() -> None:
    text = lane_prompt_texts(ClaimPromptSnapshot.load(), Workflow.LIVE)["label"]
    assert "근거는 이 배치의 마지막 발화까지입니다." in text and "{주장 문장}" in text


def test_다른_lane_문장만_고치면_그_lane_의_label_은_그대로다() -> None:
    loaded = ClaimPromptSnapshot.load()
    changed = _with_label(loaded.prompt(ClaimTask.LABEL).replace('- 채팅: "', '- 채팅: "고침 '))
    assert lane_prompt_texts(changed, Workflow.LIVE) == lane_prompt_texts(loaded, Workflow.LIVE)


def test_고친_lane_의_label_은_달라진다() -> None:
    loaded = ClaimPromptSnapshot.load()
    changed = _with_label(loaded.prompt(ClaimTask.LABEL).replace('- 채팅: "', '- 채팅: "고침 '))
    assert lane_prompt_texts(changed, Workflow.CHAT) != lane_prompt_texts(loaded, Workflow.CHAT)


def test_근거_조각이_번호와_함께_실린다() -> None:
    assert "[2] 지영: 그럼 배포는 민수 님이 맡아 주세요." in RENDERED["라벨"]


def test_필요한_범위와_실은_범위가_함께_실린다() -> None:
    assert "<범위>필요한 범위: [1]~[3]\n실은 범위: [1]~[3]</범위>" in RENDERED["라벨"]


def test_채팅_대화_이력이_순서대로_실린다() -> None:
    history = (Exchange("배포 언제 하나요?", "금요일입니다"),)
    assert "질문: 배포 언제 하나요?\n답: 금요일입니다" in render_label(
        label(Workflow.CHAT, history)
    )


def test_대화_이력이_없으면_없음이다() -> None:
    assert "<대화_이력>없음</대화_이력>" in RENDERED["라벨"]


def test_인용한_근거_번호가_실린다() -> None:
    assert "<인용>[1]</인용>" in RENDERED["라벨"]


def test_분해할_글에_원천_id_와_위치_번호가_실린다() -> None:
    assert '<원천 id="T2">\n[1] 배포 확인\n[2] 배포 공지\n</원천>' in RENDERED["분해"]


def test_분해할_글의_원천_머리에는_id_만_속성으로_실린다() -> None:
    assert "원천 T2\n" not in RENDERED["분해"]


def test_실시간_lane_의_분해할_글은_app_600_동결_때의_모양_그대로다() -> None:
    frozen = "원천 D1\n[1] 민수가 금요일까지 배포한다\n\n원천 T2\n[1] 배포 확인\n[2] 배포 공지"
    live = replace(DECOMPOSITION, lane=Workflow.LIVE)
    assert f"<글>{frozen}</글>" in render_decomposition(live)


def test_기준_주장에_종류가_실린다() -> None:
    assert "<기준_주장>배포를 민수가 맡는다 (종류: 할 일)</기준_주장>" in RENDERED["포함"]


def test_후보_요약의_전체_문장_수와_실은_범위가_실린다() -> None:
    assert "<범위>전체 문장 수: 2\n실은 문장: [1]~[2]</범위>" in RENDERED["포함"]


def test_회의_안_관계에는_조건_칸이_없다() -> None:
    assert "조건:" not in render_relation(relation())


def test_프로젝트_관계는_조건이_없으면_없음으로_싣는다() -> None:
    assert "조건: 없음" in RENDERED["관계"]


def test_관계_종류_설명에_그_무리의_종류가_모두_실린다() -> None:
    rendered = render_relation(relation())
    assert all(f"- {kind.value}:" in rendered for kind in MeetingRelationKind)


def test_짝비교는_요약_순서를_바꿔_실을_수_있다() -> None:
    swapped = render_pair(PAIR, PAIR.second, PAIR.first)
    assert "<요약_가>배포 일정이 논의됐다.</요약_가>" in swapped


@pytest.mark.parametrize("family", list(RelationFamily), ids=str)
def test_domain_의_관계_종류마다_판정자_설명이_있고_남는_설명이_없다(
    family: RelationFamily,
) -> None:
    assert set(load_kind_descriptions(family)) == {kind.value for kind in family.kinds()}


def test_관계_종류_설명의_버전은_domain_정의를_따른다() -> None:
    version = load_relation_kinds(RelationFamily.MEETING)["ADDRESSES"].version
    assert version == load_policies().relations.rule(MeetingRelationKind.ADDRESSES.value).version


def test_관계_종류_이름은_domain_정의를_따른다() -> None:
    label = load_relation_kinds(RelationFamily.PROJECT)["REFINES"].label
    assert label == ProjectRelationKind.REFINES.definition.label


def test_회의_관계_방향의_끝점은_domain_허용_표에서_온다() -> None:
    direction = load_relation_kinds(RelationFamily.MEETING)["IMPLEMENTS"].direction
    assert direction.startswith("할 일 → 결정. ")


def test_같은_종류끼리만_잇는_프로젝트_관계는_같은_종류로_적는다() -> None:
    direction = load_relation_kinds(RelationFamily.PROJECT)["MENTIONS"].direction
    assert direction.startswith("이번 회의 명제 → 같은 종류의 프로젝트 항목. ")


def test_무리에_없는_관계_종류는_입력이_될_수_없다() -> None:
    with pytest.raises(ValueError):
        relation(RelationFamily.MEETING, "REPLACES")


def test_회의_안_관계는_조건을_가질_수_없다() -> None:
    with pytest.raises(ValueError):
        relation(RelationFamily.MEETING, conditions="승인되면")


_HIDDEN = {"condition", "condition_name", "branch", "model", "product_model", "grade", "score"}


def test_판정_입력은_조건_이름·제품_모델·기존_점수를_받지_않는다() -> None:
    names = {
        field.name
        for value in vars(inputs).values()
        if isinstance(value, type) and is_dataclass(value)
        for field in fields(value)
    }
    assert names & _HIDDEN == set()


def test_한_종류_짝만_받는_프로젝트_관계는_도착_종류를_그대로_적는다() -> None:
    direction = load_relation_kinds(RelationFamily.PROJECT)["REPLACES"].direction
    assert direction.startswith("이번 회의 결정 → 프로젝트 결정. ")
