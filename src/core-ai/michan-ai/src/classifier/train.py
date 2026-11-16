from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from sklearn.model_selection import train_test_split
from sklearn.svm import LinearSVC

from src.preprocessing.text_processor import preprocess_text


# ==========================================
# 1. CẤU HÌNH ĐƯỜNG DẪN & HẰNG SỐ
# ==========================================

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_PATH = PROJECT_ROOT / "data" / "intents.csv"
MODEL_DIR = PROJECT_ROOT / "models"

RANDOM_STATE = 42
TEST_SIZE = 0.2
CONFIDENCE_THRESHOLD = 0.6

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
# 2. ĐỌC VÀ KIỂM TRA DỮ LIỆU
# ==========================================

def load_dataset() -> pd.DataFrame:
    if not DATA_PATH.exists():
        raise FileNotFoundError(f"Không tìm thấy dataset: {DATA_PATH}")

    df = pd.read_csv(DATA_PATH, encoding="utf-8-sig")

    required_columns = {"text", "intent"}
    if not required_columns.issubset(df.columns):
        raise ValueError("Dataset phải có hai cột text và intent.")

    if df.empty:
        raise ValueError("Dataset không có dữ liệu.")

    if df[["text", "intent"]].isnull().any().any():
        raise ValueError("Dataset có dữ liệu bị thiếu.")

    df["raw_text"] = df["text"].astype(str).str.strip()
    df["intent"] = df["intent"].astype(str).str.strip()

    if (df["raw_text"] == "").any() or (df["intent"] == "").any():
        raise ValueError("Dataset có câu hoặc nhãn rỗng.")

    invalid_intents = set(df["intent"].unique()) - ALLOWED_INTENTS
    if invalid_intents:
        raise ValueError(f"Dataset chứa Intent không hợp lệ: {invalid_intents}")

    # Kiểm tra trùng lặp câu thô (sau khi chuẩn hóa chữ thường và khoảng trắng)
    normalized_raw = df["raw_text"].str.lower().str.split().str.join(" ")
    raw_dup_mask = normalized_raw.duplicated(keep=False)
    if raw_dup_mask.any():
        dup_samples = df.loc[raw_dup_mask, ["raw_text", "intent"]].drop_duplicates()
        details = "\n".join(
            f"  - '{row.raw_text}' ({row.intent})" for row in dup_samples.itertuples()
        )
        raise ValueError(
            f"Phát hiện câu trùng lặp trong dataset trước khi chia dữ liệu:\n{details}"
        )

    # Tiền xử lý văn bản
    df["text"] = df["raw_text"].apply(preprocess_text)

    if (df["text"] == "").any():
        raise ValueError("Có câu trở thành rỗng sau tiền xử lý.")

    # Kiểm tra trùng lặp sau tiền xử lý (tránh rò rỉ dữ liệu giữa Train và Test)
    proc_dup_mask = df["text"].duplicated(keep=False)
    if proc_dup_mask.any():
        dup_samples = df.loc[proc_dup_mask, ["raw_text", "text", "intent"]]
        details = "\n".join(
            f"  - Gốc: '{row.raw_text}' -> Sau xử lý: '{row.text}' ({row.intent})"
            for row in dup_samples.itertuples()
        )
        raise ValueError(
            f"Phát hiện câu trùng lặp sau bước tiền xử lý (nguy cơ rò rỉ Train/Test):\n{details}"
        )

    return df


# ==========================================
# 3. ĐÁNH GIÁ MÔ HÌNH
# ==========================================

