# 탐침 — kind 온톨로지 긍정 정의 (golden · 실제 모델)

2026-08-25 · **탐색 탐침입니다. 회차가 아니고 사전등록도 없습니다.** 실비는 회차 원장과
분리합니다.

## 물음

`live/context-classifier` 에는 kind 7종의 **긍정적 정의가 없습니다.** durable 규칙이 전부
부정형이고 `INSIGHT` 는 정의 없이 나머지가 떨어지는 자루입니다 —
`docs/superpowers/specs/2026-08-25-live-agent-flow-redesign.md` §8-0 이 후보의 49%,
강의성 세션 72% 로 실측했습니다. 긍정 정의를 **더하면** 모델의 의미 판단이 좋아지는가.

## 설계

golden 22건을 **실제 모델**에 흘립니다. 기존 `test_golden.py` 는 가짜 모델에 fixture 의
`rawOutput` 을 직접 먹여 파이프라인을 재므로 모델의 의미 판단은 재지 않습니다.

```
고정   snapshot · JSON schema · 모델(gpt-5.6-luna/LOW) · tokenizer · 정책 · k
변수   kind 온톨로지 긍정 정의 블록 19줄의 유무  ← 하나뿐
팔     base 52줄 · onto 71줄       반복 5회 · 팔당 110 실행
고정   heymoa-ai `edf40f3` (exp/single-call-a2). 이 커밋에서 1948 검사가 통과합니다
```

**채점에 생성 kind 를 포함합니다.** operation 과 개수만 보면 `INSIGHT` 가 `AGENDA` 로
새는 것을 통과로 셉니다 — 실제로 그 일이 일어났습니다(아래).

## 판정 — 현재 형태로는 채택하지 않습니다

| 팔 | 부정 50회 | 긍정 60회 | 전체 110회 |
|---|---:|---:|---:|
| base | 29 (58.0%) | 52 (86.7%) | 81 (**73.6%**) |
| onto | 41 (**82.0%**) | 37 (61.7%) | 78 (70.9%) |

**부정에서 +24%p 를 벌고 긍정에서 -25%p 를 잃습니다. 전체 -2.7%p.** 맞바꿈이지 개선이
아닙니다.

### 번 것 — 억제는 실제로 듣습니다

| case | base | onto |
|---|---:|---:|
| `unadopted_proposal_is_not_decision` | 0/5 | **4/5** |
| `unrealized_risk_is_not_issue` | 1/5 | **5/5** |
| `unvalidated_hypothesis_is_not_insight` | 3/5 | 4/5 |

부정 규칙이 프롬프트에 이미 있는데도 base 가 못 지키던 것들입니다. 긍정 정의가 있어야
부정 규칙이 발효된다는 뜻입니다.

### 잃은 것 둘

**① 억제한 kind 의 내용이 이웃 kind 로 샙니다.** spec §8-0 이 경고한 그대로입니다.

```
case      rationale_and_insight_are_separate_units
발화      "지연 알림이 필요합니다. 알림이 없으면 온콜 대응이 늦어지기 때문입니다"
golden    INSIGHT · "지연 알림이 없으면 온콜 대응이 늦어진다"
base      INSIGHT · "지연 알림이 없으면 온콜 대응이 늦어진다"          5/5 맞음
onto      AGENDA  · "지연 알림을 회의에서 다룬다"                    5/5 틀림
```

`INSIGHT` 시험("이 회의가 없었어도 그 문장은 참인가?")이 **회의에서 확립된 인과를 일반
지식으로 오판**했습니다. 그리고 kind 만 바뀐 게 아니라 **내용을 지어냈습니다** — 아무도
다루기로 하지 않았습니다. 채택 안 된 제안을 `AGENDA` 로 바꾼 것이라 이건 부정 규칙
위반이기도 합니다.

**② 검출을 늘리면 연결이 깨집니다.** 긍정 실패 18건 중 5건이 개수는 맞고 연결만
틀렸고, drop 이 0→6 으로 늘었습니다(`DUPLICATE_TARGET` 8 · `INVALID_EVIDENCE_ROLE` 5).

```
case      next_agenda_question_resolution
base      RESOLVE · AGENDA · "다음 회의에서는 장애 회고 일정을 논의한다"   5/5
onto      내용은 같은데 answers 를 안 붙여 AMEND 로 내거나 DUPLICATE_TARGET  0/5
```

내용은 매번 맞습니다. **깨지는 것은 `answers`·target 선택뿐입니다.**

## 이 탐침이 spec 에 주는 것

§7 의 `detect`/`link` 분해는 지금까지 토큰 절감 논거였습니다. 이 측정은 **정확도 논거를
더합니다** — 한 호출 안에서 detect 정책을 늘리면 link 판단이 밀려납니다. 둘은 프롬프트
예산을 두고 경쟁합니다.

§8-0 의 `INSIGHT` 정의는 **현재 문안 그대로는 넣으면 안 됩니다.** 회의에서 확립된 인과와
일반 지식을 가르는 시험으로는 너무 거칠고, 막힌 내용이 `AGENDA` 로 새면서 다른 부정
규칙을 깹니다. §8-0 이 제안한 `durable`/`violates` 판정 주석은 이 탐침의 변수가 아니었고,
이 새는 경로를 잡는지는 따로 재야 합니다.

## 무효가 된 앞선 실행 둘

```
1차  heymoa-ai 작업 트리에서 220건. 실행 도중 다른 세션이 같은 트리를 편집해
     프롬프트 56→54줄, fixture 23→22건으로 바뀜. README 규칙 ③ 위반이라 폐기
2차  커밋 2cf7804 에 고정한 230건. 그 커밋의 evidence 스키마가 anyOf 두 분기
     (batch roles / REFERENCES)라 모델이 REFERENCES 분기에 고정되고 긍정 delta 의
     94% 가 INVALID_EVIDENCE_ROLE 로 버려짐 → 긍정 군 측정 불가
     ★ golden 단위 검사 54건은 전부 통과했다. fixture 의 rawOutput 을 파서에 직접
       먹여 wire 스키마를 건너뛰기 때문에 구조적으로 못 보는 결함이다
     이 결함은 edf40f3 이 anyOf 를 없애 해소했고, 이 문서의 수치는 그 뒤 판이다
```

그래서 `scripts/ontology_probe_run.py` 는 worktree 로 커밋에 고정하고, 트리가 깨끗하지
않으면 거부합니다.

## 다음

golden 22건은 합성이고 강의성 발화가 없습니다. §8-0 이 문제 삼은 `INSIGHT` 과잉생성
(49% · 72%)은 golden 이 거의 건드리지 않으므로, 정의를 고쳐 다시 재려면
`meetings-sessions-88` replay 에서 register 별로 나눠야 합니다 — 프롬프트로 고칠 문제와
표본으로 고칠 문제를 섞지 않습니다.

## 재현

```bash
uv run python scripts/ontology_probe_run.py \
    --commit edf40f3 --worktree <경로> --repeat 5 \
    --out experiments/probe-ontology-golden-edf40f3.jsonl
```

```
probe-ontology-golden-edf40f3.jsonl   220 실행 · kindsMatch/strictPass 포함   ★ 유효
probe-ontology-golden-edf40f3.json    집계
probe-ontology-golden.jsonl / .json   2차(무효) 실행. 결함 기록용으로만 남깁니다
```
