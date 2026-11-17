import re
import unicodedata
from underthesea import word_tokenize


def normalize_text(text: str) -> str:
    """
    Chuẩn hóa văn bản tiếng Việt:
    - Kiểm tra kiểu dữ liệu đầu vào.
    - Chuẩn hóa bảng mã Unicode về dạng dựng sẵn (NFC).
    - Chuyển thành chữ thường.
    - Thay dấu câu và dấu gạch dưới bằng khoảng trắng.
    - Gộp các khoảng trắng liên tiếp.
    """
    if not isinstance(text, str):
        raise TypeError("Đầu vào phải là chuỗi văn bản.")

    # Chuẩn hóa Unicode NFC đồng bộ với quy chuẩn của Backend
    text = unicodedata.normalize("NFC", text).lower().strip()

    # Thay ký tự không phải chữ, số hoặc khoảng trắng bằng dấu cách
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)

    # Loại bỏ dấu gạch dưới để không xung đột với format="text" của Underthesea
    text = text.replace("_", " ")

    # Gộp các khoảng trắng liên tiếp
    text = re.sub(r"\s+", " ", text).strip()

    return text


def preprocess_text(text: str) -> str:
    """
    Tiền xử lý văn bản hoàn chỉnh phục vụ trích xuất đặc trưng TF-IDF:
    - Chuẩn hóa văn bản.
    - Tách từ tiếng Việt bằng Underthesea (nối từ ghép bằng '_').
    """
    text = normalize_text(text)

    if not text:
        return ""

    return word_tokenize(text, format="text")