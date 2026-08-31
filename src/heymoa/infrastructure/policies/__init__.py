"""바뀌면 결과가 바뀌는 값입니다. 배포마다 다른 값은 `config/`에 있습니다."""

from heymoa.infrastructure.policies.live import configured_model_version
from heymoa.infrastructure.policies.loading import load_policies

__all__ = ["configured_model_version", "load_policies"]
