
import pytest

from config import MODEL_FILES, ALLOWED_INTENTS
from src.classifier.predict import load_model_artifact, predict_intent


@pytest.mark.parametrize("model_name", list(MODEL_FILES.keys()))
def test_model_can_load(model_name):
    """Kiểm tra cả hai model có thể được nạp."""
    artifact = load_model_artifact(model_name)

    assert "model" in artifact
    assert "vectorizer" in artifact


@pytest.mark.parametrize("model_name", list(MODEL_FILES.keys()))
@pytest.mark.parametrize(
    "text, expected_intent",
    [
        ("Bật quạt giúp tôi", "TURN_ON_FAN"),
        ("Tắt quạt đi", "TURN_OFF_FAN"),
        ("Mở cửa ra cho thoáng", "OPEN_DOOR"),
        ("Đóng cửa lại giúp mình", "CLOSE_DOOR"),
        ("Bật đèn phòng khách", "TURN_ON_LIGHT"),
        ("Tắt đèn phòng ngủ đi", "TURN_OFF_LIGHT"),
        ("Nhiệt độ hiện tại bao nhiêu?", "GET_ENV_STATUS"),
        ("Hôm nay trời có mưa không?", "UNKNOWN"),
        ("Quạt đang bật hay tắt?", "UNKNOWN"),
    ],
)
def test_predict_intent(model_name, text, expected_intent):
    """Kiểm tra khả năng phân loại các câu đại diện."""
    result = predict_intent(text, model_name=model_name)

    assert result["intent"] == expected_intent


@pytest.mark.parametrize("model_name", list(MODEL_FILES.keys()))
def test_prediction_contract(model_name):
    """Kiểm tra định dạng kết quả theo hợp đồng Backend."""
    result = predict_intent(
        "Bật quạt giúp tôi",
        model_name=model_name,
    )

    assert set(result.keys()) == {"intent", "confidence"}
    assert result["intent"] in ALLOWED_INTENTS
    assert isinstance(result["confidence"], float)
    assert 0.0 <= result["confidence"] <= 1.0


@pytest.mark.parametrize("text", ["", " ", "   ", "\t", "\n"])
def test_empty_input(text):
    """Đầu vào rỗng phải trả về UNKNOWN."""
    result = predict_intent(text)

    assert result == {
        "intent": "UNKNOWN",
        "confidence": 0.0,
    }


@pytest.mark.parametrize("invalid_text", [None, 123, 12.5, True])
def test_invalid_input_type(invalid_text):
    """Đầu vào không phải chuỗi phải phát sinh TypeError."""
    with pytest.raises(TypeError):
        predict_intent(invalid_text)
