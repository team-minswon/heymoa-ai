# 데이터셋 규격

실험이 먹는 원천 데이터는 둘입니다. **전사**와 **사용자 프롬프트**입니다. 스냅숏·명제·승인
항목·노트 맥락은 전부 그 둘에서 파생되거나 앞 단계의 산출입니다.

## 본문은 원격에 안 올립니다

이 레포에 커밋하는 것은 **카드와 색인과 샘플**입니다. 전사 본문은 개인정보이고 외부
데이터셋은 재배포가 막힌 경우가 많습니다. `.gitignore` 가 `datasets/store/` 와
`datasets/*/*/raw/` 를 빼고 있어서 실수로 `git add` 해도 안 들어갑니다.

색인만 커밋해도 본문이 없는 사람이 무엇이 있는지 알고, 실험이 어느 표본을 썼는지
`content_sha` 로 대조됩니다.

## 본문을 어떻게 얻나

카드의 `access` 가 답합니다. 받는 법은 카드마다 다르므로 `fetch` 에 적습니다 — 여기에
한 가지 방법을 못 박으면 데이터셋을 하나 더할 때마다 이 문서를 고쳐야 합니다.

| `access` | 무엇 | `fetch` 에 적는 것 |
|---|---|---|
| `public` | 공개된 것. AIHub·HuggingFace·논문 부록 | 받는 명령이나 주소, 가입이 필요하면 그 절차 |
| `internal` | 우리 배포에서 뽑았거나 재배포가 막힌 것 | 팀 안에서 주고받는 경로. 사내 스토리지나 직접 전달 |

`redistributable` 은 **우리가 그것을 다시 배포해도 되나**입니다. `access` 와 다릅니다 —
공개된 것을 받아 왔어도 다시 뿌리면 안 되는 라이선스가 있습니다. 거짓이면 원격에 올리지
않고 색인만 남깁니다.

## 이름

```
<출처>-<단위>-<크기>        synthetic-meetings-2 · aihub-sessions-8872 · youtube-talks-300
```

실험 번호나 조건 이름을 데이터셋 이름에 넣지 않습니다. 그것은 실험 폴더가 듭니다.

## 자리

```
datasets/
├── cards/<이름>.yaml         출처·라이선스·접근·크기. 정본입니다
├── index/<이름>/*.jsonl      세션 메타와 관계 정답. 사람이 리뷰에서 읽습니다
├── samples/<이름>/*.json     공개 가능한 소수. 단위 테스트가 씁니다
└── store/<이름>/             본문 전량. 추적하지 않습니다
```

카드의 `visibility` 가 `structure_only` 면 명제 내용과 관계 사유가 색인에서 빠지고 식별자와
종류만 남습니다. 합성 데이터셋은 `full` 이라 전부 커밋합니다.

## 노드 다섯과 엣지 넷

관계를 데이터로 들고 있어야 회의 간 연결과 프로젝트 간 연결 실험의 입력과 정답이 같은 곳에서
나옵니다.

| 노드 | 무엇 |
|---|---|
| `session` | 전사 세션 하나 |
| `utterance` | 발화. 세션에 속합니다 |
| `proposal` | 명제. 세션에서 나옵니다 |
| `approved` | 승인 항목. 프로젝트의 기억입니다 |
| `project` | 프로젝트 |

| 엣지 | 잇는 것 | 어휘의 정본 |
|---|---|---|
| `citation` | proposal → utterance | `domain/value_objects/change.py` 의 `CitationRole` |
| `meeting_link` | proposal → proposal | `domain/value_objects/meeting_relation.py` |
| `project_link` | approved → approved | `domain/value_objects/project_relation.py` |
| `membership` | session → project | 순서만 |

어휘 값을 이 문서에 옮겨 적지 않습니다. enum 이 정본이고 바뀌면 여기가 낡습니다.

## 형식

| 무엇 | 형식 | 왜 |
|---|---|---|
| 카드 | YAML | 사람이 씁니다 |
| 색인 | JSONL | 줄 단위 diff 가 리뷰에서 읽힙니다 |
| 샘플 | pretty JSON | 손으로 쓰고 손으로 읽습니다 |
| 본문 | Parquet | 압축되고 컬럼형이라 필요한 열만 읽습니다. 외부 데이터셋이 대개 이미 Parquet 입니다 |

## 벡터

임베딩은 본문 옆에 모델별로 둡니다.

```
store/<이름>/vectors/<모델>@<차원>/
├── meta.yaml       모델·차원·게이트웨이·생성 시각·텍스트 수·토큰·비용·토크나이저 버전
└── chunks.parquet  text_sha, vector
```

모델과 차원이 디렉터리 이름에 있어서 다른 모델로 만든 벡터를 집어 쓰는 일이 막힙니다. 없는
텍스트는 record 모드에서 계산해 넣고 replay 모드에서는 실패합니다.

## 카드가 정본입니다

실험 정의가 가리키는 이름과 카드의 단위·크기가 어긋나면 실행 전에 막힙니다. 설정에 이름이
있는 것과 데이터가 있는 것은 다릅니다.