def evaluate_model(name, model, X_test_tfidf, X_test_raw, y_test, labels) -> dict:
    probabilities = model.predict_proba(X_test_tfidf)
    pred_indices = np.argmax(probabilities, axis=1)
    predictions = np.array([model.classes_[i] for i in pred_indices])
    confidences = np.max(probabilities, axis=1)

    accuracy = accuracy_score(y_test, predictions)
    macro_f1 = f1_score(y_test, predictions, average="macro", zero_division=0)

    # Đếm các ca đoán đúng nhưng dưới ngưỡng 0.6 (Backend sẽ từ chối)
    correct_mask = predictions == y_test.values
    low_conf_correct = int(np.sum(correct_mask & (confidences < CONFIDENCE_THRESHOLD)))
    total_correct = int(np.sum(correct_mask))

    # Đếm các ca UNKNOWN bị đoán nhầm thành lệnh điều khiển với confidence >= 0.6
    unsafe_fp_mask = (
        (y_test.values == "UNKNOWN")
        & (predictions != "UNKNOWN")
        & (confidences >= CONFIDENCE_THRESHOLD)
    )
    unsafe_fp_count = int(np.sum(unsafe_fp_mask))

    print("\n" + "=" * 60)
    print(f"KẾT QUẢ: {name}")
    print("=" * 60)
    print(f"Accuracy: {accuracy:.4f}")
    print(f"Macro F1: {macro_f1:.4f}")
    print(
        f"Đoán đúng nhưng confidence < {CONFIDENCE_THRESHOLD}: "
        f"{low_conf_correct}/{total_correct} mẫu"
    )
    print(
        f"UNKNOWN bị đoán nhầm thành lệnh (conf >= {CONFIDENCE_THRESHOLD}): "
        f"{unsafe_fp_count} mẫu"
    )

    print("\nClassification Report:")
    print(
        classification_report(
            y_test,
            predictions,
            labels=labels,
            zero_division=0,
        )
    )

    print("Confusion Matrix:")
    print(
        confusion_matrix(
            y_test,
            predictions,
            labels=labels,
        )
    )

    # In chi tiết các câu dự đoán sai trên tập Test để kiểm tra chất lượng
    misclassified = np.where(~correct_mask)[0]
    if len(misclassified) > 0:
        print("\nCác câu dự đoán sai trên tập Test:")
        for idx in misclassified:
            print(
                f"  - Text: '{X_test_raw.iloc[idx]}' | "
                f"Thực tế: {y_test.iloc[idx]} -> Dự đoán: {predictions[idx]} "
                f"(conf={confidences[idx]:.4f})"
            )
    else:
        print("\nKhông có câu nào dự đoán sai trên tập Test!")

    return {
        "accuracy": accuracy,
        "macro_f1": macro_f1,
        "low_conf_correct": low_conf_correct,
        "total_correct": total_correct,
        "unsafe_fp": unsafe_fp_count,
    }


# ==========================================
# 4. HUẤN LUYỆN
# ==========================================

