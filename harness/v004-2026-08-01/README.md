# harness v004 (2026-08-01) — 워크플로 실행기

v003의 skill(산문)이 **시키던** 절차를 여기서는 **돌린다.**
순서와 게이트는 러너가 갖고, 판단과 작업은 LLM이 한다.

아직 v003이 매 세션 읽힌다. 여기 있는 것은 그 위에 얹혀 있고, 심링크는 안 옮겼다.

| 층 | 무엇 | 어디 |
|---|---|---|
| 러너 | 단계 순서를 강제하고 게이트를 돌린다 | `lib/wf-run.sh` |
| 직군 | 무엇을 내는가와 냈다고 할 조건 | `agents/<직군>/` |
| 워크플로 | 단계 하나가 파일 하나 | `workflows/<이름>/stages/` |
| 관측 | 어떤 직군이 어떤 도구를 썼나 | `hooks/record.sh` |
| 메트릭 | 이슈 하나에 얼마나 들었나 | `scripts/wf-metrics.sh` |

**설계에 값을 치르고 구현에서 회수하는 것**이 이 판의 가설이다. 근거는
[v003 진단](../../docs/issues/APP-323-harness-v004-skeleton/diagnosis.md)에 있고,
전체 그림과 남은 것은
[큰 그림](../../docs/issues/APP-323-harness-v004-skeleton/overview.html)에 있다.

관측을 먼저 세운 이유는 하나다. 계획이 얕은 것도(①) 리뷰가 코드를 악화시킨 것도(②)
**판정하려면 먼저 세야 하는데 셀 것이 안 남았다**(③).

## 관측 — 무엇이 도나

```
claude 세션 ──hook──▶ record.sh ──▶ .harness/runs/<pane>/
                                      │        wf-board.sh 가 읽어서 그린다
                                      ├─ <pane>.state   지금 누가 도는가
                                      ├─ <pane>.log     무엇을 했는가 (시간순)
                                      └─ agents.tsv     직군 하나가 한 줄
```

**실행 하나가 폴더 하나다.** 평평하게 쌓으면 pane마다 파일이 늘어 곧 안 읽힌다.

직군별 로그 파일은 두지 않는다. `log`의 각 줄 앞에 이미 직군 이름이 붙어서
`grep implementer`로 갈린다 — 파생되는 것을 파일로 두면 두 벌이 된다.

`agents.tsv`에만 파생 안 되는 것이 있다. **`transcript_path`** 다.
그 직군이 실제로 주고받은 원본이고, hook이 안 잡아두면 어디 있는지 알 길이 없다.

```
시각      start|stop   직군          agent_id   transcript 경로
21:49:41  start        implementer   ag_01      ~/.claude/projects/…/ag_01.jsonl
```

hook은 **subagent 안에서도 발화한다**(`agent_type`·`agent_id`가 그래서 있다).
SDK 스트림이 못 보던 자리를 hook이 본다. 그래서 어댑터도 stream 파싱도 없다.

| 이벤트 | 남기는 것 |
|---|---|
| `SessionStart` | 실행 시작 |
| `PreToolUse` | **누가** 어떤 도구를 어떤 인자로 불렀나 |
| `SubagentStart` · `SubagentStop` | 어떤 직군이 떴고 끝났나 |
| `Stop` | 턴 경계 |
| `SessionEnd` | 실행 종료 |

무슨 이벤트가 와도 `exit 0`이다. 기록이 세션을 막으면 안 된다.

## 파일이 두 곳인 이유

**쓰는 쪽만 하네스다.** 보는 창은 개발 편의라 `scripts/`에 있다.
둘은 상태 파일로 이미 끊겨 있다 — 보드는 파일만 읽고 누가 무엇을 돌리는지 모른다.

