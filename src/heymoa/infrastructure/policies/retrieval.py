from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy

__all__ = ["TRANSCRIPT_SEARCH"]

TRANSCRIPT_SEARCH = TranscriptSearchPolicy(
    lanes=(RetrievalChannel.VECTOR, RetrievalChannel.TRIGRAM)
)
"""배포가 쓰는 전사 검색 축입니다.

**의미 축과 표면 축을 RRF 로 합칩니다.** 의미 축은 회의에서 쓴 말과 표면이 다른 환언을 찾고, 표면 축은
이름·숫자·약어처럼 정확한 낱말을 찾습니다. 표면 축은 임베딩이 밀린 회의도 찾아서, 회의 안 질의가
「색인이 아직 없다」로 끝나는 자리를 줄입니다. `transcript_units` 의 trgm GIN(`ix_transcript_units_trgm`,
0009)이 남아 있어 질의가 그것을 탑니다. 되돌리는 신호는 표면 축이 검색 지연 꼬리를 늘리거나, 합친 쪽이
의미 축 하나보다 회수가 낮을 때입니다.
"""
