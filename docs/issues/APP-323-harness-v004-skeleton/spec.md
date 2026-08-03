# v004 — script와 wezterm 위에 다시 세운다

v003을 고치지 않고 다시 정의한다. skill·hook·agent를 전부 새로 쓴다.
v003은 `harness/`에 남기고 읽기만 한다.

## 왜 고치지 않고 다시 쓰나

v003이 큰 것이 문제가 아니다(markdown 1,765줄). **같은 사실이 여러 곳에 있고 그중
일부가 이미 거짓이다.**

| 사실 | 적힌 곳 |
|---|---|
| 검사 넷(`ruff`·`mypy`·`lint-imports`·`pytest`) | 6곳 |
| `pytest -m eval`이 과금된다 | 6곳 |
| 제목은 명사형 | 5곳 |
| `toolCredentials`는 context로만 | 3곳 |

거짓이 된 것도 있다.

| 어디 | 무엇이 틀렸나 |
|---|---|
| `agents/langgraph-engineer.md` | `infrastructure/chat`·`infrastructure/analysis`를 가리키는데 둘 다 없다 |
| `rules/writing-code.md` | 레이어 표가 "APP-263 뒤에는 슬라이스"라고 적혀 있다. APP-298이 되돌려서 표 전체가 거짓 |

한 사실을 여섯 곳에 적으면 여섯 곳이 따로 낡는다. 고치는 것으로는 안 된다.
**한 사실은 한 곳에** 두는 구조를 다시 세운다.

## 무엇이 달라지나

```mermaid
flowchart LR
    subgraph v003["v003"]
        A["산문 규칙<br/>같은 사실 6벌"] --> B["모델이 읽고 판단"]
        B --> C["SDK가 직군을 띄운다<br/>안 보임"]
    end
    subgraph v004["v004"]
        D["사실 1벌<br/>+ 판단 산문"] --> E["bash가 절차를 돈다"]
        E --> F["wezterm pane<br/>직군마다 하나. 보임"]
    end
```

## 왜 wezterm인가

지금은 `worker.py`가 SDK로 직군을 띄운다. 무슨 일이 벌어지는지 **끝날 때까지 안 보이고,
끼어들 수가 없다.** 무인 구간에서 한 시간 뒤에야 잘못 갔다는 걸 알게 된다.

pane으로 띄우면 직군마다 창이 하나씩 생긴다. 도는 것을 보면서 멈추거나 손으로 이어받을
수 있다.

```mermaid
sequenceDiagram
    participant D as drive/run.sh
    participant W as wezterm
    participant P as pane (claude)
    participant F as .harness/runs/…

    D->>W: cli spawn --cwd … claude -p
    W->>P: 직군 하나가 뜬다
    P->>F: report.md · status 를 쓴다
    D->>F: status 를 기다린다 (폴링)
    Note over D,F: 화면을 긁지 않는다
    D->>W: cli kill-pane (끝나면)
```

**결과를 `get-text`로 긁지 않는다.** 화면 스크래핑은 줄바꿈·스크롤·ANSI에 깨진다.
pane은 정해진 파일에 쓰고 드라이버는 그 파일만 본다. wezterm이 맡는 것은 **띄우는 것과
보이게 하는 것**뿐이다.

## 구조

```
harness/v004-2026-07-31/
  README.md          이 판이 무엇인지, v003과 무엇이 다른지
  drive/
    lib.sh           경로·로그·종료 코드. 전부 여기서 source
    pane.sh          띄운다 · 기다린다 · 거둔다 · 죽인다
    checks.sh        검사 넷. 이 파일이 유일한 사본
  agents/<직군>/
    AGENT.md         frontmatter + 이 직군의 판단
    run.sh           이 직군을 pane 하나로 띄운다
  skills/<이름>/
    SKILL.md         직군에 안 매인 절차
  rules/             판단 기준. 사실은 안 적는다
  hooks/             막는 것
```

`.claude/{agents,rules,skills}`는 지금도 심링크다. 승격은 `ln -sfn` 세 번이고
되돌리기도 세 번이다. `settings.json`의 hook 경로만 하드코딩이라 같이 고친다.

## 모듈 계약

`run.sh` 하나가 직군 하나다. 계약은 넷이다.

| | 무엇 |
|---|---|
| 인자 | `run.sh <run-id> <작업 설명 파일>` |
| 출력 자리 | `.harness/runs/<run-id>/<직군>/report.md` |
| 상태 자리 | 같은 폴더의 `status` 한 줄 |
| 종료 코드 | 아래 표 |

| 코드 | 뜻 | 드라이버가 하는 것 |
|---|---|---|
| `0` | 끝났다 | 다음으로 |
| `10` | 막혔다 | 사람을 부른다 |
| `20` | 검사가 실패했다 | 같은 직군에 되돌린다 |
| `30` | 내 일이 아니다 | 다른 직군으로 넘긴다 |

종료 코드를 쓰는 이유는 **드라이버가 report.md를 읽어서 판단하지 않게** 하려는 것이다.
읽어서 판단하면 드라이버도 LLM이 필요해진다.

## 한 사실은 한 곳

| 사실 | 사는 곳 | 나머지는 |
|---|---|---|
| 검사 넷 | `drive/checks.sh` | 부른다 |
| 과금되는 명령 | `drive/checks.sh`의 주석 | 링크 |
| 제목·브랜치·PR 형식 | `drive/lib.sh`의 함수 | 부른다 |
| 레포 고유 함정 | `CLAUDE.md` | 링크 |

**`rules/`에는 판단 기준만 둔다.** "무엇이 좋은 코드인가"는 규칙이고, "검사를 어떻게
돌리는가"는 스크립트다. 지금 `writing-code.md`가 둘을 섞어서 낡았다.

## 안 하는 것

- **`worker.py` 재작성.** 이 이슈는 골격과 계약까지다. Python 드라이버를 wezterm
  드라이버로 갈아끼우는 것은 APP-325가 가져간다
- **v003 삭제.** 심링크를 옮기고 끝낸다. 지우는 것은 v004가 한 바퀴 돈 뒤
- **직군 8종 전부 재작성.** 여기서는 한 직군(`implementer`)만 새 계약으로 옮겨서
  계약이 실제로 도는지 본다. 나머지는 APP-325

## 되돌리는 조건

승격 뒤 한 바퀴 안에 pane이 안 뜨거나 결과 파일이 안 쌓이면 심링크 셋을 v003으로
되돌린다. v003은 그대로 있으므로 되돌리는 비용은 명령 세 줄이다.

## 성공 기준

- [ ] `drive/pane.sh`로 pane을 띄우고 `report.md`·`status`가 실제로 쌓인다
- [ ] `implementer` 하나가 새 계약으로 끝까지 돈다
- [ ] 검사 넷이 `drive/checks.sh` 한 곳에만 있다
- [ ] 심링크 셋을 v004로 옮겨도 기존 세션이 그대로 돈다
- [ ] `tests/unit/rules/`의 검사가 계약을 어긴 모듈을 잡는다

## 확인해야 하는 것

wezterm은 설치돼 있고(`20240203-110809-5046fc22`) `cli list`가 pane 2개를 보고 있다.
`spawn`·`send-text`·`get-text`·`kill-pane` 모두 이 판에 있다.

다만 **pane 안에서 `claude -p`가 하네스 자격증명으로 도는지는 안 해 봤다.** 구현
첫 단계에서 이것부터 확인한다. 안 되면 pane은 보여주는 용도로만 쓰고 실행은 SDK에
남긴다.
