---
name: harness-work
description: Use when running the harness outer loop from a Claude session without LINEAR_API_KEY — the session picks the Todo issue and handles aftercare via its Linear tools (OAuth), while the driver's run-one executes the isolated worker session
---

# work 전후를 세션이 담당하는 절차

바깥 루프의 **전(큐 선택)과 후(복구·merge·Done)를 이 세션이** 맡고,
**중(격리된 워커 세션 실행)만 드라이버**에 맡깁니다. Linear는 전부 세션의
Linear 도구(계정 OAuth)로 만지므로 `LINEAR_API_KEY`가 필요 없습니다.
키가 있는 완전 무인 배치는 이 skill 대신 `work`를 씁니다.

```
전: Todo 선택 (나) → 중: run-one (드라이버) → 후: 복구 또는 merge·Done (나) → 반복
```

## 전 — 이슈를 고릅니다

1. Linear 도구로 label `heymoa-ai` · **status `Todo`만** 조회합니다. Backlog는 절대 집지 않습니다
2. 우선순위(Urgent 먼저) → 오래된 순으로 1개. 이번 run에서 실패한 이슈는 다시 집지 않습니다
3. 이슈를 **In Progress**로 옮깁니다 (워커에 Linear 도구가 없을 수 있어 전이는 여기서 합니다)

## 중 — 드라이버가 워커 세션을 돌립니다

```bash
uv run python -m scripts.harness_loop run-one APP-<번호> --title "<이슈 제목>"
```

- Linear 무접촉·계정 credential. worktree(`<이슈>-try-NN`)와 새 세션은 드라이버가 만듭니다
- 출력 마지막 줄이 `PR: <url>` 또는 `FAILED: <사유>`입니다. 타임아웃 기본 3600초

## 후 — 결과를 처리합니다

**FAILED이면:** 이슈를 **Todo로 복귀**시키고 ④ 댓글(무엇이 막혔나, worktree 보존 경로)을
남깁니다. 같은 run에서 재선택하지 않습니다.

**PR이면:** merge 판정은 `land`와 같은 3중 기준입니다 —
`gh pr view <N> --json comments,headRefName,headRefOid,baseRefName,files`로 확인합니다.

1. base가 `dev`이고, **`headRefName`이 방금 고른 이슈(`app-<번호>`)의 브랜치인가** —
   워커가 엉뚱한 브랜치의 PR을 보고했는데 다른 이슈를 Done으로 닫는 일을 막습니다
2. 마지막 `codex CLI 리뷰 회차` 코멘트가 **정확한 결과 줄** `- P1·P2 없음`을 갖고,
   **지적 줄이 하나도 없고**(현재 형식 `- [P1][blast] …`·예전 형식 `- P1: …` 둘 다),
   **`범위: 전체`인 회차이고**(증분 회차 0건으로는 병합하지 않습니다),
   코멘트의 HEAD SHA가 현재 `headRefOid`와 일치하는가
3. **하네스를 건드리는 PR은 무인 반복에서 merge하지 않습니다** — `harness/` · `.claude/` ·
   `.codex/` · `CLAUDE.md` · `AGENTS.md` · **드라이버 자신**(`scripts/harness_loop/` ·
   `tests/harness_loop/` · `pyproject.toml`). 루프가 스스로를 무검증으로 개편하는 것을 막는 게이트입니다.
   사람에게 보고하고 다음 이슈로 넘어갑니다. 사람이 명시적으로 승인하면 그때 내립니다 —
   `land <번호>` + 'yes' 확인과 같은 경로입니다 (land의 명시 승인과 동일 기준)

통과하면: `gh pr merge <N> --squash --delete-branch` → 이슈 **Done** + **⑤ 완료 댓글**
(PR 링크 + 된 것/안 된 것/설계와 달라진 것 — PR 본문에 있으면 인용) → 그 이슈의
`harness-loop/<이슈>-try-*` worktree 정리 → 원장(`harness/findings-ledger.md`)에
워커가 append한 행이 있으면 dev에서 chore 커밋·push합니다.

## 반복과 종료

큐가 빌 때까지 전→중→후를 반복하고, 끝나면 run 요약(처리 목록·성공/실패·merge 대기)을
남깁니다. 과금 주의: 이슈당 워커 세션 1회가 실비입니다 — run 전에 큐 크기를 확인하세요.

## Red Flags

| 신호 | 뜻 |
|---|---|
| Backlog 이슈를 집음 | 사람이 승인한 큐(Todo)가 안전판입니다 |
| 리뷰 통과 확인 없이 merge | land와 같은 3중 기준을 세션도 지킵니다 |
| 하네스 편집 PR을 merge | 유일한 사람 게이트를 뚫은 겁니다 |
| FAILED인데 이슈가 In Progress로 남음 | Todo 복귀 + ④를 빠뜨렸습니다 |
