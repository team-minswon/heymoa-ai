# 데이터셋 규격

실험이 먹는 원천 데이터는 둘입니다. **전사**와 **사용자 프롬프트**입니다. 스냅숏·명제·승인
항목·노트 맥락은 전부 그 둘에서 파생되거나 앞 단계의 산출입니다.

## 이름

```
<출처>-<단위>-<크기>        synthetic-meetings-2 · aihub-sessions-8872 · youtube-talks-300
```

회차 번호나 팔 이름을 데이터셋 이름에 넣지 않습니다. 그것은 회차 디렉터리가 듭니다.

## 자리

```
datasets/
├── cards/<이름>.yaml         출처·라이선스·단위·크기·공개 수준. 정본입니다
├── index/<이름>/*.jsonl      세션 메타와 관계 정답. 사람이 리뷰에서 읽습니다
├── samples/<이름>/*.json     공개 가능한 소수. 단위 테스트가 씁니다
└── store/<이름>/             본문 전량. 추적하지 않습니다
```

**본문을 커밋하지 않습니다.** AIHub 와 YouTube 는 재배포가 막히고, 실제 회의 전사는
개인정보입니다. 색인이 있으면 데이터가 없는 사람도 무엇이 있는지 알고, 회차가 어느 표본을
썼는지 `content_sha` 로 대조됩니다.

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
├── meta.yaml       모델·차원·게이트웨이·생성 시각·텍스트 수·토큰·비용·토크나이저 판
└── chunks.parquet  text_sha, vector
```

모델과 차원이 디렉터리 이름에 있어서 다른 모델로 만든 벡터를 집어 쓰는 일이 막힙니다. 없는
텍스트는 record 모드에서 계산해 넣고 replay 모드에서는 실패합니다.

## 카드가 정본입니다

회차 정의가 가리키는 이름과 카드의 단위·크기가 어긋나면 실행 전에 막힙니다. 설정에 이름이
있는 것과 데이터가 있는 것은 다릅니다.
