#!/usr/bin/env python3
"""요청/응답을 .harness/sessions/<user>/YYYY-MM-DD/NN-slug.md 에 기록한다.

UserPromptSubmit: 새 파일을 만들고 요청을 쓴다.
Stop: 그 파일에 이번 턴의 assistant 응답을 이어 붙인다.
훅은 절대 세션을 막지 않는다 — 실패해도 조용히 종료한다.
"""

import json
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def user() -> str:
    try:
        name = subprocess.run(
            ["git", "config", "user.name"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip()
    except OSError:
        name = ""
    return slug(name) or "unknown"


def slug(text: str, words: int = 8, limit: int = 48) -> str:
    """ASCII만 남긴다 — 한글 경로는 git 출력에서 8진수 escape로 깨지고 URL도 지저분하다.

    한글만 있는 프롬프트는 빈 문자열이 되고 호출부가 대체값을 준다.
    제목 전체는 파일 첫 줄에 그대로 있으므로 잃는 게 없다.
    """
    s = re.sub(r"[^0-9a-z]+", "-", text.lower().strip())
    return "-".join(s.split("-")[:words]).strip("-")[:limit].strip("-")


def day_dir() -> Path:
    return ROOT / ".harness" / "sessions" / user() / date.today().isoformat()


def git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip()
    except OSError:
        return ""


def head() -> str:
    return git("rev-parse", "--short", "HEAD")


def stamp() -> str:
    """이 턴을 만든 하네스가 무엇이었는지. 버전은 CHANGELOG의 첫 항목이 단일 출처."""
    changelog = ROOT / ".harness" / "CHANGELOG.md"
    version = "?"
    if changelog.exists():
        m = re.search(r"^## (v\S+)", changelog.read_text(), re.M)
        version = m.group(1) if m else "?"
    return f"하네스 {version} · {head() or '커밋 없음'}"


def pointer(session_id: str) -> Path:
    return ROOT / ".harness" / f".last-{slug(session_id) or 'session'}"


def on_prompt(data: dict) -> None:
    prompt = data.get("prompt", "")
    d = day_dir()
    d.mkdir(parents=True, exist_ok=True)
    # 개수가 아니라 최대값 +1 — 파일을 지워도 번호가 겹치지 않는다
    used = [int(f.name[:2]) for f in d.glob("[0-9][0-9]-*.md")]
    seq = max(used, default=0) + 1
    path = d / f"{seq:02d}-{slug(prompt) or 'turn'}.md"
    title = prompt.splitlines()[0] if prompt else ""
    path.write_text(f"# {seq:02d} {title}\n\n> {stamp()}\n\n## 요청\n\n{prompt}\n")
    p = pointer(data.get("session_id", ""))
    p.parent.mkdir(parents=True, exist_ok=True)
    # 턴 시작 SHA를 같이 남긴다 — Stop에서 이 턴이 만든 커밋을 역으로 찾는다
    p.write_text(f"{path}\n{head()}\n")


def is_human_turn(entry: dict) -> bool:
    """사람이 친 메시지인가.

    transcript는 도구 결과도 type="user"로 넣는다. 이걸 구분하지 않으면
    "마지막 user 이후"가 마지막 도구 호출 이후가 되어, 도구 사이에 쓴 서술이
    전부 날아간다 — 하필 판단 근거가 적히는 자리다.
    """
    if entry.get("type") != "user":
        return False
    content = entry.get("message", {}).get("content")
    return not (isinstance(content, list) and content and content[0].get("type") == "tool_result")


def last_response(transcript: Path) -> str:
    """이번 턴에 쓴 assistant 텍스트 전부. 도구 호출 사이의 서술도 포함한다."""
    entries = []
    for line in transcript.read_text().splitlines():
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    start = max((i for i, e in enumerate(entries) if is_human_turn(e)), default=-1)
    out = []
    for e in entries[start + 1 :]:
        if e.get("type") != "assistant":
            continue
        for block in e.get("message", {}).get("content", []):
            if block.get("type") == "text" and block.get("text", "").strip():
                out.append(block["text"])
    return "\n\n".join(out)


def collect_sdd(path: Path) -> None:
    """SDD 핸드오프 산출물을 이 턴의 기록 옆에 남긴다.

    .superpowers/sdd/ 는 sdd-workspace가 매 실행마다 자기를 gitignore 하므로
    brief·report·review·progress가 git에 안 남는다. 여기서 건져낸다.
    review-*.diff 는 리포트의 BASE..HEAD SHA로 재생성되므로 복사하지 않는다.
    """
    src = ROOT / ".superpowers" / "sdd"
    files = sorted(src.glob("*.md")) if src.is_dir() else []
    if not files:
        return
    dest = path.with_suffix(".sdd")
    dest.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, dest / f.name)


def commits_since(start: str) -> str:
    """이 턴이 만든 커밋. 역방향 링크가 없으면 추적이 한쪽으로만 흐른다."""
    return git("log", "--oneline", f"{start}..HEAD") if start else ""


def on_stop(data: dict) -> None:
    p = pointer(data.get("session_id", ""))
    if not p.exists():
        return
    lines = p.read_text().splitlines()
    if not lines:
        return
    path = Path(lines[0].strip())
    start_sha = lines[1].strip() if len(lines) > 1 else ""
    if not path.exists():
        return
    collect_sdd(path)
    if made := commits_since(start_sha):
        with path.open("a") as f:
            f.write(f"\n## 이 턴의 커밋\n\n```\n{made}\n```\n")
    transcript = Path(data.get("transcript_path", ""))
    if not transcript.exists():
        return
    body = last_response(transcript)
    if body:
        with path.open("a") as f:
            f.write(f"\n## 응답\n\n{body}\n")
    p.unlink(missing_ok=True)


def main() -> None:
    data = json.load(sys.stdin)
    {"UserPromptSubmit": on_prompt, "Stop": on_stop}.get(
        data.get("hook_event_name"), lambda _: None
    )(data)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # 훅은 세션을 막지 않는다
        pass
