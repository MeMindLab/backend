from uuid import UUID

from fastapi import APIRouter, UploadFile, Depends, File
from openai.types.beta.threads import image_url
from pydantic import BaseModel

from app.service import ImageService, SupabaseService, DrawingDiaryService
from app.auth.authenticate import get_current_user


media_module = APIRouter(prefix="")


class ImageUploadResponse(BaseModel):
    conversation_id: UUID
    image_url: str


class UploadImageRequest(BaseModel):
    conversation_id: UUID
    is_drawing: bool


@media_module.post("/upload", status_code=200)
async def upload_image(
    upload_req: UploadImageRequest = Depends(),
    file: UploadFile = File(...),
    supabase: SupabaseService = Depends(),
    auth: UUID = Depends(get_current_user),
):
    uploaded_url = await supabase.upload_image(
        user_id=auth,
        conversation_id=upload_req.conversation_id,
        file=file,
        is_drawing=upload_req.is_drawing,
    )

    return ImageUploadResponse(
        conversation_id=upload_req.conversation_id,
        image_url=uploaded_url,
    )


class GenerateImageRequest(BaseModel):
    keywords: list[str]


class GenerateImageResponse(BaseModel):
    image_url: str


@media_module.post(
    "/generate-image", status_code=200, response_model=GenerateImageResponse
)
async def generate_image(
    drawing_diary_service: DrawingDiaryService = Depends(DrawingDiaryService),
    q: GenerateImageRequest = Depends(),
    auth: UUID = Depends(get_current_user),
):
    result = await drawing_diary_service.generate_image(keywords=q.keywords)
    return GenerateImageResponse(image_url=result)


class UpdateImageRequest(BaseModel):
    conversation_id: UUID
    image_url: str
    image_title: str


class UpdateImageResponse(BaseModel):
    message: str


@media_module.post("/update-image", status_code=200)
async def update_dalle_image(
    update_request: UpdateImageRequest = Depends(),
    drawing_service: DrawingDiaryService = Depends(),
    auth: UUID = Depends(get_current_user),
):
    await drawing_service.create_drawing_diary(
        image_url=update_request.image_url,
        conversation_id=update_request.conversation_id,
        image_title=update_request.image_title,
        user_id=auth,
    )

    return UpdateImageResponse(message="success to save")
