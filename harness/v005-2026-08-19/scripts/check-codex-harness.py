#!/usr/bin/env python3
"""모델 호출 없이 실제 Codex 입력의 레포 스킬 연결을 확인합니다."""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)


def discovered_paths(payload):
    paths = set()
    for text in strings(payload):
        roots = dict(re.findall(r"^- `(r\d+)` = `([^`]+)`$", text, re.MULTILINE))
        for name, raw in re.findall(r"^- ([\w-]+): .*\(file: ([^)]+)\)$", text, re.MULTILINE):
            prefix, _, rest = raw.partition("/")
            path = Path(roots[prefix]) / rest if prefix in roots else Path(raw)
            if path.is_absolute():
                paths.add((name, path.resolve()))
    return paths


def check_tracked_links(root, names):
    executable = shutil.which("git")
    if executable is None:
        raise ValueError("Git CLI가 없습니다.")
    subprocess.run(  # noqa: S603
        [
            executable,
            "ls-files",
            "--error-unmatch",
            "--",
            *(f".agents/skills/{name}" for name in names),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )


def main():
    root = Path(__file__).resolve().parents[3]
    skills = root / "harness/current/skills"
    expected = []
    for folder in sorted(skills.iterdir()):
        if not (folder / "SKILL.md").is_file():
            continue
        link = root / ".agents/skills" / folder.name
        if not link.is_symlink() or link.resolve() != folder.resolve():
            raise ValueError(f"Codex 연결 누락 또는 대상 불일치: {folder.name}")
        expected.append((folder.name, (folder / "SKILL.md").resolve()))
    if not expected:
        raise ValueError("검사할 하네스 스킬이 없습니다.")
    check_tracked_links(root, [name for name, _ in expected])
    # 전체 프롬프트에는 개인 지침이 들어 있으므로 원문·stderr를 출력하지 않습니다.
    executable = shutil.which("codex")
    if executable is None:
        raise ValueError("Codex CLI가 없습니다.")
    result = subprocess.run(  # noqa: S603
        [executable, "debug", "prompt-input"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    found = discovered_paths(json.loads(result.stdout))
    missing = [name for name, path in expected if (name, path) not in found]
    if missing:
        raise ValueError("Codex 입력에서 발견하지 못한 스킬: " + ", ".join(missing))
    print(f"Codex 스킬 {len(expected)}개 발견·원본 연결·Git 추적 확인")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Codex 하네스 검사 실패: {type(exc).__name__}", file=sys.stderr)
        if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError):
            print(str(exc), file=sys.stderr)
        sys.exit(1)
