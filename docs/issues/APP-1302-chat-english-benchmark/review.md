# APP-1302 리뷰 기록

## 판정 자원 피어 리뷰 (Codex)

대상은 영어 채팅 턴 루브릭 `benchmarks/grading/resources/en/rubrics/chat-turn.yaml` 과 채팅 판정 단위 머리의
언어 선택(`benchmarks/chat/subjects.py`, `judge_text.py` 의 `ChatSubjectText`, `{ko,en}/judge.yaml` 의 `chat_subject`)이다.
한국어 원문 `ko/rubrics/chat-turn.yaml` 을 브리프에 나란히 실었다. 작성 Claude, 리뷰 `codex review`(추론 강도 medium).

| 회차 | 기준 → 대상 | 범위 | 결과 |
|---|---|---|---|
| 1 | `184937f4d` → `8f4683739` | 위 파일과 원문, 문장마다 대조하라고 지시 | P1·P2 0건. 등급·gate·missing 의 뜻 차이 없음, 범위 절 이름이 영어 모델 입력(`# Scope of this question`)과 같음, 한국어 렌더가 옛 코드와 48개 입력 조합에서 같음 |

주장 판정 영어 지시문(분해·라벨·포함)과 영어 회의 요약 루브릭은 APP-1301 커밋(`9908443f9`·`d53ed2dcd`)을 그대로
가져왔다. 그 리뷰는 APP-1301 의 review.md 에 있다.

## 영어에 맞춘 조정

뜻을 바꾸지 않고 영어에 맞춘 곳이다.

- 3등급의 「담당·기한·수치·대상·출처 회의 중 하나」를 「One of the owner, deadline, figure, target, or source meeting」로,
  나열을 문장 앞으로 옮겼다
- gate 의 예시 「이전에는」「바뀌기 전」을 “previously”, “before it changed” 로, 「…」 따옴표를 “…” 로 옮겼다
- gate 가 가리키는 범위 절 이름 「이 질문의 범위」를 영어 모델 입력의 절 제목과 같은 “Scope of this question” 으로 옮겼다
- `current=false`·`stale=true`·`notes_read` 는 근거와 도구에 찍히는 값이라 그대로 두었다
- 판정 단위 머리는 `## Earlier questions and answers`·`## Evidence the model received`·`## Tools called and their arguments`·
  `Question`·`Answer`·`Ended waiting for approval`·`none` 이다. 한국어 머리는 judge.yaml 로 옮겼을 뿐 바이트가 같다
