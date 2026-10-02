"""배포 사전 검사가 빠진 필수 설정을 이름으로 대는가 (APP-525)."""

import pytest
from pydantic import Field, SecretStr

from heymoa.infrastructure.config.settings import (
    REQUIRED_IN_PROD,
    EnvSettings,
    LlmSettings,
    ServerSettings,
    missing_in_prod,
)

_FULL_LLM = {"LLM_API_KEY": "k", "GATEWAY_BASE_URL": "https://gw"}


def test_names_a_marked_field_no_source_gave(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INTERNAL_API_TOKEN", raising=False)
    assert missing_in_prod(ServerSettings(_env_file=None)) == ["INTERNAL_API_TOKEN"]


def test_names_a_marked_field_given_as_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_TOKEN", "  ")
    assert missing_in_prod(ServerSettings(_env_file=None)) == ["INTERNAL_API_TOKEN"]


def test_passes_when_every_marked_field_has_a_value(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in _FULL_LLM.items():
        monkeypatch.setenv(name, value)
    assert missing_in_prod(LlmSettings(_env_file=None)) == []


def test_ignores_unmarked_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INTERNAL_API_TOKEN", "t")
    monkeypatch.delenv("TRUSTED_CALLBACK_ORIGINS", raising=False)
    assert missing_in_prod(ServerSettings(_env_file=None)) == []


def test_a_new_marked_field_is_checked_without_touching_the_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Extra(EnvSettings):
        token: SecretStr = Field(
            default=SecretStr(""), alias="NEW_TOKEN", json_schema_extra=REQUIRED_IN_PROD
        )

    monkeypatch.delenv("NEW_TOKEN", raising=False)
    assert missing_in_prod(_Extra(_env_file=None)) == ["NEW_TOKEN"]
