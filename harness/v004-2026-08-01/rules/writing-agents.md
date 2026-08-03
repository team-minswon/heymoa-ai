# 직군을 만들고 쓰는 법

직군 하나가 폴더 하나입니다. 이 규칙은 `tests/unit/rules/test_agents.py`가 검사합니다.
산문으로만 적은 규칙은 안 지켜집니다. v003이 그것으로 실패했습니다.

## 만들기 전에 먼저 찾습니다

**이미 있는 것을 다시 만들지 않습니다.** 순서대로 봅니다.

| 어디 | 무엇이 있나 |
|---|---|
| `harness/current/agents/` | 이 레포의 직군 |
| `superpowers` | brainstorming · writing-plans · TDD · systematic-debugging · verification-before-completion |
| `ponytail` | 덜 만들게 하는 태도 |
| `pm-execution` | pre-mortem · test-scenarios · create-prd |
| [ECC](https://github.com/affaan-m/ECC) | agent 67 · skill 278. `code-explorer`·`silent-failure-hunter`·`gateguard` |
| [mattpocock/skills](https://github.com/mattpocock/skills) | 작고 갈아끼우기 쉬운 skill 모음 |

실제로 `challenger`를 새로 쓰는 동안 `ecc:silent-failure-hunter`가 이미 깔려 있었습니다.
그 에이전트가 다루는 것이 이 레포의 문제 ②(이상한 fallback)와 정확히 같았습니다.

찾은 것을 그대로 못 쓰면 **프롬프트를 계승하고 판정만 우리 것으로** 바꿉니다.
판정은 이 레포의 파일과 명령이라 남이 못 씁니다.

## 직군 하나 = 파일 셋

```
agents/<이름>/
  AGENT.md    누구이고 무엇을 판단하나
  run.sh      진입점. `agent_run`을 부르는 두 줄
  checks.sh   냈다고 할 수 있는 조건
```

셋이 다 있어야 워크플로가 부를 수 있습니다. `AGENT.md`만 두면 v003입니다.
v003에는 직군 여덟이 정의만 있었고 셋은 한 번도 안 떴습니다.

## frontmatter

| 키 | 필수 | 무엇 |
|---|---|---|
| `name` | O | 폴더 이름과 같아야 합니다. `--agent`가 이것으로 찾습니다 |
| `description` | O | **영어로**, `Use when`·`Use to`·`Use after`·`Use before`로 시작합니다. 언제 부를지가 여기서 정해집니다 |
| `tools` | O | 실제로 쓰는 것만. 안 쓰는 도구를 주면 그것을 씁니다 |
| `model` | O | `opus`·`sonnet`·`haiku` |
| `effort` | | `low`~`max`. 없으면 세션 기본값 |
| `writes` | | `work`면 자기 작업 자리에만 씁니다. 없으면 레포를 고치는 것으로 봅니다 |

`writes: work`가 아닌 직군은 무인 구간에서 워크트리 안에서만 돕니다.

## 도구는 권한입니다

**말로 금지하지 말고 도구를 빼세요.** `challenger`에게 "테스트를 짜지 마라"고 적어
두었는데도 `Bash`가 있어서 전체 스위트를 커버리지까지 켜고 여러 번 돌렸습니다.
`Bash`를 뺀 뒤로는 그럴 수가 없습니다.

| 하면 안 되는 것 | 빼는 도구 |
|---|---|
| 코드를 고친다 | `Edit` |
| 파일을 만든다 | `Write` |
| 명령을 돌린다 | `Bash` |
| 이슈를 만든다 | `mcp__plugin_linear_linear__save_issue` |

## `AGENT.md`에 무엇을 쓰나

**판단 기준만** 씁니다. 형식은 `templates/`가 갖고, 절차는 `lib/agent.sh`가 갖습니다.

| 쓰는 것 | 쓰지 않는 것 |
|---|---|
| 왜 이 직군이 있나 (실제로 있었던 실패) | 산출물의 절 이름과 표 모양 |
| 무엇을 저울질하나 | 다른 문서에 있는 절차 |
| 무엇을 하면 안 되나 | 도구 사용법 |
| 무엇을 보고해야 하나 | 일반적인 좋은 개발 태도 |

길이는 **120줄 아래**입니다. 넘으면 형식 설명이 섞인 것입니다.

## `checks.sh`는 셀 수 있는 것만 봅니다

좋은 설계인지, 좋은 코드인지는 여기서 안 봅니다. 그것은 사람과 적대적 리뷰의 몫입니다.

| 볼 수 있는 것 | 예 |
|---|---|
| 파일이 있나 | `have_file` |
| 템플릿이 요구한 절이 있나 | `sections_of` |
| 적은 경로가 실재하나 | `paths_exist` |
| 몇 개 이상인가 | `at_least` |
| 검사 넷이 통과하나 | `verify_four` (트리 해시로 캐시됩니다) |

**같은 명령을 두 직군이 돌리면 캐시를 쓰세요.** 한 파이프라인에서 `pytest`가
세 번 돌던 적이 있습니다.

## 언제 직군을 새로 만드나

| 만든다 | 안 만든다 |
|---|---|
| 시선이 다르다 (짜는 눈과 깨뜨리는 눈) | 일이 많다 |
| 도구가 달라야 한다 (읽기만 vs 고치기) | 단계가 여럿이다 |
| 자기 것을 자기가 판정하면 안 된다 | 프롬프트가 길어진다 |

**부르는 자리가 없으면 만들지 않습니다.** 워크플로 단계나 게이트에 그 직군을 부르는
줄이 같이 생겨야 합니다. v003의 `langgraph-engineer`는 LangGraph 레포에서 0회였습니다.
정의가 나빠서가 아니라 부르는 자리가 없어서입니다.
