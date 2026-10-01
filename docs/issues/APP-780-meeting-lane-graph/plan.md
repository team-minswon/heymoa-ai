# APP-780 회의 뒤 분석 lane 을 그래프 하나로

부모 APP-774. spec 없이 사용자 방침(이상적 구조를 전면 구현, 통합 뒤 크게 시험)으로 갔다.
APP-603 PR #203 위에서 시작했고 그 PR 을 merge 로 따라간다.

## 결정

| # | 결정 | 근거 |
|---|---|---|
| 1 | 영역 흐름은 `LangGraphMeetingGeneration`(infrastructure, `MeetingRegionGeneration` 구현)이 갖고, 노드는 `MeetingGeneration` 의 영역 단계만 부른다 | use case(`MeetingExecution`)는 port 만 안다. 손 루프·요약 조기 시작 태스크를 그래프가 대신한다 |
| 2 | 평가는 관계와 함께. 요약은 관계 위에 서면 관계 뒤(하위 그래프 `relations_lane`), 아니면 셋이 함께 | 한 단계의 노드가 다 끝나야 다음 단계라, 묶지 않으면 요약이 평가를 기다린다 |
| 3 | 결과는 stream writer 로 받아 RELATIONS → EVALUATION → SUMMARY 순으로 낸다. 관계 실패면 `gate` 가 요약을 같은 사유로 닫는다 | 서버 순서·`MeetingReviewSummaryFactory` 규칙 |
| 4 | 관계·평가만 회의 입력을 지시 앞에 둔다(`shared_input_first`, 기본 끔 — 품질·캐시 적중을 재기 전까지) | 두 호출만 같은 입력(`render_meeting`)을 나눈다. 요약·안건 호출은 입력이 저마다라 지시가 앞에 서야 서로의 앞부분을 읽는다 |
| 5 | 시도 상한 < 감싼 자리 상한을 정책이 검사한다. 안건 단위 시간 60 → 90 초 | 같으면 재시도 예산이 말뿐이다. 시도 상한을 줄이면 성공하던 느린 호출을 잃는다 |
| 6 | 지표: 영역 노드 시간·사유, 호출별 토큰 4종, 안건 단위 수 | 캐시 적중을 영역별로 가를 자리가 로그뿐이었다 |

```mermaid
flowchart LR
    A["시도 상한 검사"] --> B["입력 먼저 배치"] --> C["영역 그래프"] --> D["토큰·단위 지표"]
```

## 바꾼 파일

| 커밋 | 파일 |
|---|---|
| 시도 상한 검사 | `application/policies/meeting_analysis.py`, `policies/meeting-analysis.yml` |
| 입력 먼저 배치 | `llm/template.py`(`assemble_input_first`), `agent/analysis/meeting.py`, 위 정책 둘, 시험 둘 |
| 영역 그래프 | `application/services/meeting_generation.py`, `agent/analysis/meeting_graph.py`(새), `container/lanes.py`, `observability/meeting_analysis.py`, `benchmarks/meeting/run.py`, 시험 여섯, `docs/design/agent-graphs.md`·`experiments.md` |
| 지표 | `observability/meeting_analysis.py`, `agent/analysis/meeting.py`, `container/lanes.py` |

## 하지 않은 것

- 요약(클러스터 경로) 입력 앞에 회의 전체를 붙이는 것. 요약 입력은 클러스터 표라 회의 전체가 없고,
  붙이면 토큰과 모델 입력이 바뀐다. 지시 문장을 고치는 APP-781 과 함께 eval 로 판정한다
- 관계 해석을 끈 안건 경로에서 관계가 실패할 때 도는 요약을 취소하는 것. 끝난 뒤 `gate` 가 버린다
- 옛 요약 경로 삭제(운영 안정 뒤)
