"""Controladores REST para upload pré-assinado e entrega segura de mídias de Flashcards."""

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import Response
from pydantic import BaseModel, Field

from src.adapters.storage.media_storage import get_media_storage
from src.application.ports.media_storage import (
    IMediaStorage,
    normalize_mime_type,
)
from src.application.use_cases.flashcard_use_cases import (
    GetMediaBytesUseCase,
    RequestMediaUploadUseCase,
    UploadMediaBytesUseCase,
)
from src.domain.entities import User
from src.domain.exceptions import EntityNotFoundError, MediaValidationError, ResourceOwnershipError
from src.infrastructure.security.dependencies import get_current_user

api_media_router = APIRouter(prefix="/api/v1/media", tags=["API Media"])


class PresignUploadRequest(BaseModel):
    """Solicitação de URL pré-assinada para imagem ou gravação de áudio."""

    media_type: str = Field(..., pattern="^(image|audio)$")
    mime_type: str = Field(..., min_length=3, max_length=120)
    filename: str = Field(..., min_length=1, max_length=180)
    size_bytes: int = Field(..., gt=0, le=25 * 1024 * 1024)


class PresignUploadResponse(BaseModel):
    """Resposta com chave de armazenamento, URL de upload PUT e URL de preview."""

    key: str
    upload_url: str
    method: str
    content_type: str
    preview_url: str
    expires_in: int


class DirectUploadResponse(BaseModel):
    """Resposta após gravação direta de mídia via API local/fallback."""

    key: str
    preview_url: str
    size_bytes: int


@api_media_router.post(
    "/presign-upload",
    response_model=PresignUploadResponse,
    status_code=status.HTTP_200_OK,
)
async def presign_media_upload(
    payload: PresignUploadRequest,
    current_user: User = Depends(get_current_user),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> PresignUploadResponse:
    """Valida tipo/tamanho e emite especificação pré-assinada isolada ao usuário."""
    use_case = RequestMediaUploadUseCase(media_storage=media_storage)
    try:
        spec = await use_case.execute(
            user_id=current_user.id,
            media_type=payload.media_type,
            mime_type=payload.mime_type,
            filename=payload.filename,
            size_bytes=payload.size_bytes,
        )
    except MediaValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return PresignUploadResponse(
        key=spec.key,
        upload_url=spec.upload_url,
        method=spec.method,
        content_type=spec.content_type,
        preview_url=spec.preview_url,
        expires_in=spec.expires_in,
    )


@api_media_router.put(
    "/upload", response_model=DirectUploadResponse, status_code=status.HTTP_200_OK
)
async def upload_media_put(
    request: Request,
    key: str = Query(..., min_length=5, max_length=400),
    current_user: User = Depends(get_current_user),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> DirectUploadResponse:
    """Recebe corpo binário bruto para upload local/presign-emulado validando posse da chave."""
    raw = await request.body()
    mime = normalize_mime_type(request.headers.get("content-type", "application/octet-stream"))
    use_case = UploadMediaBytesUseCase(media_storage=media_storage)
    try:
        preview_url = await use_case.execute(
            user_id=current_user.id,
            key=key,
            data=raw,
            mime_type=mime,
        )
    except MediaValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return DirectUploadResponse(key=key, preview_url=preview_url, size_bytes=len(raw))


@api_media_router.post(
    "/upload",
    response_model=DirectUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_media_multipart(
    file: UploadFile = File(...),
    media_type: Annotated[str, Form()] = "image",
    key: Annotated[str | None, Form()] = None,
    current_user: User = Depends(get_current_user),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> DirectUploadResponse:
    """Upload multipart alternativo (gera chave segura se omitida)."""
    raw = await file.read()
    mime = normalize_mime_type(file.content_type or "application/octet-stream")
    filename = file.filename or "upload"

    try:
        resolved_key = key
        if not resolved_key:
            spec = await RequestMediaUploadUseCase(media_storage).execute(
                user_id=current_user.id,
                media_type=media_type,
                mime_type=mime,
                filename=filename,
                size_bytes=len(raw),
            )
            resolved_key = spec.key
        preview_url = await UploadMediaBytesUseCase(media_storage).execute(
            user_id=current_user.id,
            key=resolved_key,
            data=raw,
            mime_type=mime,
        )
    except MediaValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return DirectUploadResponse(key=resolved_key, preview_url=preview_url, size_bytes=len(raw))


@api_media_router.get("/files/{key:path}")
async def serve_user_media_file(
    key: str,
    current_user: User = Depends(get_current_user),
    media_storage: IMediaStorage = Depends(get_media_storage),
) -> Response:
    """Serve mídia privada verificando posse exclusiva e prevenindo Path Traversal."""
    use_case = GetMediaBytesUseCase(media_storage=media_storage)
    try:
        data, content_type = await use_case.execute(user_id=current_user.id, key=key)
    except MediaValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return Response(
        content=data,
        media_type=content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )
