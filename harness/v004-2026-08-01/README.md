# harness v004 (2026-08-01) — 워크플로 실행기

v003의 skill(산문)이 **시키던** 절차를 여기서는 **돌린다.**
순서와 게이트는 러너가 갖고, 판단과 작업은 LLM이 한다.

목표와 평가 방식은 [goal.md](../../docs/issues/APP-323-harness-v004-skeleton/goal.md)에,
v003을 왜 버렸는지는 [진단](../../docs/issues/APP-323-harness-v004-skeleton/diagnosis.md)에 있다.

## 어디에 무엇이 있나

```
harness/current -> v004-2026-08-01     버전 갈이는 이 심링크 한 줄

bin/      사람이 이름으로 부른다
  flow          워크플로 목록과 실행. **진입점은 이것 하나다**
  flow-watch    첫 화면을 붙이고 거둔다
  flow-answer   게이트에 답한다
  flow-metrics  이슈 하나에 얼마나 들었나
  flow-score    목표의 A·B·C 성적표
  worktrees     무인이 판 워크트리를 보고 거둔다
  checks        검사 넷

lib/      bin 이 쓴다. 사람이 직접 부르지 않는다
  flow.sh         공개 진입점. 단계 스크립트와 hook 이 이것만 source 한다
  term.sh       터미널 신호
  state.sh      상태 파일 읽고 쓰기
  stages.sh     파이프라인 정의 읽기
  gate.sh       상태에 물음을 걸고 답을 받기
  judge.sh      판정자를 부르는 절차
  screen.sh     워크플로가 선언한 화면을 여닫기
  run.sh        순서와 분기
  agent.sh      직군 하나를 돌리는 공통 절차
  assert.sh     산출물이 계약을 지켰나
  pane.sh       pane 을 이름으로 여닫기

board/    상태 파일만 읽는다. 아무것도 안 바꾼다
  board.sh      루프와 실행 고르기
  sections.sh   섹션 하나가 pane 하나
  style.sh      색과 기호, 숫자 포맷

agents/<직군>/    AGENT.md · run.sh (checks.sh 는 선택)
workflows/<이름>/ about · panes · stages/ · gates/
hooks/            Claude Code 이벤트를 상태로 옮긴다
rules/ skills/    매 세션 읽히는 것. `.claude/` 가 항목별로 건다
```

가르는 규칙은 하나다. **`bin`은 사람이 부르고, `lib`은 `bin`만 부르고, `board`는 읽기만 한다.**

셸 파일에도 `writing-code` 의 쪼개는 선을 적용한다. 다만 **검사가 강제하지 않는다** —
판단이 사라지고 숫자를 맞추게 된다. 넘은 것은 리뷰가 본다.

## 돌리는 법

```bash
harness/current/bin/checks                              # 검사 넷. 트리가 그대로면 캐시가 답한다
harness/current/bin/flow                                # 무엇을 돌릴 수 있나
harness/current/bin/flow work-an-issue APP-327          # 사람이 앉은 자리. 설계 뒤에 묻는다
harness/current/bin/flow work-an-issue-auto APP-327     # 사람 없이. 워크트리를 자기가 판다
harness/current/bin/flow-watch                          # 첫 화면을 붙인다 (--off 로 거둔다)
```

**진입점은 하나이고 모드 플래그는 없다.** 사람이 있고 없고는 **워크플로가 정한다** —
폴더에 `unattended` 가 있으면 워크트리를 파고 게이트를 `approver` 가 답한다.

진입점을 둘로 두고 플래그로 갈랐을 때는 같은 워크플로가 두 가지로 돌았고,
어느 쪽으로 돌았는지를 나중에 로그로 되짚어야 했다.

## 워크플로는 독립적으로 시작하는 것만이다

사람이 시작할 수 있고 끝나면 산출물이 남는 것만 워크플로다. 나머지는 단계이거나 명령이다.

| | 조건 | 어디 사나 |
|---|---|---|
| 워크플로 | 사람이 독립적으로 시작한다 | `workflows/<이름>/` |
| 작업 | 앞 단계 산출물을 받는다 | `stages/*.sh` |
| 명령 | 상태를 안 만든다 | `bin/` |

