"""노트 · 프로젝트 · 채팅 삭제와 회의 승인 사건을 받는 lane 입니다."""

import httpx

from heymoa.application.services.meeting_review_approval import MeetingReviewApprovedHandler
from heymoa.application.services.note_deletion import DeletedNoteSweepService, NoteDeletedHandler
from heymoa.application.services.scope_deletion import ChatDeletedHandler, ProjectDeletedHandler
from heymoa.infrastructure.injection import Registry
from heymoa.infrastructure.observability.knowledge.project_knowledge_index import (
    MeasuredProjectKnowledgeIndex,
)
from heymoa.infrastructure.observability.queue_consumer import QueueConsumerObserver
from heymoa.infrastructure.persistence.deletion.note_dao import DeletedNoteDao
from heymoa.infrastructure.persistence.deletion.scope_dao import DeletedScopeDao
from heymoa.infrastructure.policies.loading import Policies
from heymoa.infrastructure.runtime.adapters import build_sqs_client
from heymoa.infrastructure.runtime.config import Settings
from heymoa.infrastructure.runtime.lanes import Lane, LaneParts
from heymoa.infrastructure.runtime.shared import build_knowledge_sync, build_meeting_record_sync
from heymoa.infrastructure.runtime.workers import WorkerSupervisor
from heymoa.infrastructure.workers.deleted_note_sweep import (
    SWEEP_INTERVAL_SECONDS,
    DeletedNoteSweepWorker,
)
from heymoa.infrastructure.workers.queue.server_events import SqsConsumer
from heymoa.infrastructure.workers.queue_events import (
    parse_chat_deleted,
    parse_meeting_review_approved,
    parse_note_deleted,
    parse_project_deleted,
    subscribe,
)

__all__ = ["DeletionLane", "deleted_note_sweep", "queue_consumer"]


class DeletionLane(Lane):
    name = "deletion"

    def build(self, parts: LaneParts, workers: WorkerSupervisor) -> None:
        registry, server = parts.opened.registry, parts.opened.server
        consumer = queue_consumer(
            parts.settings, parts.policy, registry, server, parts.shared.knowledge_index
        )
        workers.add(consumer, "queue")
        workers.add(deleted_note_sweep(registry), "deleted-note-sweep")


def queue_consumer(
    settings: Settings,
    policies: Policies,
    registry: Registry,
    server: httpx.AsyncClient,
    knowledge_index: MeasuredProjectKnowledgeIndex,
) -> SqsConsumer:
    scopes = registry.get(DeletedScopeDao)
    approvals = MeetingReviewApprovedHandler(
        build_knowledge_sync(settings, policies, knowledge_index, server),
        build_meeting_record_sync(settings, policies, registry, server),
    )
    return SqsConsumer(
        build_sqs_client(settings.aws.region),
        settings.deletion.queue_name,
        {
            "NOTE_DELETED": subscribe(
                parse_note_deleted, NoteDeletedHandler(registry.get(DeletedNoteDao))
            ),
            "PROJECT_DELETED": subscribe(parse_project_deleted, ProjectDeletedHandler(scopes)),
            "CHAT_DELETED": subscribe(parse_chat_deleted, ChatDeletedHandler(scopes)),
            "MEETING_REVIEW_APPROVED": subscribe(parse_meeting_review_approved, approvals),
        },
        observer=QueueConsumerObserver(),
    )


def deleted_note_sweep(registry: Registry) -> DeletedNoteSweepWorker:
    service = DeletedNoteSweepService(registry.get(DeletedNoteDao))
    return DeletedNoteSweepWorker(service, interval_seconds=SWEEP_INTERVAL_SECONDS)
