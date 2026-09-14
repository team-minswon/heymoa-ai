"""연구 보고서의 재현·한계 절입니다. 결과를 다시 만들 근거와 이 결과로 말할 수 없는 것을 싣습니다."""

from typing import Any

from benchmarks.experiment.definition import Kind
from benchmarks.report.publication.contents import NOT_RECORDED, Publication, to_record_text

__all__ = ["limit_lines", "reproduction_lines"]


_COMMAND = "uv run python -m benchmarks"


_JUDGE_MODE = {
    "record": "판정자 응답을 폴더 녹음(`judge-cassettes/`)에 남김",
    "replay": "판정자 응답을 폴더 녹음에서 재생함",
}
"""manifest `judge_mode` 입니다. 비었으면 채점하지 않았거나 필드가 생기기 전의 기록입니다."""


_FED = {
    frozenset({True}): "앞 명제를 다음 스냅숏에 실었습니다",
    frozenset({False}): "앞 명제를 다음 스냅숏에 싣지 않았습니다",
    frozenset({True, False}): "기록에 따라 앞 명제를 싣기도 하고 싣지 않기도 했습니다",
}


def reproduction_lines(publication: Publication) -> list[str]:
    side = publication.candidate
    sources = publication.sources
    options = "".join(
        f" --{flag} {path.name}"
        for flag, path in (("baseline", sources.baseline), ("verification", sources.verification))
        if path is not None
    )
    record = side.record
    judge_usage = ((side.grading or {}).get("usage") or {}).get("judge") or {}
    return [
        "## 재현",
        "",
        f"- 보고서 다시 만들기: `{_COMMAND} publish {side.folder.name}{options}`",
        f"- 산출 재생: `{_COMMAND} run {side.folder.name}/definition.yaml --mode replay`",
        f"- 제품 비용: {_cost(record.usage.get('product') or {})}",
        f"- 판정자 비용: {_cost(judge_usage)}",
        f"- 제품 응답 모델: {_served_models(record.served)}",
        f"- 판정자 응답 모델: {_served_models(record.judge_served)}",
        *_storage(side.storage),
        "",
        "| 수준 | 근거 |",
        "|---|---|",
        f"| 보고서 재생성 | 결과 폴더 지문 `{side.fingerprint}` |",
        f"| 재채점 | {_JUDGE_MODE.get(record.judge_mode) or to_record_text(record.judge_mode)} |",
        f"| 산출 재생 | 코드 커밋 {to_record_text(record.code_rev)} · 카세트 지문 {to_record_text(record.cassette_hash)} "
        f"· 데이터셋 지문 {to_record_text(record.dataset_fingerprint)} |",
        "| 재측정 | 반복 회차 기록 없음. 재측정 안 함 |",
        "",
    ]


def _served_models(served: list[dict[str, str]]) -> str:
    listed = ", ".join(f"{each.get('model')} ({each.get('provider')})" for each in served)
    return listed or NOT_RECORDED


def _storage(receipt: dict[str, Any] | None) -> list[str]:
    """보관 영수증입니다. 결과 폴더는 git 에 없어서 올린 키와 객체 버전이 결과를 되받는 근거입니다."""
    if receipt is None:
        return ["- 원격 보관: 원격 보관 안 함"]
    if not receipt.get("remote"):
        return [f"- 원격 보관: 원격 보관 안 함 — {receipt.get('reason') or NOT_RECORDED}"]
    objects = receipt.get("objects") or []
    return [
        f"- 원격 보관: `{receipt.get('bucket')}` · 올린 시각 {receipt.get('uploaded_at') or NOT_RECORDED} "
        f"· 못 올린 키 {len(receipt.get('failed') or [])}건",
        "",
        "| 키 | 객체 버전 |",
        "|---|---|",
        *(f"| {each.get('key')} | {each.get('version_id') or NOT_RECORDED} |" for each in objects),
    ]


def limit_lines(publication: Publication) -> list[str]:
    return [
        "## 한계",
        "",
        *_limit_notes(publication),
        "",
        "| 실행 안 한 자리 | 사유 |",
        "|---|---|",
        *(f"| {workflow} | {reason} |" for workflow, reason in publication.not_executed),
        "",
    ]


def _limit_notes(publication: Publication) -> list[str]:
    side = publication.candidate
    experiment = side.experiment
    missing = [line.candidate.name for line in publication.lines if line.candidate.value is None]
    notes = [
        f"- 표본 언어: {publication.measured.language}",
        f"- 값이 없는 지표: {', '.join(missing) or '없음'} (사유는 관측 표)",
    ]
    if side.record.dataset_origin == "samples":
        notes.append("- 데이터셋 본문이 아니라 샘플로 물러선 표본입니다")
    if side.record.code_dirty:
        notes.append("- 미커밋 변경이 있는 코드로 돌았습니다")
    if experiment.kind is Kind.PROBE:
        notes.append("- 탐색 실험이라 판정에 쓰지 않습니다")
    if publication.baseline is not None and not (
        publication.baseline.record.dataset_fingerprint and side.record.dataset_fingerprint
    ):
        notes.append("- 두 결과가 같은 표본인지 데이터셋 지문으로 확인하지 못했습니다")
    if side.ledger_fed:
        notes.append(
            f"- 실시간 원장은 heymoa-server 의 적용 규칙을 흉내 낸 근사입니다. {_FED[side.ledger_fed]}"
        )
    return notes


def _cost(usage: dict[str, object]) -> str:
    if not usage:
        return NOT_RECORDED
    return f"실비 {usage.get('actual_usd', NOT_RECORDED)} · 추정 {usage.get('estimated_usd', NOT_RECORDED)}"
