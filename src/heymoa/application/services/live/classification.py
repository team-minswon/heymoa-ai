from heymoa.application.dto.live_context import ClassificationResult, ClassificationSnapshot
from heymoa.application.dto.snapshot_validation import validate_snapshot
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.model import LiveContextModel
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.budget import within_budget
from heymoa.application.services.live.context import build_context
from heymoa.application.services.live.shortlist import shortlist

__all__ = ["LiveContextClassificationService"]


class LiveContextClassificationService(ContextClassifier):
    """전사 batch와 후보 원장을 한 번에 분류합니다."""

    def __init__(
        self,
        model: LiveContextModel,
        tokenizer: TokenCodec,
        policy: ClassificationPolicy,
    ) -> None:
        self._model = model
        self._tokenizer = tokenizer
        self._policy = policy

    async def classify(
        self, snapshot: ClassificationSnapshot, *, run_key: str
    ) -> ClassificationResult:
        validate_snapshot(snapshot, self._tokenizer)
        context = build_context(
            snapshot,
            self._tokenizer,
            max_window_tokens=self._policy.max_window_tokens,
        )
        picks = shortlist(snapshot, context, self._tokenizer, self._policy)
        classified = await self._model.classify(snapshot, context, picks, run_key=run_key)
        return within_budget(classified, context, picks, self._policy, self._tokenizer.version)
