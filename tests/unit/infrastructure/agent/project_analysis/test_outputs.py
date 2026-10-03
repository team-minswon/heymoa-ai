from dataclasses import replace

import pytest
from pydantic import ValidationError
from tests.unit.application.project_analysis import test_values as values

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto, ProjectSnapshotDto
from heymoa.application.dto.project_analysis.summary import ApprovedSourceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.project_analysis.references import (
    SummaryReading,
    to_summary_reading,
)
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.outputs.project_summary import SummaryOutput

snapshot = values.snapshot


def _read(output: SummaryOutput, project: ProjectSnapshotDto) -> SummaryReading:
    return to_summary_reading(project, output.to_draft())


def test_요약의_승인_출처는_실제_항목과_근거로_복원됩니다(snapshot: ProjectSnapshotDto) -> None:
    output = SummaryOutput.model_validate(
        {
            "statements": [
                {
                    "section": "DIRECTION",
                    "title": "현재 방향",
                    "explanation": "원본 기준 설명",
                    "sources": [{"type": "APPROVED", "number": 1, "revision": 1, "evidence": [1]}],
                }
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )
    assert _read(output, snapshot).result.statements[0].sources == (
        ApprovedSourceDto(snapshot.items[0].reference, snapshot.items[0].evidence),
    )


def test_구조화_출력은_중첩_객체의_모든_필드를_요구합니다() -> None:
    schema = SummaryOutput.model_json_schema()
    objects = [
        value
        for value in [schema, *schema.get("$defs", {}).values()]
        if value.get("type") == "object"
    ]
    assert all(
        value["additionalProperties"] is False
        and set(value["required"]) == set(value["properties"])
        for value in objects
    )


def _approved(evidence: list[int]) -> dict[str, object]:
    return {
        "statements": [
            {
                "section": "DIRECTION",
                "title": "현재 방향",
                "explanation": "원본 기준 설명",
                "sources": [{"type": "APPROVED", "number": 1, "revision": 1, "evidence": evidence}],
            }
        ],
        "criteria": "원본",
        "unavailable_reason": None,
    }


def test_같은_근거를_두_번_쓴_것은_접고_요약을_버리지_않습니다(
    snapshot: ProjectSnapshotDto,
) -> None:
    """모델이 같은 근거를 두 번 적는 것은 정보 손실이 아닙니다. 그걸로 요약 전체를 버리면
    사용자는 만들어진 설명을 못 봅니다 (APP-683)."""
    output = SummaryOutput.model_validate(_approved([1, 1]))

    source = _read(output, snapshot).result.statements[0].sources[0]

    assert isinstance(source, ApprovedSourceDto)
    assert source.evidence == snapshot.items[0].evidence


def test_빈_근거는_형식_단계에서_막힙니다() -> None:
    """도메인까지 가기 전에 거절합니다. provider 도 같은 `minItems` 를 보므로 모델이 애초에
    빈 배열을 못 만듭니다 (APP-683)."""
    with pytest.raises(ValidationError, match="at least 1 item"):
        SummaryOutput.model_validate(_approved([]))


def test_빈_배열을_스키마가_막습니다() -> None:
    """도메인이 거절할 것을 형식 단계에서 막습니다. provider 가 `minItems` 를 보면 모델이
    애초에 빈 배열을 못 만듭니다 (APP-683)."""
    defs = SummaryOutput.model_json_schema()["$defs"]

    assert defs["ApprovedOutput"]["properties"]["evidence"]["minItems"] == 1
    assert defs["StatementOutput"]["properties"]["sources"]["minItems"] == 1


def _statement(title: str, *sources: dict[str, object]) -> dict[str, object]:
    return {"section": "DIRECTION", "title": title, "explanation": "설명", "sources": list(sources)}


def _cite(number: int, revision: int, evidence: list[int]) -> dict[str, object]:
    return {"type": "APPROVED", "number": number, "revision": revision, "evidence": evidence}


@pytest.fixture
def unevidenced(snapshot: ProjectSnapshotDto) -> ProjectSnapshotDto:
    """손으로 추가한 할 일·인용 없는 승인 질문처럼 근거가 0개인 승인항목이 셋째로 있습니다."""
    question = replace(
        snapshot.items[0],
        reference=ApprovedReferenceDto(Tsid(9), 1),
        kind=ProposalKind.QUESTION,
        content="검토는 끝났는가?",
        evidence=(),
    )
    return replace(snapshot, items=(*snapshot.items, question))


def test_문장이_있으면_모델이_단서로_적은_사유는_버립니다(snapshot: ProjectSnapshotDto) -> None:
    """모델은 설명이 없는 프로젝트에서 사유 칸에 「목적은 확정 못 한다」 같은 단서를 적습니다.
    문장은 출처 검증을 따로 받으므로 단서 한 줄 때문에 요약 전체를 버리지 않습니다."""
    output = SummaryOutput.model_validate(
        {
            "statements": [_statement("현재 방향", _cite(1, 1, [1]))],
            "criteria": "원본",
            "unavailable_reason": "프로젝트 설명이 없어 전체 목적은 확정할 수 없습니다.",
        }
    )

    result = _read(output, snapshot).result

    assert (len(result.statements), result.unavailable_reason) == (1, None)


def test_문장이_없으면_사유는_그대로_남습니다(snapshot: ProjectSnapshotDto) -> None:
    output = SummaryOutput.model_validate(
        {"statements": [], "criteria": "원본", "unavailable_reason": "승인항목이 없습니다."}
    )

    assert _read(output, snapshot).result.unavailable_reason == "승인항목이 없습니다."


def test_근거_없는_승인항목을_인용한_출처만_뺍니다(unevidenced: ProjectSnapshotDto) -> None:
    """근거가 0개인 항목은 계약상 인용할 수 없습니다. 모델이 옆 항목의 근거나 없는 번호를
    빌려 와도 그 출처만 빼고, 다른 출처가 받치는 문장은 살립니다."""
    output = SummaryOutput.model_validate(
        {
            "statements": [
                _statement("섞인 문장", _cite(1, 1, [1]), _cite(3, 1, [1])),
                _statement("빈 항목만 인용", _cite(3, 1, [99])),
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    result = _read(output, unevidenced).result

    assert [s.title for s in result.statements] == ["섞인 문장"]
    assert result.statements[0].sources == (
        ApprovedSourceDto(unevidenced.items[0].reference, unevidenced.items[0].evidence),
    )


def test_근거_있는_항목의_없는_근거_번호는_여전히_거절합니다(
    unevidenced: ProjectSnapshotDto,
) -> None:
    output = SummaryOutput.model_validate(
        {
            "statements": [_statement("문장", _cite(1, 1, [99]))],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    with pytest.raises(ValueError, match="승인 근거"):
        _read(output, unevidenced)


def test_revision이_다른_인용만_버리고_문장은_살립니다(snapshot: ProjectSnapshotDto) -> None:
    """모델이 인용 하나를 입력에 없는 revision 으로 적어도 요약 전체를 버리지 않습니다."""
    output = SummaryOutput.model_validate(
        {
            "statements": [
                _statement("섞인 문장", _cite(1, 1, [1]), _cite(2, 999, [1])),
                _statement("틀린 인용만", _cite(1, 999, [1])),
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    reading = _read(output, snapshot)

    assert [(s.title, len(s.sources)) for s in reading.result.statements] == [("섞인 문장", 1)]


def test_버린_인용마다_사유를_하나씩_남깁니다(snapshot: ProjectSnapshotDto) -> None:
    output = SummaryOutput.model_validate(
        {
            "statements": [
                _statement("섞인 문장", _cite(1, 1, [1]), _cite(2, 999, [1]), _cite(9, 1, [1]))
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    assert _read(output, snapshot).dropped == (
        "승인항목 revision이 모델 입력과 다릅니다",
        "승인항목 번호가 모델 입력에 없습니다",
    )


def test_인용이_전부_틀리면_지금처럼_실패합니다(snapshot: ProjectSnapshotDto) -> None:
    output = SummaryOutput.model_validate(
        {
            "statements": [_statement("문장", _cite(1, 999, [1]))],
            "criteria": "원본",
            "unavailable_reason": "사유",
        }
    )

    with pytest.raises(ValueError, match="revision"):
        _read(output, snapshot)


def test_설명_revision이_다른_인용도_그것만_버립니다(snapshot: ProjectSnapshotDto) -> None:
    described = replace(snapshot, description="프로젝트 설명", description_revision=3)
    output = SummaryOutput.model_validate(
        {
            "statements": [
                _statement("섞인 문장", {"type": "DESCRIPTION", "revision": 2}, _cite(1, 1, [1]))
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    assert len(_read(output, described).result.statements[0].sources) == 1


def test_근거_없는_인용과_틀린_인용을_각각의_사유로_셉니다(unevidenced: ProjectSnapshotDto) -> None:
    """근거 없는 항목 인용은 조용히 빼는 갈래이고 틀린 인용은 거절 갈래입니다. 사유가 섞이면
    로그로 어느 쪽이 늘었는지 못 가릅니다."""
    output = SummaryOutput.model_validate(
        {
            "statements": [
                _statement("섞인 문장", _cite(1, 1, [1]), _cite(3, 1, [1]), _cite(2, 999, [1]))
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    assert _read(output, unevidenced).dropped == (
        "근거 없는 승인항목을 인용했습니다",
        "승인항목 revision이 모델 입력과 다릅니다",
    )


def test_문장이_다_빠지면_근거_없는_인용보다_틀린_인용의_사유로_실패합니다(
    unevidenced: ProjectSnapshotDto,
) -> None:
    """근거 없는 항목 인용이 먼저 나와도 실패 사유는 입력과 어긋난 인용입니다. 거꾸로 되면
    모델 실수가 「근거 없음」으로 가려집니다."""
    output = SummaryOutput.model_validate(
        {
            "statements": [
                _statement("빈 항목만 인용", _cite(3, 1, [1])),
                _statement("틀린 인용만", _cite(2, 999, [1])),
            ],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    with pytest.raises(ValueError, match="승인항목 revision이 모델 입력과 다릅니다"):
        _read(output, unevidenced)


def test_근거_없는_인용만_빠져_문장이_다_사라지고_사유도_없으면_실패합니다(
    unevidenced: ProjectSnapshotDto,
) -> None:
    """거절한 인용이 없어도 빈 요약을 성공으로 세지 않습니다."""
    output = SummaryOutput.model_validate(
        {
            "statements": [_statement("빈 항목만 인용", _cite(3, 1, [1]))],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    with pytest.raises(ValueError, match="요약 불가 사유"):
        _read(output, unevidenced)


def test_문장도_사유도_없는_빈_출력은_실패합니다(snapshot: ProjectSnapshotDto) -> None:
    output = SummaryOutput.model_validate(
        {"statements": [], "criteria": "원본", "unavailable_reason": None}
    )

    with pytest.raises(ValueError, match="요약 불가 사유"):
        _read(output, snapshot)


@pytest.fixture
def split_evidence(snapshot: ProjectSnapshotDto) -> ProjectSnapshotDto:
    """두 승인항목이 서로 다른 근거를 하나씩 가집니다. 근거 번호 1은 항목 1, 2는 항목 2의 것입니다."""
    other = replace(snapshot.evidence[0], id=Tsid(10))
    action = replace(snapshot.items[1], evidence=(other.id,))
    return replace(
        snapshot,
        items=(snapshot.items[0], action),
        relations=(),
        evidence=(*snapshot.evidence, other),
    )


def test_다른_항목의_근거를_빌린_인용만_버리고_요약은_살립니다(
    split_evidence: ProjectSnapshotDto,
) -> None:
    output = SummaryOutput.model_validate(
        {
            "statements": [_statement("섞인 문장", _cite(1, 1, [1]), _cite(1, 1, [2]))],
            "criteria": "원본",
            "unavailable_reason": None,
        }
    )

    assert _read(output, split_evidence).result.statements[0].sources == (
        ApprovedSourceDto(split_evidence.items[0].reference, split_evidence.items[0].evidence),
    )
