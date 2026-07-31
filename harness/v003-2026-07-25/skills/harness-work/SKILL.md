---
name: harness-work
description: Use when running the harness outer loop from a Claude session without LINEAR_API_KEY — the session picks the Todo issue and handles aftercare via its Linear tools (OAuth), while the driver's run-one executes the isolated worker session
---

# work 앞뒤를 세션이 맡는 절차

큐에서 이슈를 고르는 앞과, 복구하거나 merge하고 Done으로 옮기는 뒤는 이 세션이 맡습니다.
격리된 워커 세션을 실제로 돌리는 가운데만 드라이버에 넘깁니다. Linear는 전부 이 세션의
Linear 도구(계정 OAuth)로 만지니 `LINEAR_API_KEY`가 필요 없습니다. 키가 있는 완전 무인
배치라면 이 skill 대신 `work`를 씁니다.

```
앞: Todo 선택 (나) → 가운데: run-one (드라이버) → 뒤: 복구 또는 merge·Done (나) → 반복
```

## 앞 단계: 이슈 고르기

1. Linear 도구로 label `heymoa-ai`, status `Todo`만 조회합니다. Backlog는 절대 집지 않습니다
2. 우선순위(Urgent 먼저) 다음 오래된 순으로 하나를 고릅니다. 이번 run에서 실패한 이슈는
   다시 집지 않습니다
3. 이슈를 In Progress로 옮기고 ① 착수 댓글을 답니다. 무엇부터 볼지 3~5줄이면 됩니다.
   워커는 Linear에 닿지 못하니 이 댓글도 여기서 남겨야 합니다. 안 남기면 이슈만 보는
   사람은 무슨 일이 벌어지는지 알 수 없습니다(`issue-tracking` rule의 다섯 순간 중 ①)

## 가운데 단계: 워커 세션 실행

```bash
uv run python -m scripts.harness_loop run-one APP-<번호> --title "<이슈 제목>"
```

Linear를 건드리지 않고 계정 credential로 돕니다. worktree(`<이슈>-try-NN`)와 새 세션은
드라이버가 만듭니다. 출력 마지막 줄이 `PR: <url>` 또는 `FAILED: <사유>`이고, 타임아웃은
기본 3600초입니다.

## 뒤 단계: 결과 처리

FAILED이면 이슈를 Todo로 되돌리고 ④ 댓글(무엇이 막혔나, worktree 보존 경로)을 남깁니다.
같은 run에서 다시 집지 않습니다.

PR이면 merge해도 되는지를 `land`와 같은 세 가지로 판단합니다.
`gh pr view <N> --json comments,headRefName,headRefOid,baseRefName,files`로 확인합니다.

1. base가 `dev`이고, `headRefName`이 방금 고른 이슈(`app-<번호>`)의 브랜치인가.
   워커가 엉뚱한 브랜치의 PR을 보고해서 다른 이슈를 Done으로 닫는 일을 막습니다
2. 마지막 `codex CLI 리뷰 회차` 코멘트가 정확한 결과 줄 `- P1·P2 없음`을 갖고,
   **P1·P2 지적 줄이** 하나도 없고(현재 형식 `- [P1][blast] …`·`- [P2][local] …`,
   예전 형식 `- P1: …`·`- P2: …` 둘 다), `범위: 전체`인 회차이고(증분 회차 0건으로는
   병합하지 않습니다), 코멘트의 HEAD SHA가 현재 `headRefOid`와 일치하는가.
   **`- [P3]…` 줄은 있어도 막지 않습니다.** P3는 원장에만 남고 병합 게이트가 아닙니다
   ([`code-review` skill](../code-review/SKILL.md)의 "결과 줄"이 이 조건의 원본입니다)
3. 하네스를 건드리는 PR은 무인 반복에서 merge하지 않습니다. `harness/`, `.claude/`,
   `.codex/`, `CLAUDE.md`, `AGENTS.md`, 그리고 드라이버 자신(`scripts/harness_loop/`,
   `tests/harness_loop/`, `pyproject.toml`)이 여기 해당합니다. 루프가 스스로를 검증 없이
   개편하는 것을 막는 게이트입니다. 사람에게 보고하고 다음 이슈로 넘어가되, 사람이
   명시적으로 승인하면 그때 내립니다. `land <번호>` + 'yes' 확인과 같은 경로이고 기준도
   같습니다