| 워크플로 | 무엇 |
|---|---|
| `ideate-linear-issue` | 무엇을 왜 할지 사람과 정한다 → 이슈 + `spec.md` |
| `work-an-issue` | 이슈 하나를 설계→구현→테스트→리뷰로 끌고 간다 |
| `diagnose-monitoring` | 운영에서 아픈 곳을 찾는다 |

**무엇을 할지 고르고 브랜치와 이슈 폴더를 만드는 것은 사람이 한다.** `pick` 이
워크플로였을 때 `work/stages/` 가 그것을 다시 부르느라 러너가 자기를 세 번 불렀다.

`about` 의 둘째 줄이 `자동` 인지 `협업` 인지를 말한다. 협업이면 끝나도 화면을 남긴다.

## 화면을 선언으로 짠다

FE 와 같은 갈래다. 레이아웃은 `panes` 파일이고, 컴포넌트는 보드 섹션이고,
데이터는 상태 파일이다.

```
# workflows/<이름>/panes
# 이름     위치    퍼센트  기준   무엇
보드       right   35     -      @stages
직군       bottom  45     보드    @agents
진행       bottom  25     -      @log
# 서버로그  bottom  30     -      docker compose logs -f api
# 배포      bottom  30     -      aws logs tail /aws/heymoa-ai --follow
```

`기준` 은 어느 pane 을 쪼갤지다. `-` 면 이 세션(main)을 쪼갠다. 없으면 셋 다 main 을
다시 쪼개서 내 자리가 계속 줄고 비율이 의도와 달라진다.

`@stages`·`@cards <제목>`·`@log`·`@agents` 는 보드 섹션이고 나머지는 그대로 셸에서 돈다.
그래서 `aws`·`docker`·`gh` 무엇이든 붙는다. 명령이 없는 도구를 적으면 그 pane 만 안 뜬다.

**화면은 갱신이지 추가가 아니다.** 워크플로가 시작하면 떠 있는 것을 전부 거두고
자기 배치를 세우고, 끝나면 세션 표준 배치로 되돌린다. 협업형만 그대로 둔다.
안 그러면 돌릴 때마다 pane 이 늘어난다. 실제로 열한 개까지 불어났다.

```
표준 (3)  ──▶  워크플로 배치  ──▶  표준 (3)
                 협업형이면 남긴다
```

중첩 실행에서는 **바깥 것만 화면을 잡는다**(`FLOW_SCREEN_OWNER`).
`work-an-issue` 가 `design` 을 부를 때 자식이 부모 화면을 덮으면 사람이 무엇을 보는지 잃는다.

등록부는 **세션** 것이다(`.harness/runs/<pane>/panes.tsv`). 실행 것으로 두면
러너가 `FLOW_DIR` 을 바꿀 때 갈려서 갱신이 안 되고 쌓이기만 한다.

| 컴포넌트 | 무엇을 그리나 | 데이터 |
|---|---|---|
| `@stages` | 단계 진행과 게이트 물음 | `stage` · `gate` |
| `@cards` | 워크플로가 올린 것 (후보 · 발견) | `card` |
| `@log` | 시간순으로 무엇을 했나 | 로그 파일 |
| `actors` | 붙어 있는 직군과 쓴 토큰 | `actor` |
| `menu` | 돌릴 수 있는 워크플로 | 파일 시스템 |

## 무인

`unattended` 를 가진 워크플로는 자기 worktree 를 파고 거기서 돈다. pane 을 안 쓴다.

**기준 브랜치는 이슈의 부모가 정한다.** 부모의 브랜치가 아직 살아 있으면 거기서 갈라지고,
없으면 `dev` 다. `FLOW_BASE` 로 덮을 수 있다.

```bash
harness/current/bin/flow work-an-issue-auto APP-327
FLOW_BASE=dev harness/current/bin/flow work-an-issue-auto APP-327   # 덮어쓸 때만
harness/current/bin/worktrees          # 도는 것
harness/current/bin/worktrees --clean  # 끝난 worktree 를 거둔다
```

**한 번에 하나다.** 여럿을 동시에 돌리는 자리는 아직 없다. 진입점을 하나로 접으면서
`--jobs` 를 뺐고, 필요해지면 러너가 이슈를 여럿 받는 쪽으로 다시 넣는다.

