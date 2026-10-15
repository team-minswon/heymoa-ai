"""배포 순서(마이그레이션 → 활성화 → 기동)대로 뜬 ai 가 이미지의 prompts.yml 을 활성 버전으로 내는가."""

import json
import subprocess
from collections.abc import Callable

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.pair]

YML_VERSIONS = """
import json
from heymoa.domain.value_objects.prompt_version import prompt_version
from heymoa.infrastructure.policies.loading import load_policies
print(json.dumps({n: prompt_version(t) for n, t in load_policies().prompt_fallbacks.items()}))
"""


def test_활성_버전이_이미지의_yml과_같다(
    ai_call: Callable[..., tuple[int, list[str]]],
    ai_exec: Callable[..., subprocess.CompletedProcess[str]],
) -> None:
    status, lines = ai_call("/internal/v1/prompts")
    active = {p["name"]: p["activeVersion"] for p in json.loads("".join(lines))["prompts"]}
    expected = json.loads(ai_exec("python", "-c", YML_VERSIONS).stdout.splitlines()[-1])
    assert (status, active) == (200, expected)