통과하면 `gh pr merge <N> --squash --delete-branch`를 `--subject`·`--body`와 함께
돌리고(형식은 [`working-an-issue`](../working-an-issue/SKILL.md#명사형-제목)의 표),
이슈를 Done으로 옮기며
⑤ 완료 댓글(PR 링크와 된 것·안 된 것·설계와 달라진 것. PR 본문에 있으면 인용합니다)을
답니다. 그다음 아티팩트를 Linear에 붙이고, 그 이슈의 `harness-loop/<이슈>-try-*` worktree를
정리하고, 원장(`harness/findings-ledger.md`)에 워커가 append한 행이 있으면 dev에서
chore 커밋과 push를 합니다.

### 아티팩트 Linear 첨부

팀원이 코드를 안 열고도 이해할 수 있게 하는 단계입니다. URL 하나만 붙이면 안 됩니다.
아티팩트 URL은 만료되고, 만료되면 이슈에 죽은 링크만 남습니다.

| 무엇 | 어떻게 | 왜 |
|---|---|---|
| ① HTML 파일 첨부 | `docs/issues/APP-<번호>-<slug>/artifact.html`을 업로드해 첨부합니다 | 이게 원본입니다. URL이 죽어도 남습니다 |
| ② 아티팩트 URL 첨부 | 워커가 PR 본문에 적은 URL을 link로 붙입니다 | 지금 당장 보기 편한 쪽입니다 |
| ③ 공유 필요를 알림 | PR 본문의 `아티팩트 공유 필요:` 줄을 run 요약에 모아 올립니다 | 아티팩트는 비공개로 생성됩니다. 사람이 공유 전환을 해야 팀원이 엽니다 |

①은 merge된 `dev`에서 파일을 꺼내 올립니다. 워커가 파일을 안 만들었으면 ⑤ 댓글의
"안 된 것"에 적습니다. 없는 것을 있는 척 넘기지 않습니다.

③은 세션이 대신 못 합니다. 무인 run이 끝나면 공유가 필요한 아티팩트 목록을 리포트 맨
위에 둡니다. 사람이 그것만 보고 처리하면 되게 합니다.

## 중간에 사람이 이어받을 때

무인으로 돌던 것을 사람이 이어받을 수 있습니다. 실패한 worktree를 지우지 않고 남기는
이유가 이것입니다.

```bash
ls ../harness-loop/                       # 남아 있는 시도를 봅니다
cd ../harness-loop/app-<번호>-try-<NN>    # 가장 큰 번호가 마지막 시도입니다
git log --oneline origin/dev..HEAD        # 어디까지 갔는지 봅니다
git status --short                        # 커밋 안 한 것이 있는지 봅니다
```

들어가서 `working-an-issue`를 이어서 따릅니다. 처음부터 다시 하지 않습니다. 브랜치가 이미
있으면 그 브랜치에서 계속하고, detach 상태면 거기서 브랜치를 팝니다.

끝냈으면 이 skill의 뒤 단계로 돌아옵니다. merge 판정은 같습니다.

## 반대로 사람이 하던 것을 넘길 때

사람이 설계나 구현을 하다 만 브랜치도 워커에게 넘길 수 있습니다. 먼저 push하고 브랜치명을
줍니다. 워커가 `origin/dev`에서 새로 파지 않고 그 브랜치를 이어받습니다.

```bash
git push -u origin <브랜치명>
uv run python -m scripts.harness_loop run-one APP-<번호> --title "<제목>" --branch <브랜치명>
```

push를 빠뜨리면 워커가 로컬에만 있는 커밋을 못 봅니다. 이어받은 워커는 먼저
`git log origin/dev..HEAD`와 spec, plan을 읽고 어디까지 됐는지 확인한 뒤 이어서 갑니다.

이것이 사람이 설계를 검증하는 방식과 전건 위임을 잇는 다리입니다. brainstorming과 plan까지
사람이 보고, 구현부터 워커에게 넘기는 것이 기본 조합입니다.

## 반복과 종료

큐가 빌 때까지 앞·가운데·뒤를 반복하고, 끝나면 run 요약(처리 목록, 성공과 실패,
merge 대기)을 남깁니다.

과금에 주의하세요. 이슈 하나당 워커 세션 한 번이 실비입니다. run 전에 큐 크기를 확인합니다.

## 어긋났을 때 알아채는 법

Backlog 이슈를 집었으면 사람이 승인한 큐(Todo)라는 안전판을 건너뛴 것입니다.
리뷰 통과 확인 없이 merge했으면 land와 같은 세 가지 기준을 안 지킨 것입니다.
하네스 편집 PR을 merge했으면 하나뿐인 사람 게이트를 뚫은 것입니다.
FAILED인데 이슈가 In Progress로 남아 있으면 Todo 복귀와 ④를 빠뜨린 것입니다.
아티팩트를 URL로만 붙이면 만료된 뒤 죽은 링크만 남으니 HTML 파일도 첨부합니다.
공유 필요 목록 없이 run이 끝나면 비공개 아티팩트를 팀원이 못 여는데 그걸 안 알린 것입니다.
