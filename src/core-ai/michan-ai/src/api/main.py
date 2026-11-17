import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from config import AI_CREDENTIAL, API_HOST, API_PORT, MODEL_NAME
from src.classifier.predict import is_model_loaded, predict_intent, warmup_model

logger = logging.getLogger(__name__)


# ==========================================
# 1. KHỞI ĐỘNG & WARM-UP MÔ HÌNH
# ==========================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Nạp sẵn model, vectorizer và bộ tách từ Underthesea trước khi nhận request.
    Nếu thiếu file model hoặc sai MODEL_NAME, exception sẽ ngăn server khởi động.
    """
    warmup_model()
    yield


app = FastAPI(
    title="Mi-chan AI NLP Service",
    version="1.0.0",
    lifespan=lifespan,
)


# ==========================================
# 2. SCHEMA REQUEST / RESPONSE CHUẨN CONTRACT
# ==========================================

class NLPRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4096)


class NLPResponse(BaseModel):
    intent: str
    confidence: float


# ==========================================
# 3. XÁC THỰC SERVICE TOKEN (BEARER)
# ==========================================

def verify_ai_credential(authorization: str | None = Header(default=None)) -> None:
    """
    Kiểm tra Authorization: Bearer <AI_CREDENTIAL> nếu AI_CREDENTIAL được cấu hình.
    Nếu AI_CREDENTIAL rỗng, bỏ qua kiểm tra để khớp chế độ dev local của Backend.
    """
    if not AI_CREDENTIAL:
        return

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header.",
        )

    token = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(token, AI_CREDENTIAL):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid AI credential.",
        )


# ==========================================
# 4. ENDPOINTS
# ==========================================

@app.get("/health")
def health_check() -> dict[str, str]:
    if not is_model_loaded():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="NLP model is not loaded.",
        )

    return {
        "status": "ok",
        "model": MODEL_NAME,
    }


@app.post(
    "/nlp",
    response_model=NLPResponse,
    dependencies=[Depends(verify_ai_credential)],
)
def classify_intent(payload: NLPRequest) -> NLPResponse:
    cleaned_text = payload.text.strip()
    if not cleaned_text:
        raise HTTPException(
            status_code=422,
            detail="Text must not be empty.",
        )

    try:
        result = predict_intent(cleaned_text)
    except Exception as exc:
        logger.exception("Lỗi nội bộ khi dự đoán Intent.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="NLP inference failed.",
        ) from exc

    return NLPResponse(
        intent=result["intent"],
        confidence=result["confidence"],
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "src.api.main:app",
        host=API_HOST,
        port=API_PORT,
        reload=False,
    )