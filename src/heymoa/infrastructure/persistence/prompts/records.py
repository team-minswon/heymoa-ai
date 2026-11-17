"""프롬프트 버전과 활성화 이력 표입니다. 둘 다 바꾸지 않고 쌓기만 합니다."""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKeyConstraint, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from heymoa.application.dto.prompts import PromptOrigin
from heymoa.infrastructure.persistence.database.columns import Base, text_enum

__all__ = ["PromptActivationRecord", "PromptVersionRecord"]


class PromptVersionRecord(Base):
    __tablename__ = "prompt_versions"

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[str] = mapped_column(Text, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    origin: Mapped[PromptOrigin] = mapped_column(text_enum(PromptOrigin))
    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PromptActivationRecord(Base):
    """프롬프트 활성화 이력의 한 줄입니다. 이름의 활성 버전은 그 이름의 마지막 줄입니다."""

    __tablename__ = "prompt_activations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["name", "version"], ["prompt_versions.name", "prompt_versions.version"]
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text)
    version: Mapped[str] = mapped_column(Text)
    deploy_commit: Mapped[str] = mapped_column(Text)
    activated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
