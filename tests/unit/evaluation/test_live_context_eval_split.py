import json

import pytest

from tests.evaluation.live_context.cases import Split
from tests.evaluation.live_context.matching import SampleStatus
from tests.evaluation.live_context.quality import V2EntryReport
from tests.evaluation.live_context.test_quality import (
    EVAL_SPLIT_ENV,
    _requested_split,
    _v2_entry_payload,
)


@pytest.mark.parametrize("split", tuple(Split))
def test_private_semantic_eval은_train_dev_test를_모두_실행한다(
    monkeypatch: pytest.MonkeyPatch, split: Split
) -> None:
    monkeypatch.setenv(EVAL_SPLIT_ENV, split.value)

    assert _requested_split() is split


def test_v2_entry_result는_private_text없이_직렬화된다() -> None:
    report = V2EntryReport(
        overall_prevalence=0.06,
        meeting_type_prevalence={"BRAINSTORMING": 0.11},
        high_omission_meeting_rate=SampleStatus.INSUFFICIENT_SAMPLE,
        eligible=True,
    )

    payload = json.loads(_v2_entry_payload(report))

    assert payload["eligible"] is True
    assert payload["meeting_type_prevalence"]["BRAINSTORMING"] == 0.11
