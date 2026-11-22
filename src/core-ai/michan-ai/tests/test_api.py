import time
import numpy as np
from fastapi.testclient import TestClient

import src.api.main as api_module
from config import ALLOWED_INTENTS
from src.api.main import app


def test_health_check():
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "model" in data


def test_nlp_contract_and_latency():
    sample_cases = [
        ("Bật quạt giúp tôi", "TURN_ON_FAN"),
        ("Tắt quạt đi", "TURN_OFF_FAN"),
        ("Mở cửa ra cho thoáng", "OPEN_DOOR"),
        ("Đóng cửa lại giúp mình", "CLOSE_DOOR"),
        ("Bật đèn phòng khách", "TURN_ON_LIGHT"),
        ("Tắt đèn phòng ngủ đi", "TURN_OFF_LIGHT"),
        ("Nhiệt độ hiện tại bao nhiêu?", "GET_ENV_STATUS"),
        ("Hôm nay trời có mưa không?", "UNKNOWN"),
    ]

    latencies_ms = []

    with TestClient(app) as client:
        # Chạy lặp 5 vòng (40 requests) để đo p50 / p95 ổn định
        for _ in range(5):
            for text, expected_intent in sample_cases:
                start = time.perf_counter()
                response = client.post("/nlp", json={"text": text})
                elapsed_s = time.perf_counter() - start
                latencies_ms.append(elapsed_s * 1000)

                assert response.status_code == 200
                # Kích thước body < 16384 bytes theo contract Backend
                assert len(response.content) < 16384
                # Thời gian phản hồi < 2 giây (timeout mặc định của Backend)
                assert elapsed_s < 2.0

                data = response.json()
                # Bắt buộc chỉ có đúng 2 key: intent và confidence
                assert set(data.keys()) == {"intent", "confidence"}
                assert data["intent"] in ALLOWED_INTENTS
                assert data["intent"] == expected_intent
                assert isinstance(data["confidence"], float)
                assert not isinstance(data["confidence"], bool)
                assert 0.0 <= data["confidence"] <= 1.0

    p50 = float(np.percentile(latencies_ms, 50))
    p95 = float(np.percentile(latencies_ms, 95))
    print(f"\n[Benchmark API] Latency p50: {p50:.2f} ms | p95: {p95:.2f} ms")


def test_negation_and_safety_cases():
    """Đảm bảo câu phủ định và câu ghép đa lệnh không bị đoán nhầm thành lệnh thực thi."""
    unsafe_cases = [
        "Không mở cửa đâu nhé",
        "Đừng mở cửa ra nhé",
        "Đừng bật quạt nữa",
        "Khoan hãy tắt đèn",
        "Bật đèn và mở cửa cùng lúc đi",
    ]

    with TestClient(app) as client:
        for text in unsafe_cases:
            response = client.post("/nlp", json={"text": text})
            assert response.status_code == 200
            data = response.json()
            assert data["intent"] == "UNKNOWN"


def test_invalid_inputs():
    with TestClient(app) as client:
        res_blank = client.post("/nlp", json={"text": "   "})
        assert res_blank.status_code == 422

        res_empty = client.post("/nlp", json={"text": ""})
        assert res_empty.status_code == 422


def test_bearer_authentication(monkeypatch):
    monkeypatch.setattr(api_module, "AI_CREDENTIAL", "test-secret-token")

    with TestClient(app) as client:
        res_no_auth = client.post("/nlp", json={"text": "bật quạt"})
        assert res_no_auth.status_code == 401

        res_wrong_auth = client.post(
            "/nlp",
            json={"text": "bật quạt"},
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert res_wrong_auth.status_code == 401

        res_ok = client.post(
            "/nlp",
            json={"text": "bật quạt"},
            headers={"Authorization": "Bearer test-secret-token"},
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["intent"] == "TURN_ON_FAN"