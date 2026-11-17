"""주장 단위 판정 과제의 프롬프트 파일을 읽습니다. 프롬프트 파일 경로는 이 모듈에서만 정합니다.

프롬프트 본문의 정본은 `prompts/<과제>.md` 이고 계약 초안(`judge-prompts-draft.md`)의 블록과 글자까지
같습니다. 관계 종류는 이름·버전·끝점을 도메인 정의에서 읽고, 판정자 소유 설명(`prompts/relation-kinds.yaml`)만
파일에서 붙입니다. 코드에 문장을 두지 않아야 `prompts/` 의 문장 해시가 평가 버전을 대신합니다.
"""

import json
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

import yaml

from benchmarks.grading.claims.model_io.inputs import RelationFamily, RelationKind
from benchmarks.grading.models.rubric import judge_resources
from benchmarks.grading.subjects import PROPOSAL_KIND_LABELS
from benchmarks.meeting.vocabulary import meeting_rule
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.meeting_relation import MeetingRelationKind

__all__ = [
    "ClaimTask",
    "ClaimPromptSnapshot",
    "load_kind_descriptions",
    "load_prompt",
    "load_relation_kinds",
]

_PROMPTS = Path(__file__).with_name("prompts")
_KIND_DESCRIPTIONS = _PROMPTS / "relation-kinds.yaml"

_ENDPOINT_WORDS = {
    RelationFamily.MEETING: ("", "", "명제", ""),
    RelationFamily.PROJECT: ("이번 회의 ", "프로젝트 ", "명제", "항목"),
}
"""무리마다 끝점 앞말입니다. 출발 앞말·도착 앞말·모든 종류를 받는 출발의 이름·같은 종류로만 잇는 도착의 이름입니다."""


class ClaimTask(StrEnum):
    """주장 단위 판정 과제입니다. 값이 프롬프트 파일 이름입니다."""

    DECOMPOSITION = "decomposition"
    LABEL = "label"
    COVERAGE = "coverage"
    RELATION = "relation"
    PAIR = "pair"


@dataclass(frozen=True, slots=True)
class RelationKindText:
    """판정자에게 보이는 관계 종류 하나의 설명입니다."""

    version: int
    label: str
    direction: str
    """도메인 허용 표에서 읽은 끝점과 판정자 소유 설명을 이은 문장입니다."""


_TRANSLATED = frozenset({ClaimTask.DECOMPOSITION, ClaimTask.LABEL, ClaimTask.COVERAGE})
"""다른 언어로 옮긴 과제입니다. 회의 요약 축의 주 지표(정보 손실·근거 없는 주장)가 이 셋으로 돕니다.

관계·짝비교는 한국어판만 있어 어느 언어로 채점하든 한국어 지시로 돕니다.
"""


@dataclass(frozen=True, slots=True)
class ClaimPromptSnapshot:
    """한 번 읽은 prompt bytes에서 만든 이번 채점의 불변 입력입니다."""

    texts: dict[str, str]
    language: Language = Language.KO
    """옮긴 과제의 지시문과 렌더가 끼우는 머리말의 언어입니다."""

    @classmethod
    def load(cls, language: Language = Language.KO) -> "ClaimPromptSnapshot":
        prompts = {
            task.value: _prompt_path(task, language).read_bytes().decode("utf-8")
            for task in ClaimTask
        }
        descriptions: dict[str, dict[str, str]] = yaml.safe_load(_KIND_DESCRIPTIONS.read_bytes())
        kinds = {
            f"relation-kinds-{family.value}": json.dumps(
                {
                    kind: asdict(text)
                    for kind, text in _relation_kinds(family, descriptions[family.value]).items()
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            for family in RelationFamily
        }
        return cls(prompts | kinds, language)

    def prompt(self, task: ClaimTask) -> str:
        return self.texts[task.value]

    def relation_kinds(self, family: RelationFamily) -> dict[str, RelationKindText]:
        raw = json.loads(self.texts[f"relation-kinds-{family.value}"])
        return {name: RelationKindText(**value) for name, value in raw.items()}


def load_prompt(task: ClaimTask) -> str:
    return (_PROMPTS / f"{task.value}.md").read_text(encoding="utf-8")


def _prompt_path(task: ClaimTask, language: Language) -> Path:
    """한국어판은 계약 초안과 글자까지 같은 `prompts/` 이고, 옮긴 판은 그 언어의 판정 자원 폴더입니다."""
    if language is Language.KO or task not in _TRANSLATED:
        return _PROMPTS / f"{task.value}.md"
    return judge_resources(language) / "claims" / f"{task.value}.md"


def load_kind_descriptions(family: RelationFamily) -> dict[str, str]:
    """무리 하나의 판정자 소유 설명입니다. 파일에 적힌 종류 그대로입니다."""
    raw: dict[str, dict[str, str]] = yaml.safe_load(_KIND_DESCRIPTIONS.read_text(encoding="utf-8"))
    return dict(raw[family.value])


def load_relation_kinds(family: RelationFamily) -> dict[str, RelationKindText]:
    """무리 하나의 종류 설명입니다. 도메인이 정의한 순서대로 판정자에게 보입니다.

    Raises:
        KeyError: 도메인 종류의 설명이 파일에 없습니다.
    """
    return _relation_kinds(family, load_kind_descriptions(family))


def _relation_kinds(
    family: RelationFamily, descriptions: dict[str, str]
) -> dict[str, RelationKindText]:
    return {
        kind.value: RelationKindText(
            *_version_label(kind), f"{_endpoints(family, kind)}. {descriptions[kind.value]}"
        )
        for kind in family.kinds()
    }


def _version_label(kind: RelationKind) -> tuple[int, str]:
    """회의 관계는 `relations.yml`, 프로젝트 관계는 도메인 정의에서 이름과 버전을 읽습니다."""
    if isinstance(kind, MeetingRelationKind):
        rule = meeting_rule(kind)
        return rule.version, rule.label
    return kind.definition.version, kind.definition.label


def _accepts(kind: RelationKind, source: ProposalKind, target: ProposalKind) -> bool:
    if isinstance(kind, MeetingRelationKind):
        return meeting_rule(kind).accepts(source, target)
    return kind.accepts(source, target)


def _endpoints(family: RelationFamily, kind: RelationKind) -> str:
    """`accepts` 가 받는 명제 종류 짝을 "출발 → 도착" 으로 적습니다.

    여러 종류를 같은 종류끼리만 받으면 도착을 "같은 종류" 로 적습니다. 짝이 하나면 그 종류를 그대로 적습니다.
    """
    pairs = [(s, t) for s in ProposalKind for t in ProposalKind if _accepts(kind, s, t)]
    source_prefix, target_prefix, every, item = _ENDPOINT_WORDS[family]
    sources = _kind_names(dict.fromkeys(source for source, _ in pairs), every)
    if len(pairs) > 1 and all(source is target for source, target in pairs):
        return f"{source_prefix}{sources} → 같은 종류의 {target_prefix}{item}".rstrip()
    targets = _kind_names(dict.fromkeys(target for _, target in pairs), every)
    return f"{source_prefix}{sources} → {target_prefix}{targets}"


def _kind_names(kinds: dict[ProposalKind, None], every: str) -> str:
    if len(kinds) == len(ProposalKind):
        return every
    return "·".join(PROPOSAL_KIND_LABELS[kind] for kind in kinds)
