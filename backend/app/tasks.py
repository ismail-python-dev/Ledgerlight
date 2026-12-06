"""Celery tasks: thin wrappers that run pipeline stages with retries and time limits.

  process_document -> chord(ingest_page x N) -> plan_extraction
                   -> chord(extract_segment x M) -> link -> index

Error policy
  CorruptFileError        -> document failed, never retried (retrying cannot fix the file)
  transient (LLM, DB, S3, -> retried with exponential backoff, up to MAX_RETRIES; then the job is `dead`
  soft time limit)           and the document failed — except one invoice's extraction, which becomes
                             a placeholder flagged EXTRACTION_FAILED so the rest of the document survives
  anything else           -> same as exhausted retries, logged with traceback

Every task finishes well inside the broker's visibility timeout, so a running task is never
redelivered to a second worker; a task redelivered after a crash is capped by MAX_JOB_ATTEMPTS.
"""
from __future__ import annotations

import logging
import os

from botocore.exceptions import BotoCoreError, ClientError
from celery import Celery, chord, group
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.exc import OperationalError

from . import pipeline
from .config import get_settings
from .db import SessionLocal
from .extract.llm import LLMError
from .ingest.types import CorruptFileError
from .models import JobStage

log = logging.getLogger(__name__)
MAX_RETRIES = 3
RETRYABLE = (LLMError, OperationalError, ClientError, BotoCoreError, ConnectionError, TimeoutError,
             SoftTimeLimitExceeded)
VISIBILITY_TIMEOUT_S = 7200

_s = get_settings()
celery_app = Celery("invoice_intel", broker=_s.redis_url, backend=_s.redis_url)
celery_app.conf.update(
    task_serializer="json", accept_content=["json"], result_serializer="json", result_expires=3600,
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": VISIBILITY_TIMEOUT_S},
    result_backend_transport_options={"visibility_timeout": VISIBILITY_TIMEOUT_S},
    task_always_eager=os.environ.get("CELERY_EAGER") == "1", task_eager_propagates=False,
)


def _run(task, document_id: int, stage: JobStage, page_no: int | None, fn, on_give_up=None) -> bool:
    """Run fn(session). on_give_up(session, error) replaces "fail the document" for stages whose
    failure should not sink the whole document."""
    give_up = on_give_up or (lambda s, e: pipeline.fail_document(s, document_id, e))
    with SessionLocal() as session:
        try:
            return fn(session) is not False
        except CorruptFileError as e:
            pipeline.fail_document(session, document_id, e)
        except RETRYABLE as e:
            if task.request.retries >= MAX_RETRIES:
                pipeline.mark_job_dead(session, document_id, stage, page_no)
                give_up(session, f"{stage.value} failed after retries: {e}")
            else:
                log.warning("doc %s %s attempt %d failed, retrying: %s", document_id, stage.value,
                            task.request.retries + 1, e)
                raise task.retry(exc=e, countdown=min(60, 2 ** (task.request.retries + 1)))
        except Exception as e:  # noqa: BLE001
            log.exception("doc %s %s crashed", document_id, stage.value)
            session.rollback()
            pipeline.mark_job_dead(session, document_id, stage, page_no)
            give_up(session, f"internal error in {stage.value}: {type(e).__name__}: {e}")
    return False


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="process_document", soft_time_limit=600, time_limit=660)
def process_document(self, document_id: int) -> None:
    def run(session):
        n = pipeline.ingest(session, document_id)
        if n is None:
            plan_extraction_task.delay(document_id)
        else:
            chord(group(ingest_page_task.si(document_id, p) for p in range(1, n + 1)),
                  plan_extraction_task.si(document_id)).apply_async()
    _run(self, document_id, JobStage.ingest, None, run)


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="ingest_page", soft_time_limit=300, time_limit=360)
def ingest_page_task(self, document_id: int, page_no: int) -> bool:
    return _run(self, document_id, JobStage.page, page_no, lambda s: pipeline.ingest_page(s, document_id, page_no))


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="plan_extraction", soft_time_limit=300, time_limit=360)
def plan_extraction_task(self, document_id: int) -> bool:
    def run(session):
        segments = pipeline.plan_segments(session, document_id)
        if segments:
            chord(group(extract_segment_task.si(document_id, seg) for seg in segments),
                  link_task.si(document_id)).apply_async()
        else:
            link_task.delay(document_id)
    return _run(self, document_id, JobStage.extract, None, run)


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="extract_segment", soft_time_limit=900, time_limit=960)
def extract_segment_task(self, document_id: int, seg: dict) -> bool:
    return _run(self, document_id, JobStage.extract, pipeline.segment_key(seg),
                lambda s: pipeline.extract_segment(s, document_id, seg),
                on_give_up=lambda s, e: pipeline.record_failed_segment(s, document_id, seg, e))


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="link", soft_time_limit=600, time_limit=660)
def link_task(self, document_id: int) -> bool:
    def run(session):
        if pipeline.link(session, document_id):
            index_task.delay(document_id)
    return _run(self, document_id, JobStage.finalize, None, run)


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="index", soft_time_limit=3000, time_limit=3300)
def index_task(self, document_id: int) -> bool:
    # search lags a little behind the results; a failed index must not hide extracted data
    return _run(self, document_id, JobStage.index, None, lambda s: pipeline.index(s, document_id),
                on_give_up=lambda s, e: log.error("doc %s indexing gave up: %s", document_id, e))
