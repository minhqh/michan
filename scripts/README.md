# Scripts & Tools

## Cấu trúc thư mục

``` tree
michan/
├── scripts/
│   ├── export_code.py          # Export code từ thư mục chỉ định
│   └── __init__.py
└── .gitignore                  # Đã ignore exports/*.txt
```

## Các lệnh thường dùng

| Mục đích | Lệnh |
| ---------- | ------ |
| Export code từ thư mục chỉ định | python scripts/export_code.py src/backend src/core-ai -o partial.txt |

## Cấu trúc file output

=== CODE ===

======== backend/app/main.py ========

## Tùy chỉnh

### Thêm file/folder bỏ qua trong export_code.py

DEFAULT_IGNORES = [
    # ... existing ...
    "*.db",
    "*.sqlite",
    ".env",
]

## Mẹo

* Sử dụng flag -h đê xem cấu trúc lệnh ví dụ: `python scripts/export_code.py -h`.

* File .txt trong đã được gitignore -> không lo commit nhầm

* Chạy từ root project (.../michan) để đường dẫn tương đối hoạt động đúng

## Ví dụ thực tế

* Export chỉ code backend để debug

``` bash
python scripts/export_code.py src/backend/ -o backend.txt
```
