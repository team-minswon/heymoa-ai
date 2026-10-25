# APP-1301 리뷰 기록

## 지시문 피어 리뷰 (Codex)

대상은 3단계의 영어 판정 자원이다. 주장 판정 `decomposition`·`label`·`coverage`
(`benchmarks/grading/resources/en/claims/`), 루브릭 `en/rubrics/meeting-summary.yaml`, 핵심 이해 판정
`en/understanding/{system,meeting,agenda}.md`. 한국어 원문(`claims/prompts/`, `ko/rubrics/`, T1 `judge.py`·`judge_core.py`)과
나란히 실은 브리프로 물었다.

| 회차 | 범위 | 결과 |
|---|---|---|
| 1 | 위 일곱 파일과 원문, 추론 강도 low | 지적 없음. 한국어 태그·enum 을 남겨도 판정을 해치지 않는다고 봄 |
| 2 | 같은 범위, 추론 강도 medium, 문장마다 대조하라고 지시 | P1 1 · 반려하고 주석만 옮김 |

1회차가 추론 강도 low 로 돌아 문장 대조를 했는지 보이지 않아 2회차를 medium 으로 다시 돌렸다.

| 지적 | 판정 | 까닭 |
|---|---|---|
| [P1] 영어 루브릭이 「옛 참조 문장은 적힌 참조도 함께 본다」 지침을 잃었다 | 반려. 주석 문장만 영어 파일에 옮겨 둠 | 그 문장은 YAML 주석이라 판정자에게 가지 않는다. 판정자가 보는 칸(`unit`·`grades`·`missing`)은 한국어와 같다 |

## NOTES — 영어에 맞춘 조정

뜻을 바꾸지 않고 영어에 맞춘 곳이다.

- 분해 예시의 이름 `민수` 를 `Alex` 로 바꿨다
- 상태·라벨·주장 종류는 스키마 값이라 한국어 그대로 두고 괄호에 영어 풀이를 달았다. 라벨·포함 지시문 끝에
  「괄호 안 영어 없이 위 문자열 그대로 적는다」 한 문장을 더했다. 원문에는 풀이가 없어 필요 없던 문장이다
- 이유의 언어를 「한국어 한두 문장」에서 「English 한두 문장」으로 바꿨다(주장 판정 셋, 핵심 이해의 system)
- 자리 태그(`<범위>`·`<근거>` 등), `{lane 별 문장 하나}`, lane 줄 머리(`- 회의 뒤 분석:`)는 코드가 읽어 한국어 그대로다.
  lane 줄의 문장만 옮겼다
- 렌더가 끼우는 머리말을 언어별로 고른다. 영어는 `<source id="…">`, `Required range`·`Loaded range`,
  `Question`·`Answer`, `Total sentences`·`Loaded sentences`, `(kind: …)`, `none` 이다
- 루브릭 3등급의 「그중 하나」를 문장 앞으로 옮겼다(`Exactly one of these.`)
- 판정 단위 머리(`## Proposals`·`[Agenda n · title]`·`Referenced proposals:` 등)와 명제 종류 이름을 영어로 옮겼다.
  닫힘 사유는 enum 값(`RETRACTED`) 그대로다
- 핵심 이해: T1 의 「맨 위 칸」은 지금 결과의 회의 정리(`abstract`)라 `[Top panel]` 로 옮겼다. 명제 종류는 T1 처럼
  enum 이름(`(DECISION)`)이고, 화자 미상은 T1 처럼 `?` 다. 헤드라인·정리·안건 요약이 없으면 `(none)` 이다
- `REFERENCE_POINT`(`회의 끝`)는 옮기지 않았다. 관계 타당성(4) 과제만 쓰고 그 지시문은 한국어판뿐이다

## 그대로 둔 것

- 관계 타당성·짝비교 지시문은 한국어판뿐이라 영어 실행에서도 한국어 지시로 돈다. 요약 축의 주 지표와 무관하다
- 도구 스키마의 클래스 설명(`model_io/outputs.py` docstring)은 한국어로 판정자에게 간다. 스키마 값과 묶여 있어 두었다
- 영어 실시간 실행의 주장 판정도 이제 영어 지시로 돈다. APP-1300 기준선의 주장 지표와 지시문 해시가 다르다(주 지표는 정답 대조라 무관)
