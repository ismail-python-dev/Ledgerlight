"""Celery tasks: thin wrappers that run pipeline stages with retries.

Error policy
  CorruptFileError        -> document failed, never retried (retrying cannot fix the file)
  transient (LLM, DB, S3) -> retried with exponential backoff, up to MAX_RETRIES; then job `dead`
                             and document failed (reprocess via the API)
  anything else           -> document failed with the error, logged with traceback
"""
from __future__ import annotations

import logging
import os

from botocore.exceptions import BotoCoreError, ClientError
from celery import Celery, chord, group
from sqlalchemy.exc import OperationalError

from . import pipeline
from .config import get_settings
from .db import SessionLocal
from .extract.llm import LLMError
from .ingest.types import CorruptFileError
from .models import JobStage

log = logging.getLogger(__name__)
MAX_RETRIES = 3
RETRYABLE = (LLMError, OperationalError, ClientError, BotoCoreError, ConnectionError, TimeoutError)

_s = get_settings()
celery_app = Celery("invoice_intel", broker=_s.redis_url, backend=_s.redis_url)
celery_app.conf.update(
    task_serializer="json", accept_content=["json"], result_serializer="json", result_expires=3600,
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_always_eager=os.environ.get("CELERY_EAGER") == "1", task_eager_propagates=False,
)


def _run(task, document_id: int, stage: JobStage, page_no: int | None, fn) -> bool:
    with SessionLocal() as session:
        try:
            fn(session)
            return True
        except CorruptFileError as e:
            pipeline.fail_document(session, document_id, e)
        except RETRYABLE as e:
            if task.request.retries >= MAX_RETRIES:
                pipeline.mark_job_dead(session, document_id, stage, page_no)
                pipeline.fail_document(session, document_id, f"{stage.value} failed after retries: {e}")
            else:
                log.warning("doc %s %s attempt %d failed, retrying: %s", document_id, stage.value,
                            task.request.retries + 1, e)
                raise task.retry(exc=e, countdown=min(60, 2 ** (task.request.retries + 1)))
        except Exception as e:  # noqa: BLE001
            log.exception("doc %s %s crashed", document_id, stage.value)
            pipeline.fail_document(session, document_id, f"internal error in {stage.value}: {type(e).__name__}: {e}")
    return False


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="process_document")
def process_document(self, document_id: int) -> None:
    def run(session):
        n = pipeline.start(session, document_id)
        if n is None:
            pipeline.ingest_nonpdf(session, document_id)
            finalize_task.delay(document_id)  # separate task: an LLM retry does not redo OCR
        else:
            chord(group(ingest_page_task.si(document_id, p) for p in range(1, n + 1)),
                  finalize_task.si(document_id)).apply_async()
    _run(self, document_id, JobStage.ingest, None, run)


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="ingest_page")
def ingest_page_task(self, document_id: int, page_no: int) -> bool:
    return _run(self, document_id, JobStage.page, page_no, lambda s: pipeline.ingest_page(s, document_id, page_no))


@celery_app.task(bind=True, max_retries=MAX_RETRIES, name="finalize")
def finalize_task(self, document_id: int) -> bool:
    return _run(self, document_id, JobStage.finalize, None, lambda s: pipeline.finalize(s, document_id))
