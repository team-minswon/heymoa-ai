"""보고서를 마크다운으로 씁니다. 시각을 안 넣습니다 — 같은 입력이면 바이트까지 같아야 합니다."""

from typing import Any

from benchmarks.report.compare import Report
from benchmarks.report.metrics import Measure, Measured

__all__ = ["render_markdown"]


def render_markdown(report: Report) -> str:
    """관측 표, 해석, 판정자 검증, 실행 안 한 자리 순서입니다."""
    status = "미해석" if report.uninterpreted else "해석됨"
    parts = [
        f"# {report.candidate.run} 비교 보고서 ({status})",
        "",
        _head("기준선", report.baseline),
        _head("후보", report.candidate),
        "",
        "## 관측",
        "",
        "| 지표 | 층 | 단위 | 기준선 | 후보 | 판정 | 분모 | 결측 | 사유 | 구간 출처 |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *(
            f"| {line.candidate.name} | {line.candidate.layer} | {line.candidate.unit} "
            f"| {_value(line.baseline)} | {_value(line.candidate)} | {line.verdict} "
            f"| {line.candidate.valid} | {line.candidate.missing} | {line.candidate.reason or '—'} "
            f"| {line.source or '—'} |"
            for line in report.lines
        ),
        "",
        "## 해석",
        "",
        *_interpretation(report),
        "",
        "## 판정자 검증",
        "",
        *_judge_check(report.candidate),
        "",
        "## 실행 안 한 자리",
        "",
        "| 자리 | 사유 |",
        "|---|---|",
        *(f"| {workflow} | {reason} |" for workflow, reason in report.not_executed),
        "",
    ]
    return "\n".join(parts)


def _head(label: str, measured: Measured) -> str:
    changed = f" (초기값에서 바꿈: {measured.bands_reason})" if measured.bands_reason else ""
    return (
        f"- {label}: `{measured.folder}` · {measured.workflow} · {measured.dataset} "
        f"· 모드 {measured.mode} · 표본 언어 {measured.language} "
        f"· 구간 `{measured.bands}`{changed} · 판정자 {measured.verification}"
    )


def _value(measure: Measure) -> str:
    return "—" if measure.value is None else f"{measure.value:.4g}"


def _interpretation(report: Report) -> list[str]:
    caution = [line.candidate.name for line in report.lines if line.verdict == "주의"]
    if not caution:
        return ["주의 구간에 든 지표가 없습니다."]
    return [
        f"- {name}: {report.notes[name]}" if name in report.notes else f"- {name}: **미해석**"
        for name in caution
    ]


_REACTION = {True: "반응", False: "못 잡음", None: "해당 없음"}


def _judge_check(measured: Measured) -> list[str]:
    """후보 폴더의 판정자 검증입니다. 못 잡은 주입을 숨기지 않으려고 주입마다 한 줄을 씁니다."""
    check = measured.judge_check
    if check is None:
        return ["판정자를 검증하지 않았습니다."]
    anchors: list[dict[str, Any]] = check.get("anchors", [])
    passed = sum(1 for anchor in anchors if anchor.get("passed"))
    lines = [
        f"- 상태: {measured.verification} · 판정자 `{check.get('judge_model', '—')}`",
        f"- 잡음 바닥: {_number(check.get('noise_floor'))} (천장 {_number(check.get('noise_ceiling'))})",
        f"- 앵커: {passed}/{len(anchors)} 재현" if anchors else "- 앵커: 없음",
    ]
    if check.get("stopped_by"):
        lines.append(f"- 멈춤: {check['stopped_by']}")
    lines += ["", "| 주입 | 단위 | 원래 평균 | 주입 평균 | 반응 |", "|---|---|---|---|---|"]
    lines += [
        f"| {row['name']} | {row['units']} | {_number(row['baseline_mean'])} "
        f"| {_number(row['injected_mean'])} | {_REACTION[row['reacted']]} |"
        for row in check.get("injections", [])
    ]
    lines += [
        f"| {name} | — | — | — | 안 넣음: {reason} |"
        for name, reason in check.get("not_injected", [])
    ]
    return lines


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"
