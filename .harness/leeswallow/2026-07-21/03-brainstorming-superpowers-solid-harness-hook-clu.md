# 03 /brainstorming 자꾸 파일을 쓰려고 하지말고 최대한 어떻게 구조화하고 정리하고 superpowers의 각각의 요청과 응답은 어떻게 처리하고 테스트는 어떤 툴을 버전 관리는 어떻게 solid 원칙은 어떻게 유지하며 병렬수행은 어떤방식으로 할지, harness의 버전관리와 수정안, 각 서브에이전트 정의와 hook과 cluade.md 를 활용한 규약 정의를 어떻게 하면 좋을지 skill들은 면밀하게 검토해서 최대한 찾아봐 웹서칭도 해봐

## 요청

/brainstorming 자꾸 파일을 쓰려고 하지말고 최대한 어떻게 구조화하고 정리하고 superpowers의 각각의 요청과 응답은 어떻게 처리하고 테스트는 어떤 툴을 버전 관리는 어떻게 solid 원칙은 어떻게 유지하며 병렬수행은 어떤방식으로 할지, harness의 버전관리와 수정안, 각 서브에이전트 정의와 hook과 cluade.md 를 활용한 규약 정의를 어떻게 하면 좋을지 skill들은 면밀하게 검토해서 최대한 찾아봐 웹서칭도 해봐

## 응답

조사 끝. **이전 제안 세 개가 뒤집혔다** — 먼저 그것부터.

| 내가 제안했던 것 | 조사 결과 | 대체 |
|---|---|---|
| planner/implementer/verifier 서브에이전트 3개 자작 | superpowers가 이미 `implementer-prompt.md` / `task-reviewer-prompt.md`로 그 역할을 정의해둠. 자작하면 중복 | 서브에이전트 **0개 자작**. 프로젝트 규약은 계획서의 `## Global Constraints`로 주입 (writing-plans: "Every task's requirements implicitly include this section") |
| ast로 의존성 방향 테스트 자작 (~25줄) | import-linter가 grimp 기반. 동적 import·재export·순환까지 처리 | **import-linter**. 자작은 grimp 재구현이 됨 |
| 오케스트레이터가 서브에이전트 병렬 디스패치 | SDD 명시: "Dispatch multiple implementation subagents in parallel (conflicts)" = **금지** | 구현은 순차. 병렬은 조사/리뷰에만 |

---

## 1. 산출물 레이아웃 (경로는 superpowers 규약 그대로)

```
docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md   # brainstorming 산출물, 커밋
docs/superpowers/plans/YYYY-MM-DD-<feature>.md        # writing-plans 산출물, 커밋
.superpowers/sdd/                                     # SDD 핸드오프. 스크립트가 자체 .gitignore 생성
  task-N-brief.md / task-N-report.md
  review-<base7>..<head7>.diff / progress.md
.harness/leeswallow/YYYY-MM-DD/NN-slug.md             # 사람↔Claude 대화 기록, 커밋
contracts/*.yml                                        # ../docs/contracts 미러, 커밋
```

`.superpowers/sdd/`(에이전트 간 핸드오프, 휘발)와 `.harness/`(사람 대화 원장, 영구)는 **성격이 달라서 합치지 않는다**.

## 2. superpowers의 요청/응답 처리 = 파일 핸드오프

SDD 원칙 그대로: *"Everything you paste into a dispatch prompt — and everything a subagent prints back — stays resident in your context ... Hand artifacts over as files"*

