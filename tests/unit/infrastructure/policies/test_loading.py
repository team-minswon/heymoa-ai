"""정책 묶음이 파일 사이에 걸친 기한을 서로 맞게 갖는가."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from heymoa.application.policies.agendas import AgendaSettlePolicy
from heymoa.infrastructure.policies.loading import load_policies


def test_회의_뒤_안건_확정은_해석과_함께_실행_기한_안에_들어갑니다() -> None:
    """확정이 기한을 다 쓰면 해석까지 가기 전에 요약 전체가 취소됩니다."""
    policies = load_policies()
    long = policies.agendas.model_copy(update={"final_budget_seconds": 300})
    with pytest.raises(ValueError, match="실행 기한"):
        replace(policies, agendas=long)


def test_회의_뒤_확정_예산은_호출_한_번보다_길어야_합니다() -> None:
    """한 번도 끝까지 못 부르면 회의 뒤 확정이 늘 물러섭니다."""
    agendas = load_policies().agendas
    with pytest.raises(ValidationError):
        AgendaSettlePolicy.model_validate({**agendas.model_dump(), "final_budget_seconds": 30})
