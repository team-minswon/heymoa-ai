"""배포 순서(마이그레이션 → 활성화 → 기동)대로 뜬 ai 가 이미지의 한국어 지시문을 활성 버전으로 내는가."""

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
    active = {
        p["name"]: p["activeVersion"]
        for p in json.loads("".join(lines))["prompts"]
        if not p["name"].startswith("en:")
    }
    expected = json.loads(ai_exec("python", "-c", YML_VERSIONS).stdout.splitlines()[-1])
    assert (status, active) == (200, expected)


def test_영어_활성_버전은_en_이름의_영어_yml과_같습니다(
    ai_call: Callable[..., tuple[int, list[str]]],
    ai_exec: Callable[..., subprocess.CompletedProcess[str]],
) -> None:
    status, lines = ai_call("/internal/v1/prompts")
    active = {
        p["name"]: p["activeVersion"]
        for p in json.loads("".join(lines))["prompts"]
        if p["name"].startswith("en:")
    }
    done = ai_exec(
        "python",
        "-c",
        """
import json
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.prompt_version import prompt_version
from heymoa.infrastructure.policies.loading import load_policies
print(json.dumps({"en:"+name: prompt_version(text) for name, text in load_policies(language=Language.EN).prompt_fallbacks.items()}))
""",
    )
    assert done.returncode == 0, done.stderr
    expected = json.loads(done.stdout.splitlines()[-1])
    assert (status, active) == (200, expected)
