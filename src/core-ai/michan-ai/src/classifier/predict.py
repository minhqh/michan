import math
from typing import Any

import joblib
import numpy as np

from config import (
    ALLOWED_INTENTS,
    CONFIDENCE_THRESHOLD,
    MODEL_FILES,
    MODEL_NAME,
)
from src.preprocessing.text_processor import preprocess_text


# Bộ nhớ đệm toàn cục lưu model và vectorizer đã nạp theo tên
_MODEL_CACHE: dict[str, dict[str, Any]] = {}


def _resolve_model_name(model_name: str | None = None) -> str:
    selected_name = (model_name or MODEL_NAME).strip().lower()
    if selected_name not in MODEL_FILES:
        valid_names = ", ".join(MODEL_FILES.keys())
        raise ValueError(
            f"MODEL_NAME='{selected_name}' không hợp lệ. Chỉ chấp nhận: {valid_names}"
        )
    return selected_name


def is_model_loaded(model_name: str | None = None) -> bool:
    """Kiểm tra mô hình đã được nạp sẵn trong RAM hay chưa."""
    try:
        selected_name = _resolve_model_name(model_name)
    except ValueError:
        return False
    return selected_name in _MODEL_CACHE


def load_model_artifact(model_name: str | None = None) -> dict[str, Any]:
    """
    Nạp artifact (model, vectorizer, labels) từ thư mục models/ theo MODEL_NAME.
    Chỉ đọc từ ổ cứng đúng 1 lần đầu tiên, các lần sau lấy trực tiếp từ _MODEL_CACHE.
    """
    selected_name = _resolve_model_name(model_name)

    if selected_name in _MODEL_CACHE:
        return _MODEL_CACHE[selected_name]

    model_path = MODEL_FILES[selected_name]
    if not model_path.exists():
        raise FileNotFoundError(
            f"Không tìm thấy file mô hình tại: {model_path}. "
            "Hãy chạy 'python -m src.classifier.train' trước."
        )

    artifact = joblib.load(model_path)

    if "model" not in artifact or "vectorizer" not in artifact:
        raise ValueError(
            f"File mô hình bị thiếu 'model' hoặc 'vectorizer': {model_path}"
        )

    _MODEL_CACHE[selected_name] = artifact
    return artifact


def warmup_model(model_name: str | None = None) -> None:
    """
    Nạp sẵn model, vectorizer và khởi động từ điển tách từ Underthesea
    để tránh trễ cold-start vượt quá timeout 2 giây của Backend.
    """
    load_model_artifact(model_name)
    predict_intent("khởi động hệ thống", model_name=model_name)


def predict_intent(
    text: str,
    model_name: str | None = None,
    apply_threshold: bool = False,
    threshold: float = CONFIDENCE_THRESHOLD,
) -> dict[str, Any]:
    """
    Dự đoán Intent và Confidence từ câu lệnh tiếng Việt.
    Trả về đúng 2 trường chuẩn hợp đồng Backend: {"intent": str, "confidence": float}
    """
    if not isinstance(text, str):
        raise TypeError("Đầu vào 'text' phải là chuỗi văn bản.")

    processed_text = preprocess_text(text)

    if not processed_text:
        return {
            "intent": "UNKNOWN",
            "confidence": 0.0,
        }

    artifact = load_model_artifact(model_name)
    model = artifact["model"]
    vectorizer = artifact["vectorizer"]

    features = vectorizer.transform([processed_text])
    probabilities = model.predict_proba(features)[0]

    best_idx = int(np.argmax(probabilities))
    predicted_intent = str(model.classes_[best_idx])
    confidence = float(probabilities[best_idx])

    # Đảm bảo confidence là số thực hữu hạn trong [0.0, 1.0] theo contract Backend
    if not math.isfinite(confidence):
        confidence = 0.0
    confidence = round(min(max(confidence, 0.0), 1.0), 4)

    if predicted_intent not in ALLOWED_INTENTS:
        predicted_intent = "UNKNOWN"

    if apply_threshold and confidence < threshold:
        predicted_intent = "UNKNOWN"

    return {
        "intent": predicted_intent,
        "confidence": confidence,
    }


if __name__ == "__main__":
    sample_queries = [
        "Bật quạt giúp tôi",
        "Tắt đèn phòng ngủ đi",
        "Mở cửa ra cho thoáng",
        "Nhiệt độ hiện tại bao nhiêu?",
        "Không mở cửa đâu nhé",
        "Hôm nay trời có mưa không?",
    ]

    for name in ("logistic_regression", "svm"):
        print("\n" + "=" * 60)
        print(f"KIỂM THỬ DỰ ĐOÁN VỚI MÔ HÌNH: {name.upper()}")
        print("=" * 60)
        for query in sample_queries:
            result = predict_intent(query, model_name=name)
            print(f"Input: '{query}' -> {result}")