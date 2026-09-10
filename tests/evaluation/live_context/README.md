# Live Context 평가

개발 중에는 공개 합성 fixture의 진단용 18개 case를 실제 OpenAI로 확인합니다.
APP-466 전체 상태 기계와 이 평가가 증명하는 범위는
[`implementation-and-verification.md`](../../../docs/issues/APP-466-live-dispatch/implementation-and-verification.md)에
정리되어 있습니다.

- CREATE: 이견과 별개로 새 ISSUE를 만듭니다.
- CORRECT: 생략된 주어를 이전 문맥에서 복원해 기존 DECISION을 고칩니다.
- RETRACT: 명시적으로 철회한 DECISION을 닫습니다.
- RESOLVE: 답이 나온 QUESTION을 결과와 함께 해결합니다.
- AGENDA: 회의 시작에 사회자가 이름 붙여 선언한 주제만 새 AGENDA 로 만듭니다. 회의 앞부분 밖의 AGENDA 는 코드가 버립니다.
- 다음 회의 안건: "다음 회의에서 X를 논의한다"는 안건이 아니라 그 회의에 대한 DECISION입니다.
- ignore: 내용 없이 다음 안건으로 넘어가는 진행 발화에서 durable 출력을 만들지 않습니다.
- 경계: 제안·미발생 위험·미검증 가설을 DECISION·ISSUE·INSIGHT로 과잉 분류하지 않습니다.
- 복합 발화: 네 durable facet을 각각 만들고 불완전한 QUESTION을 닫지 않습니다.

이 평가는 실제 모델 호출을 case당 한 번 수행합니다.

**어디로 나가는지는 `GATEWAY_BASE_URL`이 정하고, 그것을 막는 검사는 없습니다.** 로컬 대역을 가리킨 채 돌리면 그 응답을 진짜 모델의 답으로 채점합니다 — 돌리기 전에 값을 확인하세요.

```bash
LLM_API_KEY=<secret> \
uv run pytest tests/evaluation/live_context/test_public_smoke.py \
  -m eval -s --log-cli-level=INFO
```

기본 `uv run pytest`에서는 `eval` marker가 제외되어 비용이 발생하지 않습니다. 이 smoke는 빠른 회귀 확인이며, 비공개 TRAIN/DEV/TEST 품질 gate를 대체하지 않습니다.

대상 classifier는 18회 호출하고 judge는 열여덟 결과와 정답·환각·누락 calibration 세 개를 한 요청으로
채점합니다. 평가가 끝나면 `LIVE_CONTEXT_PUBLIC_EVAL=` 뒤에 JSON 한 줄을 출력합니다. 이 결과에는 dataset
version과 요청·완료 case, classifier의 모델·prompt·tokenizer·shortlist version, case별 실제 의미
단위와 saturation, matcher·judge 실패가 들어갑니다. 대상 모델 18회 각각의 지연·token·provider
request ID와 judge의 지연·token도 같은 JSON 안에서 서로 분리해 기록합니다. CI log에서 이 줄을
그대로 보존하면 모델이나 prompt 변경 전후를 case 단위로 대조할 수 있습니다.

합격 여부는 deterministic semantic-unit matcher와 무출력 반례가 결정합니다. Judge는 calibration을
통과한 경우에도 보조 진단일 뿐 matcher 실패를 덮지 않습니다. 이 공개 합성 dataset의 통과는 모델 변경
회귀를 빠르게 찾는 증거이며, 승인된 88-session private TRAIN/DEV/TEST production gate를 대신하지 않습니다.