**워크트리에는 커밋된 것만 간다.** 안 커밋한 워크플로는 거기서 없는 것이 된다.
실제로 `.gitignore` 의 `build/` 한 줄이 워크플로 폴더를 통째로 삼켰고,
병렬로 돌리기 전까지 아무도 몰랐다.

같은 폴더에서 둘이 돌면 브랜치와 워킹 트리를 서로 덮는다.
무인에서 `writes: repo` 인 직군은 격리가 강제이기도 하다.

## 파이프라인

디렉터리 하나가 파이프라인 하나이고, 단계 하나가 실행 파일 하나다.
단계는 자기 성질을 파일 안의 주석으로 갖는다. 별도 설정 파일을 두지 않는 이유는
단계를 옮길 때 두 곳을 고치게 되기 때문이다.

```bash
# flow:desc    이미지 빌드
# flow:on_ok   30-test        성공하면 여기로 (없으면 다음 번호)
# flow:on_fail 90-rollback    실패하면 여기로 (없으면 중단)
# flow:gate    gates/spec.sh  실행 전에 이 판정자가 통과시켜야 한다
# flow:retry   2
```

`end`는 예약어다. 실패 전용 갈래가 번호순으로 딸려 들어오는 것을 막는다.

## 게이트

켜고 끄는 플래그가 아니라 **누가 판정하나**다.

```
# flow:gate human             사람이 판정한다
# flow:gate gates/spec.sh     그 스크립트가 판정한다
```

판정자는 넷 중 하나를 한다.

| 무엇 | 결과 |
|---|---|
| `exit 0` | 통과 |
| `exit != 0` | 막힌다. `on_fail`로 가거나 중단한다 |
| `flow_gate <물음> [선택지…]` | 답을 받아 판정자를 다시 부른다 |
| `flow_goto <단계>` | 이 단계를 건너뛰고 그리로 간다 |

답은 `FLOW_ANSWER`로 돌아온다. 사람이 있는 워크플로면 대화창에서 답하고(`flow-answer`),
`unattended` 면 `approver` 가 답한다. 어느 쪽이든 `harness/gates-ledger.tsv` 에 남는다.

**`막힘`은 예약어다.** 근거를 못 대면 통과가 아니라 막힘이다.
v003의 `autonomous-run`은 "무인이면 스스로 통과"였고, 끄는 것이 공짜라 항상 꺼졌다.
그게 APP-263이다.

사람이 없는 구간은 격리된 워크트리 안에서만 돈다. `lib/agent.sh`가 메인 워크트리면 거절한다.

## 직군

직군 하나가 폴더 하나다. 다른 것은 둘뿐이고 절차는 `lib/agent.sh` 한 곳에 있다.

| 파일 | 무엇 |
|---|---|
| `AGENT.md` | **판단 기준만.** `model`·`effort`도 여기서 정한다 |
| `run.sh` | 진입점. `agent_run`을 부르는 두 줄 |
| `checks.sh` | **선택이다.** 있으면 걸고 없으면 넘어간다 |

| 직군 | 어디서 부르나 | 무엇을 내나 |
|---|---|---|
| `planner` | `work-an-issue` 10-plan | `plan.md` (spec 은 `ideate-linear-issue` 것) |
| `implementer` | `work-an-issue` 20-implement | 코드 · 문서 · 커밋 |
| `tester` | `work-an-issue` 30-test | 경계와 실패를 덮는 테스트 |
| `scout` | `ideate-linear-issue` | 무엇을 할지 후보 |
| `analyst` | `diagnose-monitoring` | 관측에서 나온 발견 |
| `approver` | 무인 게이트 (`lib/judge.sh`) | 게이트 답 한 줄 |

적대적 리뷰는 직군이 아니라 `codex review` CLI 가 맡는다. 다른 프로세스이고 다른
모델이라 그것만으로 다른 눈이 된다. 자기가 짠 것을 자기가 판정하지 않는다.

`tests/unit/rules/test_agents.py` 가 계약을 검사한다 — 파일 둘, frontmatter 넷,
이름 일치, `Use …` 로 시작하는 description, 부르는 자리.