- **요청(dispatch)**: 5요소만 프롬프트에 — ①이 태스크의 위치 ②brief 파일 경로("read this first") ③이전 태스크가 만든 인터페이스 ④내가 해소한 모호성 ⑤리포트 파일 경로. **정확한 값(시그니처·매직스트링·테스트케이스)은 brief 파일에만.**
- **응답**: 서브에이전트는 15줄 미만 — Status(DONE/DONE_WITH_CONCERNS/BLOCKED/NEEDS_CONTEXT) + 커밋 SHA + 테스트 한 줄 + 우려 + 리포트 경로. 상세는 리포트 파일.
- **금지**: 이전 태스크 요약 누적 붙여넣기 (실사례 42k자 중 99%가 붙여넣은 이력).
- **리뷰어 3입력**: brief + report + diff 패키지. 리뷰어는 리포트를 *미검증 주장*으로 취급하고, 구현자가 이미 돌린 테스트는 재실행 금지.

## 3. 규약 3층 — 어디에 무엇을 쓰는가

| 층 | 파일 | 담는 것 | 이 프로젝트 내용 |
|---|---|---|---|
| 항상 로드 | `CLAUDE.md` (200줄 미만) | 명령어·컨벤션·구조 | `uv run` 명령 5개, 4레이어 그림, 계약이 진실의 원본, toolCredentials 금지 규칙 |
| 조건부 | `.claude/rules/*.md` + `paths:` frontmatter | 경로별 규칙 | `domain.md`(paths: `src/**/domain/**`) = 외부 import 금지 / `presentation.md` = 계약 스키마와 1:1 |
| 이벤트 강제 | `.claude/hooks/` | 자동 차단 | PreToolUse(Write\|Edit) — domain·application 파일에 `fastapi\|langgraph\|sqlalchemy\|httpx` import가 들어가면 `permissionDecision: deny` |

훅 차단은 import-linter와 중복 같지만 아니다 — **CI는 5분 뒤, 훅은 0초**. 서브에이전트 루프에서 규약 위반을 되돌리는 비용이 훅 20줄보다 크다.

## 4. 테스트 툴 (근거는 조사 리포트)

```toml
dev = ["pytest", "httpx", "respx", "testcontainers[postgres]",
       "schemathesis", "jsonschema", "ruff", "mypy", "import-linter", "pre-commit"]
```

- **async**: anyio 플러그인 (starlette가 이미 끌고 옴, 새 의존성 0). session 스코프 fixture에서 루프 문제로 막히면 그때 pytest-asyncio 1.x로. **둘 동시 사용 금지.**
- **계약 검증**: schemathesis를 **LLM 스텁 모드로 띄운 앱**에 실행 (실모델에 퍼징하면 비용 폭발). CI 잡 1개 — contract-first에서 단일 최고 ROI.
- **SSE는 schemathesis로 검증 불가** (OpenAPI 3.0/3.1에 스트림 이벤트 스키마 자리가 없음). → 6개 이벤트를 JSON Schema로 뽑아 `jsonschema`로 한 줄씩 검증, 20줄. AsyncAPI 콜백도 동일 방식 + `asyncapi validate`로 스펙 문법만 린트. Microcks는 브로커가 없으니 제외.
- **LLM 스텁**: `GenericFakeChatModel` (langchain_core). respx로 Anthropic HTTP를 모킹하지 마라 — SDK 내부 형식에 커플링. **모델 인스턴스를 주입 가능하게 설계하는 게 테스트 전략 전체를 좌우한다.**
- **LangGraph**: 테스트마다 그래프 새로 compile + `InMemorySaver`. 노드는 `graph.nodes`로 단독 테스트 → **노드를 얇게 유지하는 게 최선의 투자**. Postgres saver는 통합 테스트 1~2개만.
- **eval 도구(deepeval/promptfoo/LangSmith)는 지금 넣지 않는다.** 초기 리스크는 LLM 품질이 아니라 계약 위반과 상태 버그. 골든 입력 5~10개 nightly 스냅샷만.
- ⚠️ **선검증 필요**: `httpx ASGITransport`가 SSE를 진짜 스트리밍하는지 버퍼링하는지. 버퍼링이면 무한 제너레이터 테스트가 영구 행. 첫 SSE 테스트에서 실측하고 안 되면 백그라운드 uvicorn.

## 5. SOLID를 "말"이 아니라 "장치"로

