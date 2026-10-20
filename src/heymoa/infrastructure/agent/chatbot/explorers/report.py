"""탐색 agent 가 끝에 내는 구조화된 발견과, 그것을 오케스트레이터가 읽을 글로 옮기는 자리입니다.

발견은 보고 도구(`report_findings`)의 인자로 받습니다. 도구 호출을 끝내는 신호로 쓰면 보고를 받으려고
모델을 한 번 더 부르지 않아도 됩니다. 스키마는 strict 라 모양은 provider 가 맞추고, 뜻은 여기서 항목
단위로 봅니다 — 근거 번호가 없거나 이 대화에 없는 번호만 단 발견은 그 항목만 버리고 턴은 잇습니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.messages import AIMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from heymoa.application.services.chat.chat_references import ChatReferences

__all__ = [
    "REPORT_TOOL",
    "FindingOutput",
    "ParsedReport",
    "ReportOutput",
    "find_report",
    "parse_report",
    "render_report",
    "report_tool",
]

REPORT_TOOL = "report_findings"

_STRICT = ConfigDict(extra="forbid")


class FindingOutput(BaseModel):
    """찾은 사실 하나입니다. 근거 번호가 붙은 것만 받습니다."""

    model_config = _STRICT

    target: Literal["meeting", "proposal", "transcript", "knowledge", "workspace"]
    certainty: Literal["confirmed", "partial", "not_found"] = Field(
        description=(
            "confirmed는 근거로 확인한 사실, partial은 사실의 일부만 확인한 경우입니다. "
            "not_found는 정상적으로 읽은 범위에서 찾지 못한 경우에만 씁니다. "
            "읽기 실패·접근 불가·색인 부재는 not_found가 아니며 missing에 남깁니다."
        )
    )
    fact: str = Field(
        description="찾은 사실 한 줄입니다. 근거에 적힌 날짜·이름·값을 그대로 씁니다."
    )
    refs: list[str] = Field(
        description=(
            '이 사실을 뒷받침하는 근거 번호입니다. 예: ["N3", "D1"]. 번호 없는 사실은 적지 않습니다. '
            "target 이 workspace 인 발견만 번호가 없으면 비웁니다."
        )
    )
    meeting: str = Field(
        description="어느 회의인지 번호와 제목입니다. 예: N3 출시 회의. 아니면 빈 문자열."
    )
    when: str = Field(description="발언 시각이나 날짜입니다. 예: 10:12. 모르면 빈 문자열.")
    previous: str = Field(description="번복된 것이면 바뀌기 전 값입니다. 아니면 빈 문자열.")
    chain: str = Field(
        description=(
            "이 사실에 닿은 경로 한 줄입니다. 무엇을 찾고 무엇을 열어 확인했는지입니다. "
            "예: D3 2판 → 41:20 발언으로 확인. 바로 확인했으면 빈 문자열."
        )
    )


class ReportOutput(BaseModel):
    """탐색을 마치며 보고합니다. 이 호출이 탐색의 끝입니다.

    target 은 그 사실을 어디서 찾았나(meeting 회의 분석, proposal 명제, transcript 전사 발언,
    knowledge 승인 지식, workspace 워크스페이스의 지금 상태)이고 certainty 는 confirmed(확인함)·partial(일부만 확인)·not_found(정상적으로 읽은 범위에서 못 찾음)입니다.
    """

    model_config = _STRICT

    findings: list[FindingOutput] = Field(
        description="실제 근거로 확인한 사실만 적습니다. 확인한 사실이 없으면 빈 목록입니다."
    )
    headline: str = Field(
        description=(
            "사용자 화면에 서는, 찾은 사실의 결론 한 줄입니다. 40자 이하, 번호 없이 회의는 제목으로 씁니다. "
            "승인·보류·다음에 할 일 같은 판단은 쓰지 않습니다. "
            "예: 러너 월 예산은 견적이 안 와서 아직 미정이에요"
        )
    )
    searched: str = Field(
        description=(
            "어디까지 읽었는지와 응답에 실제 남은 페이지가 있으면 그 존재를 적습니다. "
            "다음 페이지를 읽지 않았다는 말로 남은 페이지의 존재를 대신하지 않습니다. "
            "한 페이지 제한 요청이면 그 범위만 확인하며, 뒤의 자료를 새 missing으로 만들지 않습니다."
        )
    )
    missing: list[str] = Field(
        description=(
            "사용자의 원 질문에서 요구했지만 확인하지 못한 답 항목과 이유입니다. "
            "요청하지 않은 선정 근거·상세·이력이나 자료의 빈 칸은 적지 않습니다. "
            "정상 조회에서 못 찾음, 읽기 실패, 접근 불가, "
            "일부 확인을 구분합니다. 실패한 질문을 findings의 not_found로 옮기지 않습니다. "
            "다 확인했으면 빈 목록입니다."
        )
    )
    exhausted: bool = Field(
        description="못 찾은 하위 질문이 있어도 더 찾을 곳이 없다고 판단했으면 true 입니다."
    )


def report_tool() -> dict[str, Any]:
    """모델에게 바인딩할 보고 도구입니다. strict 스키마라 칸이 빠지거나 더해지지 않습니다."""
    tool = convert_to_openai_tool(ReportOutput, strict=True)
    tool["function"]["name"] = REPORT_TOOL
    return tool


_TARGETS = {
    "meeting": "회의 분석",
    "proposal": "명제",
    "transcript": "전사",
    "knowledge": "승인 지식",
    "workspace": "워크스페이스",
}
_CERTAINTY = {
    "confirmed": "확인됨",
    "partial": "일부 확인",
    "not_found": "확인 범위에서 못 찾음",
}


@dataclass(frozen=True, slots=True)
class ParsedReport:
    findings: tuple[FindingOutput, ...]
    headline: str
    searched: str
    missing: tuple[str, ...]
    exhausted: bool
    dropped: int
    """근거 번호가 없거나, 이 대화에 없는 번호만 달았거나, 모양이 틀려 버린 발견 수입니다."""


def find_report(message: object) -> Mapping[str, Any] | None:
    """이 응답이 보고했으면 그 인자입니다."""
    if not isinstance(message, AIMessage):
        return None
    call = next((each for each in message.tool_calls if each["name"] == REPORT_TOOL), None)
    return call["args"] if call is not None else None


def parse_report(args: Mapping[str, Any], references: ChatReferences) -> ParsedReport:
    """항목마다 따로 읽습니다. 틀린 항목은 그 항목만 버리고, 번호표에 없는 번호는 떼어 냅니다.

    남은 발견이 없으면 사용자용 결론도 버립니다. 근거가 모두 빠진 결론을 화면에 사실처럼 세우지 않습니다.
    """
    raw = args.get("findings")
    items = raw if isinstance(raw, list) else []
    kept: list[FindingOutput] = []
    for item in items:
        finding = _finding(item, references)
        if finding is not None:
            kept.append(finding)
    missing = args.get("missing")
    return ParsedReport(
        findings=tuple(kept),
        headline=" ".join(str(args.get("headline") or "").split()) if kept else "",
        searched=str(args.get("searched") or ""),
        missing=tuple(str(each) for each in missing if str(each).strip())
        if isinstance(missing, list)
        else (),
        exhausted=args.get("exhausted") is True,
        dropped=len(items) - len(kept),
    )


def _finding(item: object, references: ChatReferences) -> FindingOutput | None:
    try:
        finding = FindingOutput.model_validate(item)
    except ValidationError:
        return None
    refs = [ref.strip().strip("[]").upper() for ref in finding.refs]
    known = [ref for ref in dict.fromkeys(refs) if references.resolves(ref)]
    # 워크스페이스의 지금 상태(할 일·멤버)는 번호표에 없습니다. 그 발견만 번호 없이 받습니다.
    unnumbered = finding.target == "workspace"
    if not finding.fact.strip() or (not known and not unnumbered):
        return None
    return finding.model_copy(update={"refs": known})


def render_report(label: str, report: ParsedReport) -> str:
    """오케스트레이터가 읽는 발견입니다. 발견 하나가 한 줄이고, 근거 번호를 답에 옮겨 쓸 표식 모양으로 답니다.

    결론에 닿은 경로(`chain`)를 줄 끝에 달아, 오케스트레이터가 어떻게 확인했는지를 답의 근거 설명에 씁니다.
    """
    lines = [f"# {label} 결과"]
    if report.searched:
        lines.append(f"찾아본 범위: {report.searched}")
    lines.append(
        f"추가 경로 소진 판단: {'예' if report.exhausted else '아니요'} "
        "(이번 탐색 범위의 판단이며, 전체 자료의 부재나 추가 조회 의무를 뜻하지 않습니다)"
    )
    lines += [_line(each) for each in report.findings] or ["- (근거가 붙은 발견이 없습니다)"]
    if report.missing:
        lines += ["못 찾은 것:", *(f"- {each}" for each in report.missing)]
    if report.dropped:
        lines.append(f"(근거 번호가 없거나 틀려 버린 발견 {report.dropped}개)")
    return "\n".join(lines)


def _line(finding: FindingOutput) -> str:
    marks = "".join(f"[{ref}]" for ref in finding.refs)
    where = " · ".join(part for part in (finding.meeting, finding.when) if part)
    tail = f" ({where})" if where else ""
    before = f" · 이전 값: {finding.previous}" if finding.previous else ""
    path = f" · 경로: {finding.chain}" if finding.chain.strip() else ""
    head = f"{_CERTAINTY[finding.certainty]}·{_TARGETS[finding.target]}"
    return f"- [{head}] {finding.fact}{marks}{tail}{before}{path}"
