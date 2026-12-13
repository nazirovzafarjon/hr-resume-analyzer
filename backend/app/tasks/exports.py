"""Celery background tasks for generating file exports (PDF, XLSX, DOCX).

Workloads are routed to the dedicated ``exports`` queue. Generated files are kept
in file storage under ``exports/`` (encrypted at rest, like every stored file).
"""

from __future__ import annotations

import logging
from pathlib import PurePosixPath
from typing import Any, cast, get_args

from celery import Task

from app.core.celery_app import celery_app
from app.core.file_storage import get_file_storage, validate_key
from app.core.database import SessionLocal
from app.schemas.export import ExportFilters, ExportResource
from app.services.export_service import ExportService

logger = logging.getLogger(__name__)


@celery_app.task(
    bind=True,
    name="app.tasks.exports.generate_export_task",
    max_retries=1,
    default_retry_delay=5,
    acks_late=True,
)
def generate_export_task(
    self: Task,
    resource: str,
    filters: dict[str, Any] | None,
    columns: list[str] | None,
    format: str,
    owner_id: int | None = None,
    output_filename: str | None = None,
) -> dict[str, Any]:
    """Generate a table export file in the background.

    Args:
        self: Bound Celery task.
        resource: Target table resource ('applications', 'jobs', 'interviews').
        filters: Column filters to apply.
        columns: List of columns to include.
        format: Export format ('pdf', 'xlsx', 'docx').
        owner_id: HR user ID for data scoping (None for admin).
        output_filename: Optional target filename override.

    Returns:
        dict containing export summary and file metadata.
    """
    logger.info(
        "Celery task generate_export_task[id=%s, resource=%s, format=%s, owner_id=%s]",
        self.request.id,
        resource,
        format,
        owner_id,
    )

    with SessionLocal() as db:
        service = ExportService(db, owner_id)
        try:
            filters_obj: ExportFilters | None = None
            if isinstance(filters, dict):
                filters_obj = ExportFilters(**filters)
            elif isinstance(filters, ExportFilters):
                filters_obj = filters

            if resource not in get_args(ExportResource):
                raise ValueError(f"Unknown export resource: {resource}")
            file_stream, default_filename, record_count = service.export(
                resource=cast(ExportResource, resource),
                filters=filters_obj or ExportFilters(),
                columns=columns or [],
                format=format,
            )

            # Only a plain file name: a path in output_filename is refused.
            filename = PurePosixPath(output_filename or default_filename).name
            key = validate_key(f"exports/{filename}")

            file_bytes = file_stream.getvalue()
            get_file_storage().save(key, file_bytes)

            logger.info(
                "Export generated successfully: filename=%s, records=%d, size_bytes=%d",
                filename,
                record_count,
                len(file_bytes),
            )

            return {
                "status": "completed",
                "filename": filename,
                "record_count": record_count,
                "file_size": len(file_bytes),
                "format": format,
                "relative_path": f"exports/{filename}",
            }

        except (ValueError, KeyError) as exc:
            logger.warning("Export generation validation error: %s", exc)
            return {
                "status": "invalid_parameters",
                "error": str(exc),
            }
        except Exception as exc:
            logger.exception("Export generation failed: %s", exc)
            return {
                "status": "failed",
                "error": str(exc),
            }
