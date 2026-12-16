from copy import deepcopy

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.errors import LiveContractError
from heymoa.domain.value_objects.language import Language
from tests.unit.infrastructure.server.live_client_fixtures import NOTE_ID, SNAPSHOT, context, reply


@pytest.mark.parametrize("fields, expected", [({}, Language.KO), ({"language": "en"}, Language.EN)])
async def test_snapshot_언어가_분류_입력까지_전달됩니다(
    fields: dict[str, str], expected: Language
) -> None:
    body = deepcopy(SNAPSHOT)
    body["data"].update(fields)
    client, _ = context(reply(body))
    snapshot = await client.load_snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)
    assert snapshot.language is expected


@pytest.mark.parametrize("language", ["fr", "EN", "", None])
async def test_snapshot_언어가_잘못되면_계약_오류로_분류합니다(language: str | None) -> None:
    body = deepcopy(SNAPSHOT)
    body["data"]["language"] = language
    client, _ = context(reply(body))
    with pytest.raises(LiveContractError):
        await client.load_snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)
