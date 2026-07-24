# APP-161 분석 callbackUrl 경로·analysisId를 계약과 일치 검증

## 문제

APP-160은 callbackUrl의 origin만 강제한다. `http://server/not-found`처럼 origin은 맞고
경로만 틀린 URL이 202로 접수되고, 분석을 끝낸 notifier가 404를 받아 성공·실패 callback이
모두 유실된다.

계약(`../docs` origin/main `contracts/openapi3-ai.yml`)은 callbackUrl을
`{origin}/internal/v1/callbacks/analyses/{analysisId}`로 못박는다.
`contracts/openapi3-server.yml`에도 같은 경로가 실재함을 확인했다(2026-07-25).

## 어디서 막나

```mermaid
flowchart LR
    A[요청 수신] --> B["pydantic 검증<br/>`CreateAnalysisRequest`"]
    B --> C["origin 검증 (라우트)<br/>APP-160"]
    C --> D[202 + enqueue]
    B -->|"경로·analysisId 불일치<br/>**여기 추가**"| E[400 INVALID_REQUEST]
    C -->|origin 불일치| E
```

경로 검증은 `CreateAnalysisRequest`의 `model_validator(mode="after")`에 둔다.

- analysisId와 callbackUrl이 둘 다 payload 안에 있어 settings가 필요 없다.
  origin 검증이 라우트에 있는 이유(settings 접근)가 여기엔 없다
- pydantic 오류는 기존 핸들러가 400(`INVALID_REQUEST`)으로 바꾼다. 새 배선이 없다

## 규칙

- `urlsplit(callbackUrl).path`가 `/internal/v1/callbacks/analyses/{analysisId}`와 정확히
  일치해야 한다. 대소문자·trailing slash 차이도 불일치다
- query·fragment가 붙어 있으면 불일치다. 계약이 URL 전체 형태를 고정하므로 남는 부분을
  허용할 이유가 없다
- 경로 패턴의 출처는 상수 `CALLBACK_PATH` 한 곳이다. 주석으로 계약 파일을 가리키고,
  Field description·예시도 이 상수에서 만든다. 계약이 바뀌면 이 상수 한 줄만 고친다

## 일부러 안 하는 것

- 계약 파일을 런타임에 파싱해서 경로를 얻는 것. `../docs`는 배포 환경에 없다.
  상수 + 계약 링크 주석이 결합의 최소치다
- percent-encoding 정규화. analysisId는 13자 TSID(영숫자)라 인코딩이 갈릴 문자가 없다

## 성공 기준

- origin은 맞고 경로가 틀린 callbackUrl(경로 오타, analysisId 불일치, query 부착)이
  202 전에 400으로 막힌다 (e2e)
- 계약대로의 정상 callbackUrl은 그대로 202 통과한다 (기존 e2e 유지)
- 기존 e2e `test_callbackUrl이_같은_origin이면_202다`는 이 변경으로 의미가 바뀌므로
  계약 경로 일치 케이스로 고쳐 쓴다
