import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

import pytest

from heymoa.application.services.note_reconnection_validation import (
    validate_input,
    validate_result,
)
from heymoa.infrastructure.server.schemas.note_reconnections import (
    ReconnectionInputBody,
    ReconnectionResultBody,
)

FIXTURES = Path(__file__).parents[2] / "fixtures" / "note_reconnection"


def _body(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads((FIXTURES / f"{name}.json").read_text()))


def test_server_확정_fixture를_그대로_받습니다() -> None:
    inputs = ReconnectionInputBody.model_validate(_body("input")).to_input()
    result = ReconnectionResultBody.model_validate(_body("result")).to_result()
    validate_input(inputs)
    validate_result(inputs, result)


@pytest.mark.parametrize("field", ["proposalIds", "agendaIds"])
def test_누락된_입력_참조는_noop으로_숨기지_않습니다(field: str) -> None:
    body = _body("input")
    body["groups"][0]["successors"][0][field] = ["0000000000001"]
    with pytest.raises(ValueError):
        validate_input(ReconnectionInputBody.model_validate(body).to_input())


@pytest.mark.parametrize(
    "case",
    [
        "version",
        "request",
        "missing_group",
        "duplicate_group",
        "foreign_group",
        "revision",
        "wrong_source",
        "wrong_target",
        "source_evidence",
        "empty_evidence",
        "duplicate_link",
        "foreign_agenda",
        "equal_time",
        "future",
        "failed_with_groups",
        "failed_without_code",
    ],
)
def test_범위와_입력_판과_전체_원자성을_검증합니다(case: str) -> None:
    inputs, result = _body("input"), _body("result")
    group = result["groups"][0]
    link = group["meetingLinks"][0]
    if case == "version":
        result["inputVersion"] = "a" * 64
    elif case == "request":
        result["requestId"] = "0000000000001"
    elif case == "missing_group":
        result["groups"] = []
    elif case == "duplicate_group":
        result["groups"].append(deepcopy(group))
    elif case == "foreign_group":
        group["groupId"] = "0000000000001"
    elif case == "revision":
        link["source"]["revision"] += 1
    elif case == "wrong_source":
        link["source"] = deepcopy(link["target"])
    elif case == "wrong_target":
        link["target"] = deepcopy(link["source"])
    elif case == "source_evidence":
        link["evidenceSequences"] = [1]
    elif case == "empty_evidence":
        link["evidenceSequences"] = []
    elif case == "duplicate_link":
        group["conflicts"].append(deepcopy(link))
    elif case == "foreign_agenda":
        group["agendaLinks"][0]["source"]["agendaId"] = "0000000000001"
    elif case in ("equal_time", "future"):
        inputs["meetings"][0]["startedAt"] = (
            inputs["meetings"][1]["startedAt"] if case == "equal_time" else "2027-01-01T00:00:00Z"
        )
    elif case == "failed_with_groups":
        result.update(status="FAILED", errorCode="MODEL_FAILED")
    else:
        result.update(status="FAILED", groups=[], errorCode=None)
    with pytest.raises(ValueError):
        validate_result(
            ReconnectionInputBody.model_validate(inputs).to_input(),
            ReconnectionResultBody.model_validate(result).to_result(),
        )


@pytest.mark.parametrize("direction", ["fanin", "fanout"])
def test_다중_생존_근거의_간선을_유실하지_않습니다(direction: str) -> None:
    inputs, result = _body("input"), _body("result")
    index, scope = (0, "predecessors") if direction == "fanin" else (1, "successors")
    extra = deepcopy(inputs["meetings"][index])
    extra.update(noteId="0000000000001", originalRequestId=None)
    extra["proposals"][0]["proposalId"] = "0000000000002"
    extra["agendas"][0].update(agendaId="0000000000003", proposalIds=["0000000000002"])
    inputs["meetings"].append(extra)
    inputs["groups"][0][scope].append(
        {
            "noteId": extra["noteId"],
            "proposalIds": ["0000000000002"],
            "agendaIds": ["0000000000003"],
        }
    )
    group = result["groups"][0]
    link, agenda = deepcopy(group["meetingLinks"][0]), deepcopy(group["agendaLinks"][0])
    end = "target" if direction == "fanin" else "source"
    link[end].update(noteId=extra["noteId"], proposalId="0000000000002")
    agenda[end].update(noteId=extra["noteId"], agendaId="0000000000003")
    group["meetingLinks"].append(link)
    group["agendaLinks"].append(agenda)
    converted = ReconnectionInputBody.model_validate(inputs).to_input()
    answer = ReconnectionResultBody.model_validate(result).to_result()
    validate_input(converted)
    validate_result(converted, answer)
    assert ReconnectionResultBody.from_result(answer).model_dump(mode="json") == result


def test_확정_안건에_속한_명제도_그룹_범위로_인정합니다() -> None:
    inputs = _body("input")
    for side in ("predecessors", "successors"):
        inputs["groups"][0][side][0]["proposalIds"] = []
    validate_result(
        ReconnectionInputBody.model_validate(inputs).to_input(),
        ReconnectionResultBody.model_validate(_body("result")).to_result(),
    )
