# APP-600 실시간 명제 검색 — 여기부터

**목표**: 호출 2 회 안에서 명제 생성·분류·의미 관계를 성립시키는 구조.
판정 기준은 정확도가 아니라 **사람이 만져야 하는 양**.

## 사장님이 정하실 것 — 큰 것부터

바로 아래 셋이 나머지를 다 움직입니다.

| | 물음 | 왜 큰가 | 어디 |
|---|---|---|---|
| 1 | **흔들림을 구조로 다루나** | 같은 발화를 네 번 돌리면 「만들고 종류도 고정」이 학생 18%·선생님 43%. 정의보다 이것이 크다 | [stability-vs-definition](decision-stability-vs-definition.md) |
| 2 | **회의 안 관계에 검색이 필요한가** | 회의 전체가 6~12 개인데 후보 상한이 8 이다. 고를 것이 없다 | [retrieval-structure](decision-retrieval-structure.md) |
| 3 | **교환비 k** — 잘못 지운 1 건이 남겨 둔 몇 건 값인가 | 다섯 길의 순위가 여기서 뒤집힌다 | [findings](findings.md) 의 「효율로 보면 다르다」 |

그다음이 넷입니다.

| | 물음 | 어디 |
|---|---|---|
| 4 | 「호출 2 회」가 **평균**인가 **상한**인가 | [call-budget-cap](decision-call-budget-cap.md) |
| 5 | 프롬프트 문장 넷 중 무엇을 채택하나 (㉧·㉣·㉠·㉩) | [prompt-sentences](decision-prompt-sentences.md) |
| 6 | 쪼갬이 **발화 경계를 넘나** | [issue-vs-insight](decision-issue-vs-insight.md) 끝 |
| 7 | 한결같은데 골든에 없는 것 — **새 물음은 하나** | [stable-unexpected](decision-stable-unexpected.md) |
| 8 | **측정값**은 INSIGHT 인가 STATUS_REPORT 인가 — 두 모델이 여덟 회차 내내 못 맞히는 기대 셋이 전부 이 모양 | [measurement-label](decision-measurement-is-insight-or-status.md) |
| 9 | 「사람이 만져야 하는 양」을 **지우는 것**과 **종류를 고치는 것**으로 갈라 셀까 (선생님 오차의 21% 가 종류 다툼) | [findings](findings.md) 의 「기대 밖을 쪼개면」 |
| 10 | **후보가 빈 관계 질문을 프롬프트에서 뺄까** — `BELONGS_TO` 가 275 번 실려 후보가 0 번. 전체 질문의 31% 가 후보 0 | [relation-question-budget](decision-relation-question-budget.md) |
| 11 | 저답률 관계(`DETAILS` 6% · `CHALLENGES` 13%)를 **계속 물을까** — 질문의 38% 를 쓰고 답의 17% 를 낸다 | 같은 문서 |
| 12 | **할 일이 그래프에서 잎사귀**인 것이 맞나 — 도착으로 받는 관계가 저답률 둘뿐 | 같은 문서 끝 |

## 무엇이 닫혔나

- **관계를 한 호출로 접기(D1·D2)** — 실측 배치당 1.92 회로 예산 안. 접을 이유 없음
- **의미 경계 배치(D3)** — 배치 위치가 흔들림을 예측 안 함
- **`carry`(압축 맥락)** — 근거가 3 줄 앞이든 47 줄 앞이든 같음
- **맥락을 더 준다** — 창이 40 줄이고 세션이 23~30 발화라 이미 전체를 본다
- **완료 조건의 두 문장** — 일반 셋에서 **둘 다 필요**(축만은 p=0.50 으로 못 가름)
- **후보 재정렬 네 가지** — 전부 음성. 다만 **범위를 좁혔다**: 「최근순만 있는 색인 위에서」다
- **완료 조건의 효과가 정답지에 매달렸나** — 아니다. 의심 기대 일곱을 고쳐도 오검출은 한 자리도 안 움직인다
- **`build_questions` 가 검색 몫을 자르나** — 아니다. 슬롯의 81~88% 가 이미 검색에서 온다

## 어디를 읽나

| 알고 싶은 것 | 어디 |
|---|---|
| **살아남은 결론만** | [`findings.md`](findings.md) — 정본. 다른 문서와 어긋나면 이것이 맞다 |
| 무엇을 틀렸나 | [`worklog.md`](worklog.md) — 실수 131 건. 번호가 클수록 최근 |
| 날짜별 경위 | [`overnight-report.md`](overnight-report.md) — 맨 끝이 최신 |
| 무엇을 어떤 셋으로 재나 | [`experiment-charter.md`](experiment-charter.md) |
| 관계 파일럿이 정한 검색 구성 | [`relation-pilot-report.md`](relation-pilot-report.md) — **운영에 안 붙어 있다** |

## 채점기

`~/heymoa-experiments/hardcase/` 에 있습니다. 레포 밖이라 커밋되지 않습니다.

| 무엇 | 무엇을 내나 |
|---|---|
| `score_all.py` | 오검출 · 짝 재현 · 회차 간 폭 · 쪼갬 · 관계 재현 · 대상 칸 진입 |
| `ranktest.py` | 회차 목록 둘의 정확 Mann-Whitney |
| `rel_score.py` | 관계 후보 선정과 채택 (**`EXPLAINS` 는 못 본다** — 파일 앞머리 참고) |
| `rel_repro.py` | 같은 물음에 같은 답을 하나 |
| `test_*.py` | 대역 검사. 관계 행 · 관계 검색 축 · RRF lane 투표 |
| `sensitivity_golden_patch.py` | 의심 기대를 고친 정답지로 다시 재 본다. **파일은 안 고친다** |

**회차를 가로지르는 집계의 동일성 키는 `(케이스, 인용 발화 집합, 종류)` 입니다.**
발화로만 묶으면 흔들림이 「한결같음」으로 보입니다(실수 130·131).

## 예산

원장(`~/.local/share/heymoa/benchmarks/ledger.jsonl`) 누적 **$31.44 / $40**.
그중 $21 이 끝난 초반 kind 실험입니다. 선생님도 sonnet 도 구독이라 과금이 없고,
**남는 과금은 ③(확정 구조를 학생으로 한 번 확인)뿐이며 조건당 $0.9** 입니다.
