"""회의 요약(SUMMARY)의 구조화 출력입니다.

명제는 종류 라벨(`D1`), 관계는 클러스터 표 안의 번호(`R1` 의 1), 클러스터는 순번으로 가리킵니다.
개수·길이 상한은 정책(`SummaryLimits`)이 정하므로 스키마는 정책값으로 만듭니다 — 상한을 코드에
박으면 eval 로 조일 때 배포해야 합니다. enum 필드에 `Field(description=…)` 을 달지 않습니다
(`meeting.py` 와 같은 이유).
"""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, create_model

from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSentenceDraft,
    ParagraphDraft,
    SentenceDraft,
    SummaryDrafts,
)
from heymoa.application.policies.meeting_analysis import SummaryLimits
from heymoa.infrastructure.agent.analysis.outputs.meeting import ProposalLabel

__all__ = ["SummaryOutput", "build_summary_output"]

STRICT = ConfigDict(extra="forbid")


class ClusterSentenceOutput(BaseModel):
    """회의 전체를 말하는 문장 하나입니다. 어느 클러스터를 말하는지 순번을 하나 이상 적습니다."""

    model_config = STRICT
    text: StrictStr
    clusters: list[StrictInt] = Field(description="이 문장이 말하는 클러스터의 ordinal")


class SentenceOutput(BaseModel):
    """단락 문장 하나입니다. 이 클러스터의 명제 라벨을 하나 이상 적고, 관계를 말하면 그 번호를 적습니다."""

    model_config = STRICT
    text: StrictStr
    proposals: list[ProposalLabel] = Field(description="문장이 말하는 명제의 label. 예: D1·T2·I1")
    relations: list[StrictInt] = Field(description="문장이 말하는 관계의 number. 없으면 빈 목록")


class ParagraphOutput(BaseModel):
    """단락 하나입니다. cluster 는 그 단락이 말하는 묶음의 ordinal 이고, split 이 true 인 묶음에는
    주제마다 단락을 하나씩 둘 이상 씁니다. topic 은 단락마다 한 줄이며 어느 것을 화면에 쓸지는 코드가 고릅니다."""

    model_config = STRICT
    cluster: StrictInt
    topic: StrictStr
    sentences: list[SentenceOutput]


class SummaryOutput(BaseModel):
    """회의 요약입니다. headline 은 timeline 용 한 줄, lead 는 회의 전체, paragraphs 는 묶음마다 하나
    (split 이 true 인 묶음은 주제마다 하나)입니다."""

    model_config = STRICT
    headline: ClusterSentenceOutput
    lead: list[ClusterSentenceOutput]
    paragraphs: list[ParagraphOutput]

    def to_drafts(self) -> SummaryDrafts:
        """라벨·번호 그대로 옮깁니다. 해석과 검증은 application 의 `screen_summary` 몫입니다."""
        return SummaryDrafts(
            ClusterSentenceDraft(self.headline.text, tuple(self.headline.clusters)),
            tuple(ClusterSentenceDraft(s.text, tuple(s.clusters)) for s in self.lead),
            tuple(
                ParagraphDraft(p.cluster, p.topic, _sentences(p.sentences)) for p in self.paragraphs
            ),
        )


def _sentences(items: list[SentenceOutput]) -> tuple[SentenceDraft, ...]:
    return tuple(SentenceDraft(s.text, tuple(s.proposals), tuple(s.relations)) for s in items)


def build_summary_output(limits: SummaryLimits) -> type[SummaryOutput]:
    """정책의 상한을 스키마에 실은 출력 모델을 만듭니다. 이름은 고정이라 게이트웨이 캐시가 갈리지 않습니다."""
    sentence = create_model(
        "SentenceOutput",
        __base__=SentenceOutput,
        text=(StrictStr, Field(max_length=limits.max_sentence_characters)),
    )
    paragraph = create_model(
        "ParagraphOutput",
        __base__=ParagraphOutput,
        sentences=(list[sentence], Field(max_length=limits.max_paragraph_sentences)),
    )
    lead = create_model(
        "LeadSentenceOutput",
        __base__=ClusterSentenceOutput,
        text=(StrictStr, Field(max_length=limits.max_sentence_characters)),
    )
    headline = create_model(
        "HeadlineOutput",
        __base__=ClusterSentenceOutput,
        text=(StrictStr, Field(max_length=limits.max_headline_characters)),
    )
    return create_model(
        "SummaryOutput",
        __base__=SummaryOutput,
        headline=(headline, ...),
        lead=(list[lead], Field(max_length=limits.max_lead_sentences)),
        paragraphs=(list[paragraph], ...),
    )
