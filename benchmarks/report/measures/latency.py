"""층 0 지연 지표입니다."""

from benchmarks.experiment.definition import Workflow
from benchmarks.report.measures.measure import Measure

__all__ = ["latency_measure"]


_LATENCY = {
    Workflow.CHAT: "채팅 첫 토큰 p95",
    Workflow.ANALYSIS: "분석 섹션 지연 p95",
    Workflow.LIVE: "실시간 cycle 지연 p95",
    Workflow.MEETING_RELATION: "회의 관계 영역 지연 p95",
    Workflow.MEETING_EVALUATION: "회의 평가 영역 지연 p95",
    Workflow.MEETING_SUMMARY: "회의 요약 영역 지연 p95",
    Workflow.SUMMARY_LOSS: "요약 손실 경로 지연 p95",
    Workflow.PROJECT_RELATION: "프로젝트 관계 지연 p95",
    Workflow.PROJECT_SUMMARY: "프로젝트 개념 요약 지연 p95",
}


_LATENCY_GAP = {
    Workflow.CHAT: "녹음 transport 가 응답 전체를 받은 뒤 넘겨 first_token_ms 가 생성 끝까지 밀림",
    Workflow.ANALYSIS: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.LIVE: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.MEETING_RELATION: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.MEETING_EVALUATION: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.MEETING_SUMMARY: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.SUMMARY_LOSS: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.PROJECT_RELATION: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
    Workflow.PROJECT_SUMMARY: "기록에 지연 표본이 없음(adapter 가 남기지 않음)",
}
"""자리마다 지연을 못 재는 이유입니다. 재려면 스트리밍 전달 시점을 보존하는 transport 와 adapter 계측이 필요합니다."""


def latency_measure(workflow: Workflow, mode: str) -> Measure:
    """spec 층 0 의 지연 p95 입니다. 이 하네스가 충실히 잴 수 없어 셋 다 사유를 붙인 결측입니다.

    **채팅 첫 토큰도 계산하지 않습니다.** 녹음·실황 transport 가 응답 전체를 받은 뒤 SDK 에 넘겨, 기록된
    `first_token_ms` 에 뒤 토큰 생성 시간이 섞입니다. 그대로 재면 답이 길어진 것을 반응이 느려진 것으로 판정합니다.
    """
    name = _LATENCY[workflow]
    if mode == "replay":
        return Measure(name, 0, "ms", None, 0, 0, "재생")
    return Measure(name, 0, "ms", None, 0, 0, _LATENCY_GAP[workflow])
