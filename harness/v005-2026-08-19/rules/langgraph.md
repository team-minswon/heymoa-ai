# LangGraph 를 다루는 규칙

## API 는 기억으로 답하지 않습니다

LangGraph·LangChain 의 API 는 자주 바뀌어 기억이 대체로 틀립니다. 시그니처·파라미터·
버전 차이는 **context7 로 문서를 당겨 확인한 뒤** 씁니다. 확인 없이 쓴 코드가 리뷰에서
"이 API 없는데요"로 되돌아오는 왕복이 확인 한 번보다 비쌉니다.

## LangGraph 는 infrastructure 입니다

LangGraph 코드는 전부 `infrastructure/` 안에 살고 port(Protocol) 뒤에 숨습니다.
그래프와 노드는 `infrastructure/agent/`, 체크포인터 생성은
`infrastructure/persistence/checkpoints.py`, 조립은 `infrastructure/container/` 입니다.
use case 는 `TranscriptAnalyzer` 를 알지 `LangGraphAnalyzer` 를 모릅니다.
`langgraph` 를 import 하는 파일이 `application/`·`domain/` 에 생기면 `lint-imports` 가
막습니다. 막히면 import 를 옮길 것이 아니라 배치가 틀린 것입니다.

## 자격 증명

정본은 **CLAUDE.md 규칙 3**입니다. 여기 다시 적지 않습니다.

## 확장은 선언으로 합니다

새 분석 섹션은 `infrastructure/policies/sections.yml` 에 선언을 더하는 것으로
끝나야 합니다. 그래프 빌드 코드를 고치고 있다면 확장이 아니라 구조 변경이고,
그때는 plan 이 먼저입니다. profile 은 지금 정확히 하나만 허용됩니다
(`profiles.yml` 의 validation). 둘째 profile 이 필요해지면 그것은 선언 추가가
아니라 설계 결정입니다.

## 상태에는 단순한 데이터만 둡니다

그래프 state 를 넘나드는 것은 단순 데이터 구조입니다. 엔티티·DB row·열린 커넥션을
state 에 넣지 않습니다. checkpoint 로 직렬화되는 순간 전부 터지거나 영속화됩니다.

## 모델 출력 검증 실패는 재시도 가능한 실패입니다

구조화 출력이 스키마를 벗어나면 그것은 **재시도 가능한 모델 실패**입니다.
server 응답 분류([`contracts.md`](contracts.md))와는 별개의 축입니다. server 가
아니라 모델이 실패한 것이므로 lane 을 세우지 않고 재시도 갈래로 보냅니다.
부분 출력·근거 없는 출력을 정상 결과에 섞지 않습니다.

## 그래프 실행도 관측 제약을 따릅니다

노드 하나가 하나의 관측 단위입니다. 그래프에 노드를 더하면 그 노드의 소요 시간과
실패 유형이 trace 에 남아야 합니다 ([`observability.md`](observability.md)).
모델 호출 왕복은 이 lane 의 배치 정책을 지배하는 변수라서, **재지 않는 노드 추가는
정책을 눈감고 바꾸는 것**과 같습니다. 프롬프트는 `llm/` 의 버전·드리프트 경로를
지나야 하고, 그래프 코드에 문자열로 직접 넣지 않습니다.

## 그래프 실행도 관측 제약을 따릅니다

노드 하나가 하나의 관측 단위입니다. 그래프에 노드를 더하면 그 노드의 소요 시간과
실패 유형이 trace 에 남아야 합니다 ([`observability.md`](observability.md)).
모델 호출 왕복은 이 lane 의 배치 정책을 지배하는 변수라서, **재지 않는 노드 추가는
정책을 눈감고 바꾸는 것**과 같습니다. 프롬프트는 `llm/` 의 버전·드리프트 경로를
지나야 하고, 그래프 코드에 문자열로 직접 넣지 않습니다.

## 스트리밍 형식은 노드가 모릅니다

SSE 이벤트 형식은 `stream/`·presentation 어댑터가 갖습니다. 노드가 응답 wire 형식을
직접 만들기 시작하면 그래프가 presentation 이 된 것입니다.
