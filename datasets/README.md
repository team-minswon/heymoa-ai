# 데이터셋 규격

실험이 먹는 원천은 둘입니다. **전사**와 **사용자 프롬프트**입니다. 스냅숏·명제·승인 항목·노트
맥락은 전부 그 둘에서 파생되거나 앞 단계의 산출입니다. 질의·관련도 판정(qrels)·라벨·케이스는
그 원천 위에 사람이나 앞 실험이 붙인 정답입니다.

## 지금 들어 있는 것

| 원천 | 카드 | 받는 곳 |
|---|---|---|
| heymoa-ontology `4e2f86a` | 17장 | 외부 공개 넷은 ontology 고정 커밋, 운영 DB 에서 뽑은 아홉은 받는 길을 아직 정하지 않았습니다 |
| 공개 회의록 시리즈 | 9장 | 상류 공개 git 과 고정 커밋 |
| AMI Meeting Corpus 1.7 | 1장 | AMI 배포처. CC BY 4.0 |
| 합성 | 32장 | 이 레포. 채팅 합본 셋(`chat-agent-pool-129`·`chat-agent-pool-177`·`chat-agent-pool-201`)은 원천 파일로 가는 링크입니다(아래 「합본」). 채팅 보류 셋 `synthetic-holdout-cases-40` 은 튜닝에 쓰지 않아 합본에 넣지 않습니다(규칙은 그 카드) |

카드는 `scripts.migrate_datasets` 의 하위 명령이 만듭니다. 손으로 고치지 않고 원본과 변환을
고쳐 다시 돌립니다.

```bash
uv run python -m scripts.migrate_datasets ontology --source ../heymoa-ontology
uv run python -m scripts.migrate_datasets notes --source ../datasets-store
uv run python -m scripts.migrate_datasets ami --source ../datasets-store/ami/manual
```

돌린 뒤 카드마다 검증기(`benchmarks/datasets/validate.py`)가 카드와 실물을 대조하고, 어긋나면
멈춥니다.

## 본문은 레포에 안 올립니다

이 레포에 커밋하는 것은 **카드와 색인과 샘플**뿐입니다. `store/` 에는 예외가 없습니다 —
재배포가 허락된 데이터셋도 본문은 받는 곳에서 받습니다. `.gitignore` 가 `datasets/store/` 와
`datasets/*/*/raw/` 를 빼고, `tests/unit/benchmarks/datasets/test_store_is_ignored.py` 가 그
줄이 지워지면 걸립니다.

실험 재현을 위해 벤치마크 결과 보관은 실행이 읽은 `store/<데이터셋>/` 스냅숏을 **비공개 결과 버킷**
(SSO 역할만 접근)에 올립니다. 레포·보고서 본문 같은 공개 자리에 싣는지는 카드의 `redistributable` 이
정합니다(`docs/design/experiments.md` 「결과 보관」).

**재배포가 막힌 데이터셋은 샘플을 만들지 않습니다.** 샘플은 커밋되므로 거기 발화를 넣는 순간
본문이 저장소에 들어갑니다. 그런 데이터셋은 본문이 없는 기계에서 샘플로 물러서지 못하고
`load_sessions` 가 멈추는 것이 맞습니다.

색인만 커밋해도 본문이 없는 사람이 무엇이 있는지 알고, 실험이 어느 표본을 썼는지
`content_sha` 로 대조됩니다. store 본문에서 읽는 세션은 색인의 `body_sha` 로 한 번 더 대조됩니다
(`docs/design/experiments.md` 「재현 근거」).

## 본문을 어떻게 얻나

카드의 `fetch` 가 답합니다. 받는 법이 데이터셋마다 달라서 여기에 한 가지를 못 박지 않습니다.

| `access` | 무엇 |
|---|---|
| `public` | 공개된 것. 상류 저장소·코퍼스 배포처·AI Hub |
| `internal` | 우리 배포에서 뽑았거나 재배포가 막힌 것 |

`redistributable` 은 **우리가 그것을 다시 배포해도 되나**입니다. `access` 와 다릅니다 —
공개된 것을 받아 왔어도 다시 뿌리면 안 되는 라이선스가 있습니다. 라이선스를 확인하지 못했으면
거짓으로 둡니다.

## 이름

```
<출처>-<단위의 복수형>-<크기>      synthetic-meetings-2 · tc39-plenary-meetings-274 · ami-meetings-171
```

실험 번호나 조건 이름을 데이터셋 이름에 넣지 않습니다. 그것은 실험 폴더가 듭니다.

## 자리

```
datasets/
├── cards/<이름>.yaml              출처·라이선스·접근·크기. 정본입니다
├── index/<이름>/<단위>.jsonl      한 줄이 단위 하나. 사람이 리뷰에서 읽습니다
├── samples/<이름>/*.json          재배포가 되는 소수. 단위 테스트가 씁니다
└── store/<이름>/                  본문 전량. 추적하지 않습니다
    ├── sessions.parquet             load_sessions 가 읽는 세션. 발화 텍스트가 있을 때
    ├── utterances.parquet
    ├── curated/*.parquet            원본의 정제본을 모양 그대로
    ├── raw/*.parquet                원본을 모양 그대로. 원본이 이 기계에 있을 때
    └── qrels.parquet                관련도 판정. 있을 때
```

`store/` 는 기계마다 다릅니다. 받을 수 있는 원본만 찹니다 — 운영 DB 에서 뽑은 원본은 팀이 받는 길이
아직 없어, 그 원본을 가진 기계에서만 `raw/` 와 세션이 섭니다.