def train():
    print("Đang đọc và kiểm tra dataset...")
    df = load_dataset()

    print(f"Tổng số câu hợp lệ (không trùng lặp): {len(df)}")
    print("\nSố lượng từng Intent:")
    print(df["intent"].value_counts().sort_index())

    labels = sorted(df["intent"].unique())

    counts = df["intent"].value_counts()
    if (counts < 5).any():
        raise ValueError("Mỗi Intent cần ít nhất 5 câu.")

    # Chia train/test theo index để giữ được cả raw_text đối chiếu khi đánh giá
    train_idx, test_idx = train_test_split(
        df.index,
        test_size=TEST_SIZE,
        random_state=RANDOM_STATE,
        stratify=df["intent"],
    )

    X_train = df.loc[train_idx, "text"]
    y_train = df.loc[train_idx, "intent"]
    X_test = df.loc[test_idx, "text"]
    X_test_raw = df.loc[test_idx, "raw_text"]
    y_test = df.loc[test_idx, "intent"]

    print(f"\nSố câu Train: {len(X_train)}")
    print(f"Số câu Test: {len(X_test)}")

    # ======================================
    # 5. TF-IDF (N-GRAM 1 ĐẾN 3)
    # ======================================

    vectorizer = TfidfVectorizer(
        ngram_range=(1, 3),
        sublinear_tf=True,
    )

    X_train_tfidf = vectorizer.fit_transform(X_train)
    X_test_tfidf = vectorizer.transform(X_test)

    print("\nĐã hoàn thành TF-IDF.")
    print("Kích thước ma trận Train:", X_train_tfidf.shape)
    print("Kích thước ma trận Test:", X_test_tfidf.shape)

    # ======================================
    # 6. LOGISTIC REGRESSION
    # ======================================

    print("\nĐang huấn luyện Logistic Regression...")
    logistic_model = LogisticRegression(
        C=3.0,
        max_iter=2000,
        random_state=RANDOM_STATE,
    )
    logistic_model.fit(X_train_tfidf, y_train)

    # ======================================
    # 7. LINEAR SVM + CALIBRATION
    # ======================================

    print("\nĐang huấn luyện Linear SVM...")
    svm_model = CalibratedClassifierCV(
        estimator=LinearSVC(random_state=RANDOM_STATE),
        method="sigmoid",
        cv=5,
    )
    svm_model.fit(X_train_tfidf, y_train)

    # ======================================
    # 8. ĐÁNH GIÁ & SO SÁNH HAI MÔ HÌNH
    # ======================================

    logistic_metrics = evaluate_model(
        "LOGISTIC REGRESSION",
        logistic_model,
        X_test_tfidf,
        X_test_raw,
        y_test,
        labels,
    )

    svm_metrics = evaluate_model(
        "LINEAR SVM",
        svm_model,
        X_test_tfidf,
        X_test_raw,
        y_test,
        labels,
    )

    print("\n" + "=" * 60)
    print("BẢNG SO SÁNH TỔNG HỢP HAI MÔ HÌNH")
    print("=" * 60)
    print(
        f"1. Logistic Regression:\n"
        f"   - Accuracy:                    {logistic_metrics['accuracy']:.4f}\n"
        f"   - Macro F1:                    {logistic_metrics['macro_f1']:.4f}\n"
        f"   - Đúng nhưng conf < {CONFIDENCE_THRESHOLD}:       "
        f"{logistic_metrics['low_conf_correct']}/{logistic_metrics['total_correct']}\n"
        f"   - UNKNOWN nhầm lệnh (>= {CONFIDENCE_THRESHOLD}):  {logistic_metrics['unsafe_fp']}"
    )
    print(
        f"2. Linear SVM (Calibrated):\n"
        f"   - Accuracy:                    {svm_metrics['accuracy']:.4f}\n"
        f"   - Macro F1:                    {svm_metrics['macro_f1']:.4f}\n"
        f"   - Đúng nhưng conf < {CONFIDENCE_THRESHOLD}:       "
        f"{svm_metrics['low_conf_correct']}/{svm_metrics['total_correct']}\n"
        f"   - UNKNOWN nhầm lệnh (>= {CONFIDENCE_THRESHOLD}):  {svm_metrics['unsafe_fp']}"
    )
    print("-" * 60)
    print("Lưu ý: Script chỉ xuất báo cáo so sánh, chưa tự động chốt mô hình mặc định.")

    # ======================================
    # 9. LƯU MÔ HÌNH
    # ======================================

    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    joblib.dump(
        {
            "model_name": "logistic_regression",
            "model": logistic_model,
            "vectorizer": vectorizer,
            "labels": labels,
            "metrics": logistic_metrics,
        },
        MODEL_DIR / "logistic_regression.joblib",
    )

    joblib.dump(
        {
            "model_name": "linear_svm_calibrated",
            "model": svm_model,
            "vectorizer": vectorizer,
            "labels": labels,
            "metrics": svm_metrics,
        },
        MODEL_DIR / "svm.joblib",
    )

    print("\nĐã lưu riêng hai mô hình vào thư mục models/:")
    print(f"  - {MODEL_DIR / 'logistic_regression.joblib'}")
    print(f"  - {MODEL_DIR / 'svm.joblib'}")


# ==========================================
# 10. CHẠY CHƯƠNG TRÌNH
# ==========================================

if __name__ == "__main__":
    train()