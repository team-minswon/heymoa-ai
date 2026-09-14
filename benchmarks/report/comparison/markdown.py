"""비교 보고서를 마크다운으로 씁니다. 시각을 안 넣습니다 — 같은 입력이면 바이트까지 같아야 합니다."""

from benchmarks.report.comparison.alignment import Alignment
from benchmarks.report.comparison.compare import Report
from benchmarks.report.measures.measure import Measured
from benchmarks.report.sections import difference_table, judge_check_lines, to_value_text

__all__ = ["render_markdown"]


def render_markdown(report: Report) -> str:
    """관측 표, 해석, 판정자 검증, 실행 안 한 자리 순서입니다."""
    parts = [
        *_head_lines(report),
        "## 관측",
        "",
        *_observation_lines(report),
        "",
        "## 해석",
        "",
        *_interpretation(report),
        "",
        "## 판정자 검증",
        "",
        *judge_check_lines(report.candidate),
        "",
        "## 실행 안 한 자리",
        "",
        "| 자리 | 사유 |",
        "|---|---|",
        *(f"| {workflow} | {reason} |" for workflow, reason in report.not_executed),
        "",
    ]
    return "\n".join(parts)


def _head_lines(report: Report) -> list[str]:
    status = "미해석" if report.uninterpreted_measures else "해석됨"
    return [
        f"# {report.candidate.run} 비교 보고서 ({status})",
        "",
        _head("기준선", report.baseline),
        _head("후보", report.candidate),
        *_undeclared_difference_lines(report.alignment),
        "",
        "## 두 결과의 차이",
        "",
        *_differences(report.alignment),
        "",
    ]


def _observation_lines(report: Report) -> list[str]:
    return [
        "| 지표 | 층 | 단위 | 기준선 | 후보 | 판정 | 분모 | 결측 | 사유 | 구간 출처 |",
        "|---|---|---|---|---|---|---|---|---|---|",
        *(
            f"| {line.candidate.name} | {line.candidate.layer} | {line.candidate.unit} "
            f"| {to_value_text(line.baseline)} | {to_value_text(line.candidate)} | {line.verdict} "
            f"| {line.candidate.valid} | {line.candidate.missing} | {line.candidate.reason or '—'} "
            f"| {line.source or '—'} |"
            for line in report.lines
        ),
    ]


def _head(label: str, measured: Measured) -> str:
    changed = f" (초기값에서 바꿈: {measured.bands_reason})" if measured.bands_reason else ""
    return (
        f"- {label}: `{measured.folder}` · {measured.workflow} · {measured.dataset} "
        f"· 모드 {measured.mode} · 표본 언어 {measured.language} "
        f"· 구간 `{measured.bands}`{changed} · 판정자 {measured.verification}"
    )


def _undeclared_difference_lines(alignment: Alignment) -> list[str]:
    fields = [difference.field for difference in alignment.undeclared_differences]
    if not fields:
        return []
    return [f"- **선언 밖 차이**: {', '.join(fields)} (선언한 변수 {alignment.variable})"]


def _differences(alignment: Alignment) -> list[str]:
    head = f"데이터셋 지문 `{alignment.dataset_fingerprint[:12] or '없음'}` 이 같은 두 결과입니다."
    return [head, "", *difference_table(alignment)]


def _interpretation(report: Report) -> list[str]:
    caution = [line.candidate.name for line in report.lines if line.verdict == "주의"]
    if not caution:
        return ["주의 구간에 든 지표가 없습니다."]
    return [
        f"- {name}: {report.notes[name]}" if name in report.notes else f"- {name}: **미해석**"
        for name in caution
    ]