| 어디 | 무엇 | 왜 거기 |
|---|---|---|
| `harness/v004-*/hooks/record.sh` | hook 이벤트를 상태로 옮긴다 | 하네스 행동이다. 사람이 승인해야 바뀐다 |
| `harness/v004-*/lib/wf.sh` | 상태를 쓰는 라이브러리 | 위가 `source` 한다 |
| `scripts/wf-board.sh` | 상태를 읽어 그린다 | 편의. 자주 만지는데 `block-harness-edits`에 걸리면 안 된다 |
| `scripts/wf-watch.sh` | 옆 pane에 붙인다 · 거둔다 | 같음 |

`wf.sh`·`wf-run.sh`·`wf-board.sh`는 `~/Workspace/wezterm-demo`의 **사본이고 이미
갈라졌다** — 게이트 판정자 방식은 여기서만 고쳤다. 어느 쪽이 원본인지 아직 안 정했다.

## 띄우기

```bash
scripts/wf-watch.sh        # 옆에 붙인다 (agents 위, log 아래)
scripts/wf-watch.sh --off  # 거둔다
```

tmux면 `tmux split-window`, wezterm이면 `wezterm cli split-pane`을 쓴다.
**둘 다 아니어도 기록은 그대로 쌓인다** — 창이 없을 뿐이다.

## 게이트 — 켜고 끄는 것이 아니라 누가 판정하나

```bash
# wf:gate human             사람이 판정한다
# wf:gate gates/spec.sh     그 스크립트가 판정한다
```

판정자는 셋 중 하나를 한다. `wf_gate`를 부르고 나가면 사람에게 넘어가고, 그냥 0으로
끝나면 통과, 0이 아니면 막힌다.

**무인에서 사람을 빼려면 판정자 안에 대체 판정을 적어야 한다.** 안 적으면 통과가 아니라
막힘이다. v003의 `autonomous-run`은 "무인이면 스스로 통과"였고, 끄는 것이 공짜라
항상 꺼졌다. 그게 APP-263이다.

사람이 없는 구간은 격리된 워크트리 안에서만 돈다 — `lib/agent.sh`가 메인 워크트리면
거절한다.

## 직군

직군 하나가 폴더 하나다. 다른 것은 둘뿐이고 절차는 `lib/agent.sh` 한 곳에 있다.

| 파일 | 무엇 |
|---|---|
| `AGENT.md` | 무엇을 하는 직군인가. frontmatter의 `name`으로 `--agent`가 찾는다 |
| `run.sh` | 진입점. `lib/agent.sh`의 `agent_run`을 부르는 두 줄 |
| `checks.sh` | **냈다고 할 수 있는 조건.** 좋은 설계인지가 아니라 형식을 거른다 |

지금 있는 것은 `surveyor`·`challenger`뿐이다(`planner`는 없앨 것). 나머지는 아직
v003의 markdown이다.

## 아직 아닌 것

전체 목록은 [큰 그림](../../docs/issues/APP-323-harness-v004-skeleton/overview.html)에 있다.
큰 것만 적으면 게이트 판정자 실물, 구현 쪽 직군 넷, `work` 워크플로가 없다.
심링크는 아직 v003을 가리킨다.

그리고 못 미더운 것 셋을 적어 둔다.

- **`.harness/runs/`가 gitignore다.** v003이 로그를 `.cache/`에 두고 전부 잃은 것과
  같은 자리다. raw는 커밋 안 하는 게 맞지만 무엇을 요약해 남길지 안 정했다
- **리뷰 카운트가 `codex review` Bash 호출만 잡는다.** 다른 방식으로 부르면 놓친다.
  측정할 지표라서 이게 틀리면 실험이 무의미하다
- **`transcript_path`가 진짜 subagent 것인지 확인 못 했다.** 실제 직군을 안 띄워봤다

## 되돌리는 조건

`.claude/settings.json`의 hook 등록 여섯 줄을 지우면 끝이다. v003은 손대지 않았다.
hook이 세션을 느리게 하거나 로그가 읽히지 않으면 되돌린다.
