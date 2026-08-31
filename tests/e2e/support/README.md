# 실시간 맥락 분류 E2E 지원 서버

이 폴더의 두 FastAPI 앱은 `heymoa-ai -> heymoa-server` 전체 흐름을 로컬에서 검증할 때 사용합니다.

- `live_context_openai.py`: OpenAI Responses API의 streaming tool-call 계약을 재현합니다. 회의 전사에서 배포 결정과 담당자 action item을 반환합니다.
- `live_context_server_proxy.py`: 첫 apply는 실제 server에 커밋한 뒤 AI에는 503을 반환합니다. 다음 poll에서 recovery GET으로 결과를 회수하는지 검증합니다.

5초 단위 검증은 다음 설정을 사용합니다. poll은 새 데이터 확인 주기이고 time threshold는 아직 처리하지 않은 첫 segment가 batch로 확정되기까지의 시간입니다. 따라서 고정된 회의 시간축 `[0..5]`, `[5..10]` window가 아니라 age 기반 flush입니다.

```dotenv
LIVE_CONTEXT_ENABLED=true
LIVE_CONTEXT_POLL_INTERVAL_SECONDS=1.0
LIVE_CONTEXT_TIME_THRESHOLD_SECONDS=5.0
LIVE_CONTEXT_TOKEN_THRESHOLD=10000
```

로컬 결정론적 모델 대역을 쓰려면 다음처럼 설정합니다.

```dotenv
LLM_API_KEY=e2e-test
GATEWAY_BASE_URL=http://127.0.0.1:18001/v1
```

실제 게이트웨이 호출로 바꿀 때는 같은 E2E에서 `GATEWAY_BASE_URL`을 게이트웨이 주소로 두고 유효한 키만 전달합니다.

```dotenv
LLM_API_KEY=<secret>
```

실제 모델 응답은 비결정적이므로 문구 전체를 고정하지 않습니다. terminal 결과, candidate/evidence 존재, watermark 전진, 같은 runKey replay 무중복 같은 계약 불변식을 검사합니다. 키나 모델 응답 원문은 저장하거나 로그에 남기지 않습니다.
