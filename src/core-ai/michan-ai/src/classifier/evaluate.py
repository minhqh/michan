from pathlib import Path

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split

from config import CONFIDENCE_THRESHOLD, DATA_PATH, MODEL_FILES, PROJECT_ROOT
from src.preprocessing.text_processor import preprocess_text

REPORTS_DIR = PROJECT_ROOT / "reports"


def load_test_split() -> tuple[list[str], list[str]]:
    """Tái tạo đúng tập Test 20% (random_state=42) như lúc chạy train.py."""
    df = pd.read_csv(DATA_PATH)
    df["text"] = df["text"].astype(str).str.strip()
    df["intent"] = df["intent"].astype(str).str.strip()
    df = df.drop_duplicates(subset=["text"]).reset_index(drop=True)

    df["processed_text"] = df["text"].apply(preprocess_text)
    df = df[df["processed_text"] != ""].reset_index(drop=True)

    _, X_test, _, y_test = train_test_split(
        df["processed_text"].tolist(),
        df["intent"].tolist(),
        test_size=0.2,
        random_state=42,
        stratify=df["intent"].tolist(),
    )
    return X_test, y_test


def plot_confusion_matrix(
    y_true: list[str],
    y_pred: list[str],
    labels: list[str],
    title: str,
    save_path: Path,
) -> None:
    """Vẽ và lưu biểu đồ Confusion Matrix 8x8."""
    cm = confusion_matrix(y_true, y_pred, labels=labels)

    fig, ax = plt.subplots(figsize=(9, 7.5))
    im = ax.imshow(cm, interpolation="nearest", cmap=plt.cm.Blues)
    ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

    ax.set(
        xticks=np.arange(len(labels)),
        yticks=np.arange(len(labels)),
        xticklabels=labels,
        yticklabels=labels,
        title=title,
        ylabel="Nhãn thực tế (Actual Intent)",
        xlabel="Nhãn dự đoán (Predicted Intent)",
    )
    plt.setp(ax.get_xticklabels(), rotation=35, ha="right", rotation_mode="anchor")

    thresh = cm.max() / 2.0
    for i in range(cm.shape[0]):
        for j in range(cm.shape[1]):
            ax.text(
                j,
                i,
                format(cm[i, j], "d"),
                ha="center",
                va="center",
                color="white" if cm[i, j] > thresh else "black",
                fontsize=10,
                fontweight="bold",
            )

    fig.tight_layout()
    fig.savefig(save_path, dpi=300)
    plt.close(fig)


def plot_model_comparison(metrics_summary: dict[str, dict[str, float]], save_path: Path) -> None:
    """Vẽ biểu đồ cột so sánh chỉ số giữa Logistic Regression và Calibrated Linear SVM."""
    metric_names = ["Accuracy", "Macro F1", "Macro Precision", "Macro Recall", "Conf >= 0.6 Rate"]
    lr_scores = [metrics_summary["logistic_regression"][m] * 100 for m in metric_names]
    svm_scores = [metrics_summary["svm"][m] * 100 for m in metric_names]

    x = np.arange(len(metric_names))
    width = 0.35

    fig, ax = plt.subplots(figsize=(9.5, 5.5))
    rects1 = ax.bar(x - width / 2, lr_scores, width, label="Logistic Regression", color="#3b82f6")
    rects2 = ax.bar(x + width / 2, svm_scores, width, label="Linear SVM (Calibrated)", color="#10b981")

    ax.set_ylabel("Tỷ lệ (%)")
    ax.set_title("So sánh hiệu năng mô hình phân loại Intent (Tập Test: 200 câu)")
    ax.set_xticks(x)
    ax.set_xticklabels(metric_names)
    ax.set_ylim(0, 112)
    ax.grid(axis="y", linestyle="--", alpha=0.5)
    ax.legend(loc="lower right")

    for rects in (rects1, rects2):
        for rect in rects:
            height = rect.get_height()
            ax.annotate(
                f"{height:.2f}%",
                xy=(rect.get_x() + rect.get_width() / 2, height),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=9,
                fontweight="bold",
            )

    fig.tight_layout()
    fig.savefig(save_path, dpi=300)
    plt.close(fig)


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    X_test, y_test = load_test_split()

    display_names = {
        "logistic_regression": "Logistic Regression",
        "svm": "Linear SVM (Calibrated)",
    }
    metrics_summary: dict[str, dict[str, float]] = {}

    for key, label_name in display_names.items():
        artifact = joblib.load(MODEL_FILES[key])
        model = artifact["model"]
        vectorizer = artifact["vectorizer"]
        labels = [str(c) for c in model.classes_]

        features = vectorizer.transform(X_test)
        probs = model.predict_proba(features)
        best_indices = np.argmax(probs, axis=1)
        y_pred = [labels[idx] for idx in best_indices]
        max_confs = probs[np.arange(len(probs)), best_indices]

        acc = float(accuracy_score(y_test, y_pred))
        f1 = float(f1_score(y_test, y_pred, average="macro"))
        prec = float(precision_score(y_test, y_pred, average="macro"))
        rec = float(recall_score(y_test, y_pred, average="macro"))
        high_conf_rate = float(np.mean(max_confs >= CONFIDENCE_THRESHOLD))

        metrics_summary[key] = {
            "Accuracy": acc,
            "Macro F1": f1,
            "Macro Precision": prec,
            "Macro Recall": rec,
            "Conf >= 0.6 Rate": high_conf_rate,
        }

        cm_file = REPORTS_DIR / f"confusion_matrix_{key}.png"
        plot_confusion_matrix(
            y_true=y_test,
            y_pred=y_pred,
            labels=labels,
            title=f"Confusion Matrix — {label_name} (Test = {len(y_test)} câu)",
            save_path=cm_file,
        )
        print(f"Đã xuất biểu đồ: {cm_file}")

    comp_file = REPORTS_DIR / "model_comparison.png"
    plot_model_comparison(metrics_summary, comp_file)
    print(f"Đã xuất biểu đồ: {comp_file}")


if __name__ == "__main__":
    main()