# APP-1656 설정 표준 — lane 별 설정

부모: [APP-1632](../APP-1632-heymoa-ai-refactor/plan.md). APP-1636 에서 나눴다.

lane 하나에만 걸리는 스위치를 `RuntimeSettings` 에서 lane 마다 한 클래스로 뺀다. **환경변수 이름은 그대로**라 배포는 안 바뀐다.

| 클래스 | 환경변수 | 읽는 자리 |
|---|---|---|
| `ChatSettings` | `EXTERNAL_WRITES_ENABLED` | `ChatLane` |
| `LiveSettings` | `LIVE_CONTEXT_ENABLED` · `LIVE_RELATIONS_ENABLED` | `LiveLane.is_enabled` · 관계 흐름 |
| `MeetingAnalysisSettings` | `ANALYSIS_CONSUMER_ENABLED` · `ANALYSIS_QUEUE_NAME` · `ANALYSIS_WORKERS` · `ANALYSIS_INTAKE_MAX_LOOP_LAG_SECONDS` | `MeetingAnalysisLane` · 루프 지연 감시 |
| `DeletionSettings` | `SQS_CONSUMER_ENABLED` · `SQS_QUEUE_NAME` | `DeletionLane` |
| `AwsSettings` | `AWS_REGION` | SQS 클라이언트 둘. 시크릿 읽기는 설정보다 먼저라 직접 읽는다 |

`RuntimeSettings` 에는 프로세스 전체 스위치(내부 인증 · lab 경로 · 정책 manifest)만 남는다.

## 확인

- `test_settings` 의 환경변수 이름 대조가 그대로 통과(이름 불변)
- 설정 조립과 lane 테스트
