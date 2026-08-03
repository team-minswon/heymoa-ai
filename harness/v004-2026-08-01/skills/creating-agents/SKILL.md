---
name: creating-agents
description: Use when a workflow needs a job nobody currently does — searches the installed catalogues first, then scaffolds an agent folder with its contract and the line that calls it
metadata:
  short-description: 직군을 새로 세우는 절차
---

# 직군 세우기

규칙은 [`writing-agents`](../../rules/writing-agents.md)에 있고 검사는
`tests/unit/rules/test_agents.py`가 합니다. 여기는 순서만 적습니다.

```mermaid
flowchart TD
    A[이 일을 할 사람이 없다] --> B{이미 있나}
    B -->|있다| C[그대로 씁니다]
    B -->|비슷한 게 있다| D[프롬프트를 계승하고<br/>판정만 우리 것으로]
    B -->|없다| E{부르는 자리가 있나}
    E -->|없다| F[만들지 않습니다]
    E -->|있다| G[폴더 셋을 만듭니다]
```

## 1. 먼저 찾습니다

```bash
ls harness/current/agents/                     # 우리 것
ls ~/.claude/plugins/cache/*/*/*/agents/       # 설치된 것
ls ~/.claude/plugins/cache/*/*/*/skills/       # skill 로 되는 일인지
```

밖도 봅니다. [ECC](https://github.com/affaan-m/ECC)에 agent 67개와 skill 278개가 있고,
[mattpocock/skills](https://github.com/mattpocock/skills)는 작게 갈아끼우는 쪽입니다.
찾은 이름으로 웹을 뒤져서 무엇이 이미 풀린 문제인지 봅니다.

**skill로 되는 일이면 직군을 만들지 않습니다.** 직군은 세션이 따로 뜨고 컨텍스트가
따로 갑니다. 그 값을 치를 만큼 시선이 달라야 합니다.

## 2. 부르는 자리를 먼저 정합니다

직군보다 **그 직군을 부르는 워크플로 단계를 먼저** 씁니다.

```bash
# workflows/<이름>/stages/NN-<무엇>.sh
"$WF_AGENTS/<직군>/run.sh" "$WF_ISSUE"
```

부를 자리가 안 떠오르면 아직 필요한 직군이 아닙니다.
v003은 이 순서를 거꾸로 해서 직군 여덟 중 셋이 한 번도 안 떴습니다.

## 3. 폴더 셋을 만듭니다

```bash
n=<직군이름>
mkdir -p harness/current/agents/$n
sed "s/surveyor/$n/g" harness/current/agents/surveyor/run.sh \
  > harness/current/agents/$n/run.sh
chmod +x harness/current/agents/$n/run.sh
```

`AGENT.md`와 `checks.sh`는 손으로 씁니다. 베끼면 남의 판단 기준이 따라옵니다.

## 4. 판정부터 씁니다

`checks.sh`를 `AGENT.md`보다 먼저 쓰세요. **무엇을 냈다고 할 수 있는지가 정해지면
프롬프트는 짧아집니다.** 거꾸로 하면 프롬프트가 형식 설명으로 부풀고 판정은 비어 있습니다.

판정이 안 떠오르면 그 직군의 산출물이 아직 정해지지 않은 것입니다.
템플릿을 먼저 만드세요.

## 5. 돌려봅니다

```bash
WF_WORK=$PWD/.harness/runs/adhoc harness/current/agents/$n/run.sh APP-<번호>
```

**한 번은 반드시 돌립니다.** `surveyor`를 처음 띄웠을 때 버그 셋이 나왔고,
전부 안 띄웠으면 못 봤을 것들이었습니다.

## 6. 등록합니다

```bash
ln -s ../../harness/v004-2026-08-01/agents/$n .claude/agents/$n
uv run pytest tests/unit/rules/test_agents.py -q
```

## 다시 봐야 하는 신호

`AGENT.md`가 120줄을 넘으면 형식 설명이 섞인 것입니다. 템플릿으로 보내세요.
`checks.sh`가 파일 존재만 보면 판정이 아니라 알림입니다.
도구 목록에 안 쓰는 것이 있으면 그 직군이 그것을 씁니다. 빼세요.
메트릭에서 그 직군이 0회면 부르는 자리가 없는 것입니다. 지우거나 배선하세요.
