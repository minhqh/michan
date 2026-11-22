import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # Vẫn chạy bình thường nếu chưa cài python-dotenv
    pass


# ==========================================
# ĐƯỜNG DẪN DỰ ÁN
# ==========================================

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_PATH = PROJECT_ROOT / "data" / "intents.csv"
MODEL_DIR = PROJECT_ROOT / "models"


# ==========================================
# CẤU HÌNH MÔ HÌNH NLP
# ==========================================

# Giá trị hợp lệ: "logistic_regression" hoặc "svm"
MODEL_NAME = os.getenv("MODEL_NAME", "logistic_regression").strip().lower()

MODEL_FILES = {
    "logistic_regression": MODEL_DIR / "logistic_regression.joblib",
    "svm": MODEL_DIR / "svm.joblib",
}

CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.6"))

ALLOWED_INTENTS = {
    "TURN_ON_FAN",
    "TURN_OFF_FAN",
    "OPEN_DOOR",
    "CLOSE_DOOR",
    "TURN_ON_LIGHT",
    "TURN_OFF_LIGHT",
    "GET_ENV_STATUS",
    "UNKNOWN",
}


# ==========================================
# CẤU HÌNH API SERVICE (DÙNG CHO BƯỚC 5)
# ==========================================

API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "9000"))
AI_CREDENTIAL = os.getenv("AI_CREDENTIAL", "").strip()