# APP-151 — 하네스 자기개선 루프 1단계: 바깥 루프

이 이슈는 **바깥 루프(드라이버)만** 다룹니다. 전문가 길드 agents(P2)·외부 skill 팩
정식화(P3)·게이트 강화(P4)는 후속 이슈입니다 — 전체 청사진은
[하네스 v003 계획 아티팩트](https://claude.ai/code/artifact/b9bb3f7e-b510-4d16-b89f-fec4fb68ea2b).
같은 내용을 [`artifact.html`](artifact.html)로 이 폴더에 커밋해 뒀다. URL이 죽어도 남는다.
워커 세션(orchestrator)은 로스터에서 필요한 직군을 선발해 위임합니다 —
[전문가 로스터 ADR](../../decisions/2026-07-25-specialist-roster.md).

> 이 문단은 원래 "P1에서는 역할 분리 없이 orchestrator 혼자 처리한다"였습니다. 상의된 적 없는
> 문장이었는데 codex의 정합성 지적을 거쳐 워커 프롬프트의 subagent 금지로 굳었습니다.
> APP-167에서 되돌렸고, 경위는 위 ADR에 있습니다.

## 구조

```mermaid
flowchart LR
    subgraph work["work flow — 무인 (uv run python -m scripts.harness_loop work)"]
        큐["Linear Todo 큐<br/>(label heymoa-ai)"] -->|1개| WT["git worktree<br/>(이슈마다 새로)"]
        WT --> 세션["Claude SDK 새 세션<br/>working-an-issue로 PR까지"]
        세션 -->|codex 리뷰 반복| PR["PR + 원장 append"]
        PR --> 큐
    end
    subgraph land["land flow — 무인 (… land, 번호 생략 시 자동 발견)"]
        머지["리뷰 통과(P1·P2 없음, HEAD 대조) PR을<br/>squash merge → Linear Done<br/>→ 원장 chore 커밋 → worktree 정리"]
    end
    work -.별개 flow — 하네스 편집 PR만 사람이 번호 지정.-> land
```

## work flow 한 바퀴

```mermaid
sequenceDiagram
    participant D as 드라이버
    participant L as Linear(GraphQL)
    participant G as git
    participant S as SDK 세션

    D->>L: Todo 큐 조회 (priority↓, 오래된 순)
    D->>G: worktree add --detach origin/dev
    D->>S: query(prompt, cwd=worktree, bypassPermissions)
    Note over S: working-an-issue 진행<br/>브랜치→구현→검사→codex 회차→PR
    S->>L: 상태 전이·다섯 순간 댓글 (헬퍼 CLI)
    S-->>D: 결과 (PR URL 또는 실패)
    alt 실패·타임아웃
        D->>L: Todo로 복귀 + ④ 댓글
        Note over D: worktree 보존(디버깅), skip 목록에 추가
    end
    D->>D: 다음 Todo — 큐가 비면 run 리포트 내고 종료
```

## 결정

| 무엇 | 결정 | 근거 |
|---|---|---|
| 드라이버 위치 | `scripts/harness_loop/` 패키지 + dev 의존성 `claude-agent-sdk` | 계속 자랄 도구라 uv.lock·mypy strict 아래에 둡니다 (사용자 확정) |
| flow 분리 | work(큐→PR) / land(merge) — **둘 다 무인 실행 가능한 별개 flow** | PR 생산과 merge의 관심사 분리 (사용자 확정). land는 번호 생략 시 리뷰 통과(P1·P2 없음) PR을 자동 발견 |
| 리뷰 위치 | codex 리뷰·수정 반복은 work(세션 안) | 컨텍스트가 있을 때 고치는 것이 쌉니다 (사용자 확정) |
| 세션 격리 | **시도(attempt)마다** `query()` 1회 = 새 세션, cwd=그 시도의 worktree | SDK 문서 확인. 재시도도 새 세션이라 이전 시도의 컨텍스트를 물려받지 않습니다 (사용자 확정) |
| worktree 네이밍 | 시도당 새 worktree `harness-loop/<이슈소문자>-try-<NN>` (일련번호), 생성 직후 검증(`.git` 존재) 후 세션 시작 | 실패 보존분과 재시도가 같은 경로에서 섞이지 않습니다 (사용자 확정) |
| 브랜치 | worktree는 detach로 파고 세션이 `origin/dev`에서 직접 브랜치 | main 체크아웃이 dev를 물고 있어 `checkout dev`가 되지 않습니다 |
| Linear 접근 | GraphQL 헬퍼(`LINEAR_API_KEY`)를 드라이버·세션(Bash) 공용 | `.mcp.json`에 Linear MCP가 없습니다. 접근 경로를 하나로 좁힙니다 |
| 원장 | `harness/findings-ledger.md` — work는 append만, **커밋은 land가 dev에 chore로** | PR에 실으면 append 지점이 충돌합니다. 커밋 주체를 land 하나로 좁혀 충돌을 없앱니다 |
| 실패 처리 | Todo 복귀 + ④ 댓글 + worktree 보존 + 같은 run에서 재선택 안 함 | issue-tracking rule의 "손 뗐으면 Todo+이유" |
| 큐 빔 | 종료 + run 리포트(stdout, 로그는 `.cache/harness-loop/`) | 이슈 요구 |
| 하네스 편집 PR | **유일한 사람 게이트** — 무인 land는 건너뛰고, 번호 명시 실행에서만 'yes' 재확인 후 merge | 무인 자동 머지 금지 (이슈 요구) |
| Claude credential | **API key 금지** — 계정 credential(claude CLI 로그인)만. 드라이버가 `ANTHROPIC_API_KEY`를 env에서 제거해 강제 | 사용자 확정 |
| 모델 배정 | 워커 세션(orchestrator)=**fable**. 판단형 구현·문서=opus, 전사형(코드 완비)·간단=sonnet | 사용자 확정 |
| 리뷰어 분리 | 리뷰는 **codex CLI** — 구현자(Claude)와 다른 agent | 사용자 확정. 자기 채점 방지 |

원장 행 형식(표 한 줄 = finding 하나, 규칙화·집계는 하지 않음):

```markdown
| 날짜 | 이슈 | PR | 파일 | 등급 | 클래스 | 증상 |
```

## 세션 프롬프트에 담는 것

이슈 식별자와 함께: `working-an-issue`로 PR까지(merge 금지) · 무인 구간이므로
`autonomous-run` 적용 · 브랜치는 `origin/dev`에서 직접 · Linear는 헬퍼 CLI 사용법 ·
codex 회차마다 원장(절대 경로)에 append.

## 하지 않는 것

- 역할 subagent 분리(P2) · 정원사(원장 3회 재발 관측 후) · passes 기계 판정(P4)
- Backlog 이슈 접근 — 쿼리 자체를 `state=Todo`로 제한
- 원장 규칙화 — append만

## 검증

- 헬퍼 단위 테스트: Linear GraphQL 응답 파싱 · 원장 append · 큐 필터(Todo만)
- E2E 1회(과금): 실제 Todo 이슈 1개가 사람 개입 없이 PR까지. run 로그로
  새 세션 격리·Backlog 무접근·원장 append 확인
