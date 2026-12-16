"""등급 판정자에게 보이는 문장과 라벨입니다. 언어마다 `resources/<언어>/judge.yaml` 한 장입니다."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, create_model, field_validator

from benchmarks.grading.models.rubric import GATES, FixTag, GateAnswer, Judgment, judge_resources
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

__all__ = ["JudgeText", "LiveSubjectText", "MeetingSubjectText", "load_judge_text"]


class LiveSubjectText(BaseModel):
    """실시간 배치 하나를 판정 단위로 풀 때 맥락과 산출에 끼우는 문구입니다.

    `judge.yaml` 한 장의 한 절이라 그 장을 읽는 `JudgeText` 옆에 둡니다.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    before: str
    batch: str
    nothing: str
    no_changes: str
    dropped: str
    """`{count}` 자리에 계약을 어겨 버린 출력 수가 들어갑니다."""

    evidence: str
    unknown_speaker: str


class MeetingSubjectText(BaseModel):
    """회의 요약 하나를 판정 단위로 풀 때 맥락 머리와 산출 머리에 끼우는 문구입니다.

    `{이름}` 자리는 판정 단위를 푸는 쪽이 채웁니다. 닫힘 사유(`CloseReason`)는 값 그대로 싣습니다.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposals: str
    transcript: str
    agendas: str
    agenda: str
    """`{ordinal}`·`{title}` 자리에 안건 순번과 제목이 들어갑니다."""

    decision: str
    referenced: str
    """`{proposals}` 자리에 참조한 명제 번호들이 들어갑니다."""

    outside_proposal: str
    """`{id}` 자리에 입력에 없는 명제 id 가 들어갑니다."""

    closed: str
    """`{reason}` 자리에 닫힘 사유가 들어갑니다."""

    nothing: str
    unknown_speaker: str
    proposal_kinds: dict[str, str]
    """`ProposalKind` 이름 → 판정자에게 보이는 종류 이름입니다."""

    @field_validator("proposal_kinds")
    @classmethod
    def _every_kind(cls, labels: dict[str, str]) -> dict[str, str]:
        return _every(ProposalKind, labels)

    def kind(self, kind: ProposalKind) -> str:
        return self.proposal_kinds[kind.name]


class ChatSubjectText(BaseModel):
    """채팅 턴 하나를 판정 단위로 풀 때 맥락 머리와 산출 머리에 끼우는 문구입니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    earlier: str
    evidence: str
    tools: str
    question: str
    answer: str
    waiting: str
    """승인 대기로 끝난 턴의 산출 끝에 붙는 머리입니다."""

    nothing: str


class JudgeText(BaseModel):
    """판정자 지시의 문장 틀과, 내부 값(`FixTag`·`GateAnswer`)마다 판정자가 쓰는 라벨입니다.

    라벨이 내부 값과 같으면(한국어) 판정자 스키마도 `Judgment` 그대로라 녹음 키가 바뀌지 않습니다.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    intro: str
    grades_heading: str
    baseline_heading: str
    answer: str
    quality_checks: str
    gates: str
    subject: str
    label_separator: str
    decisions_reason: str
    """결정 모델 판정의 이유 칸입니다. 결정 모델은 이유를 내지 않고, 빈 문자열이면 이유를 못 받은 판정과 구분되지 않습니다."""

    live_subject: LiveSubjectText
    meeting_subject: MeetingSubjectText
    chat_subject: ChatSubjectText
    fix_tags: dict[str, str]
    """`FixTag` 이름 → 라벨입니다."""

    gate_answers: dict[str, str]
    """`GateAnswer` 이름 → 라벨입니다."""

    @field_validator("fix_tags")
    @classmethod
    def _every_tag(cls, labels: dict[str, str]) -> dict[str, str]:
        return _every(FixTag, labels)

    @field_validator("gate_answers")
    @classmethod
    def _every_answer(cls, labels: dict[str, str]) -> dict[str, str]:
        return _every(GateAnswer, labels)

    def tag_labels(self) -> list[str]:
        return [self.fix_tags[tag.name] for tag in FixTag]

    def answer_labels(self) -> list[str]:
        return [self.gate_answers[answer.name] for answer in GateAnswer]

    def wire_model(self) -> type[Judgment]:
        """판정자에게 넘길 답 모양입니다. 라벨이 내부 값과 다를 때만 라벨을 받는 모양을 새로 만듭니다."""
        if self._labels_are_values():
            return Judgment
        tags = StrEnum("FixTagLabel", {tag.name: self.fix_tags[tag.name] for tag in FixTag})  # type: ignore[misc]
        answers = StrEnum(  # type: ignore[misc]
            "GateAnswerLabel", {a.name: self.gate_answers[a.name] for a in GateAnswer}
        )
        fields: dict[str, Any] = {"fix_tag": (tags, ...)}
        fields |= dict.fromkeys(GATES, (answers | None, None))
        return create_model("Judgment", __base__=Judgment, **fields)

    def to_judgment(self, raw: Mapping[str, Any]) -> Judgment:
        """판정자가 라벨로 낸 답을 내부 값의 `Judgment` 로 옮깁니다."""
        tags = {self.fix_tags[tag.name]: tag.value for tag in FixTag}
        answers = {self.gate_answers[a.name]: a.value for a in GateAnswer}
        moved = {
            key: str(value) if isinstance(value, StrEnum) else value for key, value in raw.items()
        }
        if isinstance(tag := moved.get("fix_tag"), str):
            moved["fix_tag"] = tags.get(tag, tag)
        for gate in GATES:
            if isinstance(answer := moved.get(gate), str):
                moved[gate] = answers.get(answer, answer)
        return Judgment.model_validate(moved)

    def _labels_are_values(self) -> bool:
        return all(self.fix_tags[t.name] == t.value for t in FixTag) and all(
            self.gate_answers[a.name] == a.value for a in GateAnswer
        )


def _every(kind: type[StrEnum], labels: dict[str, str]) -> dict[str, str]:
    """값마다 라벨이 하나씩 있고 서로 다른지 봅니다. 겹치면 판정이 조용히 다른 값으로 옮겨집니다."""
    if missing := sorted(set(kind.__members__) - labels.keys()):
        raise ValueError(f"{kind.__name__} 라벨이 빠졌습니다: {missing}")
    if len(set(labels.values())) != len(labels):
        raise ValueError(f"{kind.__name__} 라벨이 겹칩니다: {sorted(labels.values())}")
    return labels


def load_judge_text(language: Language) -> JudgeText:
    raw = yaml.safe_load((judge_resources(language) / "judge.yaml").read_text("utf-8"))
    return JudgeText.model_validate(raw)
