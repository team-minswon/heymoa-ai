import pytest

from tests.evaluation.live_context.cases import Split
from tests.evaluation.live_context.test_quality import EVAL_SPLIT_ENV, _requested_split


@pytest.mark.parametrize("split", tuple(Split))
def test_private_semantic_eval은_train_dev_test를_모두_실행한다(
    monkeypatch: pytest.MonkeyPatch, split: Split
) -> None:
    monkeypatch.setenv(EVAL_SPLIT_ENV, split.value)

    assert _requested_split() is split
