"""land flow입니다. 사람이 PR 번호를 지정하는 것 자체가 승인 게이트입니다."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path

# LinearPort는 __main__에 있지만 순환을 피해 구조적 타이핑으로 받습니다
from typing import TYPE_CHECKING

from .worker import remove_worktree

if TYPE_CHECKING:
    from .__main__ import LinearPort

log = logging.getLogger("harness_loop.land")

# 루프가 자기 자신을 무검증으로 개편하지 못하게, 드라이버 코드·테스트·의존성도
# 하네스 변경으로 봅니다 (사람 확인 대상)
_HARNESS_PREFIXES = (
    "harness/",
    ".claude/",
    ".codex/",  # 리뷰어가 읽는 skill을 고르는 심링크 — 리뷰 무결성에 직결됩니다
    "CLAUDE.md",
    "AGENTS.md",
    "scripts/harness_loop/",
    "tests/harness_loop/",
    "pyproject.toml",
)
_BRANCH_RE = re.compile(r"\bapp-(\d+)\b")
_LEDGER = "harness/findings-ledger.md"


def pr_touches_harness(files: list[str]) -> bool:
    return any(f.startswith(_HARNESS_PREFIXES) for f in files)


def identifier_from_branch(branch: str) -> str | None:
    m = _BRANCH_RE.search(branch)
    return f"APP-{m.group(1)}" if m else None


_TYPE_RE = re.compile(r"^([a-z]+)/")
_FALLBACK_TYPE = "chore"


def squash_subject(title: str, branch: str, number: int) -> str:
    """`<type>: [APP-번호] 제목 (#PR번호)`.

    type은 브랜치 앞머리에서 옵니다. `dev`에 남는 커밋은 이것 하나뿐이라, GitHub이
    PR 제목을 그대로 채워주는 대로 두면 `git log`에서 무엇이 기능이고 무엇이 문서인지
    안 보입니다.
    """
    m = _TYPE_RE.match(branch)
    return f"{m.group(1) if m else _FALLBACK_TYPE}: {title} (#{number})"


_NOT_PROSE = ("#", "Closes ", "Fixes ", "Resolves ", "|", "```")


def squash_body(url: str, body: str) -> str:
    """PR 본문에서 사람이 읽는 첫 문단입니다.

    GitHub 기본값은 커밋 메시지를 전부 이어 붙인 것이라, 커밋이 서른을 넘으면
    `git log`에서 읽을 수가 없습니다.

    `Closes APP-N`은 규약상 항상 맨 앞이라 그냥 첫 문단을 집으면 그것만 남습니다.
    """
    paragraphs = (p.strip() for p in body.split("\n\n"))
    lead = next((p for p in paragraphs if p and not p.startswith(_NOT_PROSE)), "")
    return f"{lead}\n\n{url}".strip()


_DONE_SECTION_RES = tuple(
    re.compile(rf"^\*\*{s}\*\*\s*$", re.MULTILINE)
    for s in ("된 것", "안 된 것", "설계와 달라진 것")
)


def build_done_comment(url: str, body: str) -> str:
    """⑤ 완료 댓글 최소 형식. PR 본문에 세 규약 섹션이 독립 제목 줄로 전부 있으면 그대로 인용합니다."""
    if all(section.search(body) for section in _DONE_SECTION_RES):
        return f"PR: {url}\n\n{body}"
    return (
        f"PR: {url}\n\n"
        f"**된 것**\n{body}\n\n"
        "**안 된 것**\n"
        "PR 본문에 명시되지 않았습니다 — 확인이 필요합니다\n\n"
        "**설계와 달라진 것**\n"
        "PR 본문에 명시되지 않았습니다 — 확인이 필요합니다"
    )


def _gh(*args: str, cwd: Path) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True, cwd=cwd).stdout


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit_ledger(repo_root: Path) -> None:
    """work가 append한 원장을 dev에 chore로 남깁니다 — land가 유일한 커밋 주체입니다."""
    try:
        if not _git(repo_root, "status", "--porcelain", _LEDGER):
            return
        if _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD") != "dev":
            log.warning("원장이 변경됐지만 현재 브랜치가 dev가 아니라 커밋하지 않았습니다.")
            return
        # merge 직후 원격 dev가 앞서 있습니다 — 먼저 따라잡아야 push가 거절되지 않습니다.
        # autostash가 아직 커밋 안 된 원장 변경을 rebase 앞뒤로 보존합니다
        _git(repo_root, "pull", "--rebase", "--autostash", "origin", "dev")
        _git(repo_root, "add", _LEDGER)
        _git(repo_root, "commit", "-m", "chore(harness): findings 원장 append")
        # 무인 flow라 push까지 해야 다음 실행 환경이 원장을 공유합니다
        _git(repo_root, "push", "origin", "dev")
        log.info("원장을 dev에 커밋·push했습니다.")
    except Exception:  # 원장 커밋 실패가 land 결과를 바꾸면 안 됩니다 — 다음 land가 다시 시도합니다
        log.exception("원장 커밋 실패 — 원장 변경은 워킹 트리에 남아 있습니다")


_ROUND_SHA_RE = re.compile(r"HEAD\s*`([0-9a-f]{7,40})`")

# 지적 줄 — 현재 형식 `- [P1][blast] …`과 예전 형식 `- P1: …`을 모두 봅니다.
# 결과 줄(`- P1·P2 없음`)은 걸리지 않아야 하므로 `]`나 `:`가 뒤따르는 것만 지적으로 봅니다.
# P3를 일부러 뺐습니다. P3는 원장에는 남기지만 병합을 막지 않습니다(code-review skill).
# P3만 남은 회차도 `- P1·P2 없음`을 적고 통과해야 하므로 `P[123]`으로 넓히지 마세요
_FINDING_RE = re.compile(r"-\s*(?:\[P[12]\]|P[12]\s*:)")


def review_clean(round_bodies: list[str], head_oid: str) -> bool:
    """마지막 codex 회차가 병합 기준을 전부 만족하는지 판정합니다.

    셋을 봅니다 — ① 결과 줄이 `- P1·P2 없음`이고 지적 줄이 없을 것,
    ② 그 회차가 **전체 범위**(dev 대비)였을 것, ③ 회차가 본 SHA가 현재 headRefOid와
    일치할 것. ②가 없으면 증분 회차 0건으로 병합되어 파일 간 상호작용을 놓칩니다
    (프로토콜의 "마지막 회차는 전체 범위" 규약을 코드로 강제하는 자리입니다).
    """
    if not round_bodies:
        return False
    last = round_bodies[-1]
    if "범위: 전체" not in last:
        return False
    lines = [line.strip() for line in last.splitlines()]
    # 정확한 결과 줄이어야 합니다 — 본문 어딘가의 부분 문자열('아직 P1·P2 없음 상태가
    # 아닙니다' 같은 문장)로는 통과할 수 없고, P1/P2 지적 줄이 하나라도 있으면 탈락합니다
    if "- P1·P2 없음" not in lines:
        return False
    if any(_FINDING_RE.match(line) for line in lines):
        return False
    m = _ROUND_SHA_RE.search(last)
    return m is not None and head_oid.startswith(m.group(1))


_TRUSTED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})


def _round_bodies(repo_root: Path, number: int) -> list[str]:
    """회차 코멘트를 모읍니다 — **레포에 쓰기 권한이 있는 사람이 남긴 것만** 봅니다.

    누구나 다는 PR 댓글을 리뷰 결과로 신뢰하면, 회차 형식만 흉내 낸 댓글로 무인 병합을
    통과시킬 수 있습니다. 다만 워커 세션은 운영자와 같은 gh 자격증명을 쓰므로 이 검사로
    걸러지지 않습니다 — 워커의 자기 인증은 프롬프트 금지와 하네스 게이트가 막습니다.
    """
    comments = json.loads(_gh("pr", "view", str(number), "--json", "comments", cwd=repo_root))[
        "comments"
    ]
    return [
        c["body"]
        for c in comments
        if c["body"].startswith("codex CLI 리뷰 회차")
        and c.get("authorAssociation") in _TRUSTED_ASSOCIATIONS
    ]


def open_dev_prs(repo_root: Path) -> list[int]:
    items = json.loads(
        _gh(
            "pr",
            "list",
            "--base",
            "dev",
            "--state",
            "open",
            "--json",
            "number",
            "--limit",
            "200",  # gh 기본 한도(30)에 잘려 뒤쪽 PR이 영구 누락되는 것을 막습니다
            cwd=repo_root,
        )
    )
    return [item["number"] for item in items]


def land(client: LinearPort, repo_root: Path, prs: list[int], unattended: bool = False) -> int:
    """merge flow — PR 생산(work)과 별개로 도는 flow입니다. 무인 실행이 기본입니다.

    번호를 생략하면 리뷰 통과 PR을 스스로 찾아 내립니다. 사람 확인은
    하네스 편집 PR(무인 자동 머지 금지)에만 남습니다 — 번호를 명시해 실행할 때만
    'yes' 재확인으로 통과할 수 있습니다.
    """
    explicit = bool(prs)
    if not prs:
        prs = open_dev_prs(repo_root)
        if not prs:
            log.info("dev 대상 열린 PR이 없습니다.")
            _commit_ledger(repo_root)
            return 0
        log.info("열린 PR 검토: %s", prs)
    failed = 0
    for number in prs:
        try:
            data = json.loads(
                _gh(
                    "pr",
                    "view",
                    str(number),
                    "--json",
                    "url,title,headRefName,headRefOid,baseRefName,files,body",
                    cwd=repo_root,
                )
            )
            # 명시·자동 발견 어느 경로든, 현재 HEAD에 대한 리뷰 통과 기록이 있어야 내립니다
            if not review_clean(_round_bodies(repo_root, number), data["headRefOid"]):
                if explicit:
                    log.warning(
                        "PR #%s: 최신 HEAD에 대한 리뷰 통과(P1·P2 없음) 기록이 없어 merge하지 않습니다",
                        number,
                    )
                    failed += 1
                else:
                    log.info("PR #%s: 리뷰 통과 기록 없음 — 건너뜁니다", number)
                continue
            if data["baseRefName"] != "dev":
                log.warning(
                    "PR #%s의 대상 브랜치가 dev가 아니라 %s라서 merge하지 않습니다",
                    number,
                    data["baseRefName"],
                )
                failed += 1
                continue
            files = [f["path"] for f in data["files"]]
            identifier = identifier_from_branch(data["headRefName"])
            if identifier is None:
                log.warning(
                    "PR #%s의 브랜치(%s)에서 이슈 식별자를 뽑지 못해 merge하지 않습니다",
                    number,
                    data["headRefName"],
                )
                failed += 1
                continue
            # 하네스 편집 PR은 사람 게이트입니다. `--unattended`로 끌 수 있지만 **기본은 켜짐**이고,
            # 끄면 로그에 크게 남깁니다 — 사람이 없는 구간을 스스로 고르는 것은 선택이지 사고가
            # 아니어야 합니다 (전문가 로스터 ADR의 "사람 게이트는 선택 가능하되 명시적으로")
            if pr_touches_harness(files) and not unattended:
                if not explicit:
                    log.warning(
                        "PR #%s는 하네스를 건드려 무인 merge 대상에서 뺍니다 — "
                        "확인 후 번호를 명시해 실행해 주세요: %s",
                        number,
                        [f for f in files if f.startswith(_HARNESS_PREFIXES)],
                    )
                    continue
                answer = input(
                    f"⚠️  PR #{number}가 하네스를 건드립니다: "
                    f"{[f for f in files if f.startswith(_HARNESS_PREFIXES)]}\n"
                    "무인 산출물의 하네스 편집은 자동 머지 금지입니다. 계속하려면 'yes': "
                )
                if answer.strip() != "yes":
                    log.info("PR #%s 건너뜀", number)
                    failed += 1
                    continue
            _gh(
                "pr",
                "merge",
                str(number),
                "--squash",
                "--delete-branch",
                "--subject",
                squash_subject(data["title"], data["headRefName"], number),
                "--body",
                squash_body(data["url"], data["body"]),
                cwd=repo_root,
            )
            aftercare_failed = False
            try:
                client.set_state(identifier, "Done")
            except Exception:
                aftercare_failed = True
                log.exception("PR #%s (%s) set_state 실패", number, identifier)
            try:
                client.comment(identifier, build_done_comment(data["url"], data["body"]))
            except Exception:
                aftercare_failed = True
                log.exception("PR #%s (%s) 완료 댓글 작성 실패", number, identifier)
            # 이 이슈의 모든 시도 worktree를 정리합니다 (try-01, try-02, …)
            for wt in sorted(
                (repo_root.parent / "harness-loop").glob(f"{identifier.lower()}-try-*")
            ):
                try:
                    remove_worktree(repo_root, wt)
                except Exception:
                    aftercare_failed = True
                    log.exception("worktree 정리 실패: %s", wt)
            if aftercare_failed:
                # merge는 됐지만 후처리(Linear·정리)가 남았습니다 — 성공으로 은폐하지 않습니다
                failed += 1
            log.info("PR #%s merge 완료 (%s)", number, identifier)
        except Exception:  # PR 하나의 실패가 나머지 PR 처리를 막으면 안 됩니다
            log.exception("PR #%s 처리 실패 — 다음 PR로 넘어갑니다", number)
            failed += 1
    _commit_ledger(repo_root)
    return 1 if failed else 0
