from heymoa.application.policies.retrieval import RetrievalChannel, TranscriptSearchPolicy

__all__ = ["TRANSCRIPT_SEARCH"]

TRANSCRIPT_SEARCH = TranscriptSearchPolicy(
    lanes=(RetrievalChannel.VECTOR, RetrievalChannel.TRIGRAM)
)
"""배포가 쓰는 전사 검색 축입니다. 의미 축과 표면 축을 RRF 로 합칩니다."""
