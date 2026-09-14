"""두 보고서가 같이 싣는 절과 칸입니다. 같은 입력이면 바이트까지 같아야 해서 시각을 넣지 않습니다."""

from typing import Any

from benchmarks.grading.verification.state import CheckStatus, VerificationState
from benchmarks.report.comparison.alignment import Alignment
from benchmarks.report.measures.measure import Measure, Measured
from benchmarks.report.measures.quality import JUDGED_MEASURES

__all__ = ["difference_table", "judge_check_lines", "to_value_text"]


def difference_table(alignment: Alignment) -> list[str]:
    """두 결과가 다른 칸의 표입니다. 비교 보고서와 연구 보고서가 같은 표를 싣습니다."""
    if not alignment.differences:
        return ["코드 커밋·프롬프트·정책·모델 설정이 같습니다."]
    return [
        "| 항목 | 기준선 | 후보 | 선언 밖 |",
        "|---|---|---|---|",
        *(
            f"| {item.field} | `{item.baseline or '—'}` | `{item.candidate or '—'}` "
            f"| {'—' if item.declared else '**예**'} |"
            for item in alignment.differences
        ),
    ]


def to_value_text(measure: Measure) -> str:
    """지표 값 한 칸입니다. 값이 없으면 줄표입니다."""
    return "—" if measure.value is None else f"{measure.value:.4g}"


def judge_check_lines(measured: Measured) -> list[str]:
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
    lines += _check_lines(check, measured.verification)
    if check.get("stopped_by"):
        lines.append(f"- 멈춤: {check['stopped_by']}")
    lines += ["", "| 주입 | 단위 | 원래 평균 | 주입 평균 | 반응 |", "|---|---|---|---|---|"]
    lines += [
        f"| {row['name']} | {row['units']} | {_number(row['baseline_mean'])} "
        f"| {_number(row['injected_mean'])} | {_verdict_text(row)} |"
        for row in check.get("injections", [])
    ]
    return lines


def _check_lines(check: dict[str, Any], state: str) -> list[str]:
    """검증마다 통과했는지와, 검증됨이 아니면 채택 판단에서 뺄 판정자 지표입니다."""
    results: list[dict[str, Any]] = check.get("checks", [])
    lines = [f"- 검증별: {' · '.join(_check_text(item) for item in results)}"] if results else []
    if state in (VerificationState.PARTIAL, VerificationState.UNVERIFIED):
        lines.append(f"- 채택 판단에서 뺄 지표: {', '.join(JUDGED_MEASURES)}")
    return lines


def _check_text(item: dict[str, Any]) -> str:
    text = f"{item['kind']} {item['status']}"
    return text if item["status"] == CheckStatus.PASSED else f"{text}({item['detail']})"


def _verdict_text(injection: dict[str, Any]) -> str:
    """주입 판정과, 해당 없음이면 그 까닭입니다. 판정을 적지 않은 옛 검증은 줄표입니다."""
    verdict = injection.get("verdict", "—")
    reason = injection.get("reason")
    return f"{verdict}: {reason}" if reason else verdict


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"