**형식 판정을 걷었다.** 절 이름과 분량을 세는 판정은 일한 것을 거절하기만 했다.
검사 넷을 다 통과하고 `assert True` 가 0개인데 거절된 회차가 원장에 있다.
무엇이 됐는지는 검사 넷과 codex 리뷰가 본다.

## 지표

```bash
harness/current/bin/flow-metrics          # 이슈별 시간·토큰
harness/current/bin/flow-metrics --agents # 이슈 × 직군별
harness/current/bin/flow-score            # 목표의 A·B·C
```

원장이 둘이다. 둘 다 레포에 남는다. `.harness/runs/` 는 gitignore 라
거기만 두면 다음 세션이 지난 값을 못 본다.

| 원장 | 무엇이 쌓이나 |
|---|---|
| `harness/findings-ledger.md` | codex 리뷰 지적 한 건이 한 행 |
| `harness/gates-ledger.tsv` | 게이트에서 누가 무엇을 물었고 뭐라 답했나 |

`flow-score` 는 **못 재는 것을 못 잰다고 적는다.** 빈칸을 0으로 쓰면 좋아 보인다.

## 관측

```
claude 세션 ──hook──▶ hooks/record.sh ──▶ .harness/runs/<pane>/
                                            ├─ <pane>.state   지금 누가 도는가
                                            ├─ <pane>.log     무엇을 했는가
                                            ├─ agents.tsv     직군 하나가 한 줄
                                            └─ owner          보드 주인의 세션 id
```

hook은 **subagent 안에서도 발화한다**(`agent_type`·`agent_id`가 그래서 있다).
SDK 스트림이 못 보던 자리를 hook이 본다. 그래서 어댑터도 stream 파싱도 없다.

직군별 로그 파일은 두지 않는다. `log`의 각 줄 앞에 직군 이름이 붙어서
`grep implementer`로 갈린다. 파생되는 것을 파일로 두면 두 벌이 된다.

`agents.tsv`에만 파생 안 되는 것이 있다. **`transcript_path`**다.
hook이 안 잡아두면 그 직군의 원본이 어디 있는지 알 길이 없다.

보드는 먼저 뜬 대화 세션이 갖는다. 주인은 `owner`에 세션 id로 박는다.
이름으로 가르면 `claude -p`로 뜬 자식이 자기를 `main`으로 보고 남의 보드를 닫는다.

## 화면

```
┌──────────┬──────────┬────────┐
│          │ PIPELINE │ AGENTS │
│   대화   ├──────────┴────────┤
│          │        LOG        │
└──────────┴───────────────────┘
```

`PIPELINE`은 도는 것이 없으면 돌릴 수 있는 워크플로 목록을 그린다.
`AGENTS`는 끝난 직군의 걸린 시간과 토큰을 붙인다.
게이트가 걸리면 물음과 선택지가 `PIPELINE`에 뜨고, **답은 대화창에서 한다.**

tmux면 `tmux split-window`, wezterm이면 `wezterm cli split-pane`을 쓴다.
**둘 다 아니어도 기록은 그대로 쌓인다.** 창이 없을 뿐이다.

## 아직 안 된 것

- 접은 뒤의 `work-an-issue` 를 실제 이슈로 끝까지 안 돌려봤다. 토큰이 줄었는지는 다음 한 판이 답한다
- `ideate-linear-issue` 를 사람과 함께 안 돌려봤다. 대화가 산출물이라 혼자서는 못 본다
- `ideate-linear-issue` 에 「무엇을 왜 골랐나」가 안 남는다. 기획을 이력화하는 자리가 비어 있다

못 미더운 것 둘도 적어 둔다.

- **리뷰 카운트가 `codex review` Bash 호출만 잡는다.** 다른 방식으로 부르면 놓친다.
  측정할 지표라서 이게 틀리면 실험이 무의미하다
- **`.harness/runs/`가 gitignore다.** v003이 로그를 `.cache/`에 두고 전부 잃은 자리와 같다.
  raw는 커밋 안 하는 게 맞지만 무엇을 요약해 남길지 안 정했다

## 되돌리는 조건

`.claude/settings.json`의 hook 등록을 지우고 `harness/current`를 v003으로 돌리면 끝이다.
v003은 손대지 않았다. hook이 세션을 느리게 하거나 로그가 안 읽히면 되돌린다.