| 원칙 | 강제 장치 |
|---|---|
| DIP | import-linter `layers` 계약 + `forbidden`(domain → fastapi/langgraph/sqlalchemy 금지). **이 한 줄이 프레임워크 교체 비용을 가른다** |
| ISP | port는 좁은 `Protocol`. `LLMPort`·`ToolPort`·`CallbackPort` 분리, 만능 `Repository` 금지 |
| SRP | LangGraph 노드 = 상태 변환 하나. 파일이 커지면 경계가 잘못됐다는 신호(brainstorming 원칙) |
| OCP/LSP | 새 도구(Linear→Jira) 추가 = infrastructure에 `ToolPort` 구현 1개 추가, use case 무수정 |

## 6. 병렬 수행 — 세 자리만

1. **조사/리서치**: 독립 질문 N개 → 한 응답에 N개 dispatch (방금 이 턴처럼). 제한 문서상 명시 없음, 실무 3~5개.
2. **독립 실패 수정**: `dispatching-parallel-agents` — 3+ 파일이 **서로 다른 근본 원인**으로 실패할 때만. 관련된 실패면 금지.
3. **구현**: **병렬 금지.** SDD 순차 + 태스크마다 리뷰 게이트. 진짜 병렬 구현이 필요하면 background session + `.claude/worktrees/` 격리 (세션당 서브에이전트 200개, 깊이 5).

## 7. harness 버전관리 + 수정안

현재 훅의 구멍 셋:

| 문제 | 수정 |
|---|---|
| 서브에이전트 턴이 기록 안 됨 — SDD를 쓰면 **작업의 대부분이 유실** | 훅 stdin에 `agent_id`/`agent_type`가 있음. `SubagentStop` 훅 추가 → `NN-slug/agents/<agent_type>.md`로 분리 저장 |
| 시퀀스 번호가 파일 개수 기반 → 병렬 세션이 같은 번호를 잡음 | 지금은 단일 세션이라 무해. background session 도입 시 `NN-<session6>-slug`로 변경 |
| 도구 호출·커밋 SHA가 안 남아 "무슨 근거로 그렇게 했나"가 소실 | 응답 말미에 그 턴의 커밋 SHA만 한 줄 추가 (`git log --oneline` 델타) |

`.harness/`는 **커밋한다** — 이게 이 프로젝트의 설계 결정 원장이 된다. `.harness/.last-*` 포인터만 ignore(이미 처리됨).

## 8. git 버전관리

- 브랜치: 기능당 1개, **main 직접 구현 금지**(SDD/executing-plans 양쪽 Red Flag).
- worktree: 네이티브 도구(`EnterWorktree`) 우선 → 없으면 `.worktrees/`. 생성 전 `git check-ignore` 필수. 동의 없이 만들지 않음.
- 커밋: 태스크당 최소 1커밋(계획서 Step 5가 항상 Commit). 리뷰 diff가 태스크 경계와 일치해야 리뷰어가 판정 가능.
- `.claude/` 중 커밋: `settings.json`, `agents/`, `skills/`, `rules/`, `hooks/`. ignore: `settings.local.json`, `worktrees/`.

---

## 확인 필요

1. **이 설계로 갈까?** 특히 뒤집힌 3가지(서브에이전트 자작 안 함 / import-linter / 구현 병렬 금지)에 동의하는지.
2. **훅 차단 층을 넣을까?** import-linter만으로 갈지, PreToolUse deny까지 걸지. (내 추천: 건다. 20줄이고 서브에이전트 루프에서 값이 크다.)
3. **첫 구현 범위** — 여전히 미정. 기본값 A1 스캐폴드(`uv run`으로 뜨고 `/health` 200, Postgres·LLM 없음).

승인하면 `docs/superpowers/specs/2026-07-21-heymoa-agent-harness-design.md`에 확정본을 쓰고 커밋 → 네 리뷰 → `writing-plans`.
