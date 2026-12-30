"""Authenticated PDF upload, status, listing, rename, stream, retry, and delete routes."""

import re
import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile, status
from fastapi.responses import StreamingResponse

from app.api.deps import (
    CurrentUserDep,
    DbSessionDep,
    SettingsDep,
    StorageProviderDep,
)
from app.core.exceptions import PayloadTooLargeError, ServiceUnavailableError
from app.core.security import extract_client_ip
from app.providers.errors import ProviderConfigurationError, ProviderError
from app.schemas.document import (
    DocumentDeleteResponse,
    DocumentListResponse,
    DocumentRenameRequest,
    DocumentResponse,
    DocumentStatus,
    DocumentStatusResponse,
)
from app.services.documents import DocumentService
from app.services.limits import enforce_auth_rate_limit

router = APIRouter(prefix="/documents", tags=["documents"])
_SAFE_HEADER_NAME_RE = re.compile(r"[^A-Za-z0-9._ -]")


def _notify_worker(request: Request) -> None:
    worker = getattr(request.app.state, "job_worker", None)
    if worker is not None:
        worker.notify()


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
    file: Annotated[UploadFile, File(...)],
    title: Annotated[str | None, Form()] = None,
) -> DocumentResponse:
    """Upload a study PDF safely, store privately, and queue durable ingestion."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(
        db,
        scope="documents:upload",
        client_ip=f"{current_user.id}:{client_ip}",
        settings=settings,
        max_attempts=settings.upload_rate_limit_max_attempts,
        window_seconds=settings.upload_rate_limit_window_seconds,
    )

    content_length = request.headers.get("Content-Length")
    if content_length:
        try:
            # Allow modest multipart boundary/form overhead above raw PDF size limit
            if int(content_length) > settings.max_upload_bytes + 262_144:
                raise PayloadTooLargeError(
                    f"Upload exceeds the maximum allowed size of "
                    f"{settings.max_upload_bytes // (1024 * 1024)} MB."
                )
        except ValueError:
            pass

    doc = await DocumentService(db=db, settings=settings, storage=storage).upload_pdf(
        user=current_user,
        upload=file,
        title=title,
    )
    _notify_worker(request)
    return doc


@router.get("", response_model=DocumentListResponse)
def list_documents(
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
    status_filter: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentListResponse:
    """List the authenticated user's active documents."""
    return DocumentService(db=db, settings=settings, storage=storage).list_documents(
        user=current_user,
        status=status_filter,
        search=q,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
) -> DocumentResponse:
    """Return metadata for an owned document."""
    return DocumentService(db=db, settings=settings, storage=storage).get_document(
        document_id=document_id,
        user=current_user,
    )


@router.get("/{document_id}/status", response_model=DocumentStatusResponse)
def get_document_status(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
) -> DocumentStatusResponse:
    """Return processing status for an owned document."""
    return DocumentService(db=db, settings=settings, storage=storage).get_document_status(
        document_id=document_id,
        user=current_user,
    )


@router.patch("/{document_id}", response_model=DocumentResponse)
def rename_document(
    document_id: uuid.UUID,
    payload: DocumentRenameRequest,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
) -> DocumentResponse:
    """Rename an owned document."""
    return DocumentService(db=db, settings=settings, storage=storage).rename_document(
        document_id=document_id,
        user=current_user,
        new_title=payload.title,
    )


@router.post("/{document_id}/retry", response_model=DocumentResponse)
def retry_document(
    document_id: uuid.UUID,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
) -> DocumentResponse:
    """Retry ingestion on an eligible failed document."""
    doc = DocumentService(db=db, settings=settings, storage=storage).retry_document(
        document_id=document_id,
        user=current_user,
    )
    _notify_worker(request)
    return doc


@router.post("/{document_id}/reindex", response_model=DocumentResponse)
def reindex_document(
    document_id: uuid.UUID,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
) -> DocumentResponse:
    """Queue durable vector reindexing from persisted PostgreSQL document chunks."""
    client_ip = extract_client_ip(request, settings.trusted_proxy_count)
    enforce_auth_rate_limit(
        db,
        scope="documents:reindex",
        client_ip=f"{current_user.id}:{client_ip}",
        settings=settings,
        max_attempts=settings.upload_rate_limit_max_attempts,
        window_seconds=settings.upload_rate_limit_window_seconds,
    )
    doc = DocumentService(db=db, settings=settings, storage=storage).reindex_document(
        document_id=document_id,
        user=current_user,
    )
    _notify_worker(request)
    return doc


@router.delete("/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(
    document_id: uuid.UUID,
    request: Request,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
) -> DocumentDeleteResponse:
    """Delete an owned document and enqueue durable storage/vector cleanup."""
    DocumentService(db=db, settings=settings, storage=storage).delete_document(
        document_id=document_id,
        user=current_user,
    )
    _notify_worker(request)
    return DocumentDeleteResponse(id=document_id)


@router.get("/{document_id}/file")
async def stream_document_file(
    document_id: uuid.UUID,
    current_user: CurrentUserDep,
    db: DbSessionDep,
    settings: SettingsDep,
    storage: StorageProviderDep,
) -> StreamingResponse:
    """Stream the raw PDF through an ownership-checked authenticated endpoint."""
    doc = DocumentService(
        db=db, settings=settings, storage=storage
    ).get_owned_document_or_404(document_id=document_id, user=current_user)

    try:
        info = await storage.head(doc.storage_key)
    except ProviderConfigurationError as exc:
        raise ServiceUnavailableError("Object storage provider is not configured.") from exc
    except ProviderError as exc:
        raise ServiceUnavailableError("Unable to access stored PDF.") from exc

    if info is None:
        raise ServiceUnavailableError("Stored PDF file is currently unavailable.")

    safe_download_name = (
        _SAFE_HEADER_NAME_RE.sub("_", doc.original_filename).strip() or "document.pdf"
    )
    headers = {
        "Content-Disposition": f'inline; filename="{safe_download_name}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    return StreamingResponse(
        storage.stream_get(doc.storage_key),
        media_type="application/pdf",
        headers=headers,
    )