**합본은 원천 파일마다 심볼릭 링크를 겁니다.** 로더·규칙 층·띄우기 전 지문 검사가 모두 `samples/<이름>/*.json` 과
`expect/*.json` 한 폴더만 읽어, 링크면 코드를 안 바꾸고 여러 데이터셋이 한 이름으로 읽힙니다. 복사본은 원천을 고칠 때
조용히 낡습니다. 원천을 고치면 그 원천을 담은 합본의 색인 `content_sha` 도 다시 적습니다.

**색인 파일 이름은 카드의 단위 그대로입니다** — `unit: session` 이면 `session.jsonl`. 복수형을
만들지 않습니다(`query` 가 `querys` 가 됩니다).

카드의 `visibility` 가 `structure_only` 면 색인에 식별자와 종류와 건수만 남습니다. **색인 필드
이름으로 `text`·`utterances`·`content` 를 쓰지 않습니다** — 검증기가 그 이름을 본문으로 보고
막습니다. 발화 수는 `utterance_count` 입니다.

## 화자 상태

제품의 `SpeakerState` 셋을 그대로 씁니다. 화자를 추측해서 맺지 않습니다.

| 상태 | 무엇 | 예 |
|---|---|---|
| `NAMED` | 발화마다 사람 이름에 맺혔다 | 참석자 명단이 있는 회의록 |
| `LABELED` | 화자 표기는 있는데 사람에 못 맺었다 | AMI 채널 `A`~`D`, 명단에 없는 화자 |
| `NONE` | 화자 표기가 없다 | MeetingBank, 대화가 없는 문서 |

회의록 명단에서 두 사람에게 걸리는 키(겹치는 첫 이름)는 버립니다. 먼저 나온 사람에게 붙이면
오귀속이 됩니다.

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
| `meeting_link` | proposal → proposal | **아직 이 레포에 어휘가 없습니다** |
| `project_link` | approved → approved | **아직 이 레포에 어휘가 없습니다** |
| `membership` | session → project | 순서만 |

어휘 값을 이 문서에 옮겨 적지 않습니다. enum 이 정본이고 바뀌면 여기가 낡습니다. 관계 둘의 어휘는
그것을 판정하는 실험이 붙을 때 enum 으로 생기고, 그때 이 표가 그 자리를 가리킵니다.

## 형식

| 무엇 | 형식 | 왜 |
|---|---|---|
| 카드 | YAML | 사람이 읽습니다 |
| 색인 | JSONL | 줄 단위 diff 가 리뷰에서 읽힙니다 |
| 샘플 | pretty JSON | 손으로 쓰고 손으로 읽습니다 |
| 본문 | Parquet 하나 | 원본이 jsonl·markdown·XML·qrels 여도 parquet 으로 바꿉니다. 다음 데이터셋에서 형식을 다시 정하지 않으려는 것입니다 |

세션 본문은 `load_sessions` 가 읽는 `sessions.parquet`·`utterances.parquet` 두 파일입니다. 열
이름은 `TranscriptSession` 을 덤프한 것이라 따로 적지 않습니다.

**발화 번호는 둘입니다.** `sequence` 는 제품의 전사 좌표라 세션마다 1 부터 빈틈 없이 이어지고,
세션을 만들 때 검사합니다. `source_sequence` 는 원본 데이터셋의 번호이고 qrels 와 라벨이 이것으로
발화를 가리킵니다 — ontology 원본 세션은 발췌라 68 에서 시작하거나 빈 발화를 뺀 자리가 빕니다.
회의록과 AMI 는 원본에 번호가 없어 `source_sequence` 가 비어 있습니다.

## 시각

**회의록과 MeetingBank 에는 시각이 없어 `finalized_after_ms` 가 0 입니다.** 순서만 갖습니다.
우리 회의 전사는 원본의 `ended_at_ms` 를 끝 시각으로 씁니다.
AMI 는 세그먼트의 실제 끝 시각이지만, `restore.to_transcript` 가 겹치지 않는 순서를 만들면서
채널이 겹쳐 말한 발화의 끝을 밉니다(발화의 약 37%). 발화 시각이나 말 겹침을 재는 실험은 이
경로로 하지 않습니다.

## 벡터

임베딩은 본문 옆에 모델별로 둡니다.

```
store/<이름>/vectors/<모델>@<차원>/
├── meta.yaml       모델·차원·게이트웨이·생성 시각·텍스트 수·토큰·비용·토크나이저 버전
└── chunks.parquet  text_sha, vector
```

모델과 차원이 디렉터리 이름에 있어서 다른 모델로 만든 벡터를 집어 쓰는 일이 막힙니다. 없는
텍스트는 record 모드에서 계산해 넣고 replay 모드에서는 실패합니다.

## 언어와 참조

카드 `description` 의 `- language: ko` 한 줄이 표본 언어입니다. 보고서가 지표마다 이것을 붙이고,
없으면 "미상" 입니다.

AMI 색인의 `abstract`·`actions`·`decisions` 가 회의 분석의 참조 항목입니다(`overview`·`action_items`·
`decisions` 에 대응, `benchmarks/datasets/references.py`). 요약이 없는 회의는 참조 0건으로 결측이고,
한국어 데이터셋에는 참조가 없습니다.

판정자 앵커(등급을 아는 산출)는 데이터셋 본문과 같은 규칙을 따릅니다. 재배포가 되는 데이터셋은
`index/<이름>/anchors.jsonl`, 안 되는 것은 `store/<이름>/anchors.jsonl` 입니다. 아직 만든 앵커는
없습니다.

## 카드가 정본입니다

실험 정의가 가리키는 이름과 카드의 단위·크기가 어긋나면 실행 전에 막힙니다. 설정에 이름이
있는 것과 데이터가 있는 것은 다릅니다.
