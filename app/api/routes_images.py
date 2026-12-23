from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials

from app.api.runtime_bridge import main_module
from app.auth import bearer_scheme, require_chat_access
from app.image_errors import ImageClientError
from app.schemas import ImageGenerationRequest, ImageGenerationResponse, ImageHealthResponse


router = APIRouter()


@router.get("/api/images/health", response_model=ImageHealthResponse)
def image_health(response: Response) -> ImageHealthResponse:
    result = main_module().get_image_health()
    if result.status == "unavailable":
        response.status_code = 503
    return result


@router.get("/api/images/output/{filename:path}")
def image_output(filename: str) -> Response:
    try:
        result = main_module().get_image_output(filename)
    except ImageClientError as exc:
        status_codes = {
            "image_invalid_filename": 400,
            "image_output_not_found": 404,
            "image_backend_unavailable": 503,
            "image_timeout": 504,
        }
        raise HTTPException(
            status_code=status_codes.get(exc.code, 502),
            detail={"status": "error", "code": exc.code, "message": exc.message},
        ) from exc
    return Response(content=result["content"], media_type=result["media_type"])


@router.post("/api/images/generate", response_model=ImageGenerationResponse)
def generate_image(
    request: ImageGenerationRequest,
    _: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    authorization: str | None = Header(default=None),
) -> ImageGenerationResponse:
    require_chat_access(_, auth_header_present=authorization is not None)
    return main_module().run_image_generation(request)
