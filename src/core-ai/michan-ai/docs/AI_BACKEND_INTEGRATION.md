#### 8. Cập nhật bàn giao từ phía AI (`michan-ai`) — NLP thật & Contract `POST /recommend` (20/11/2026)

Dịch vụ `michan-ai` (FastAPI, Python 3.12) đã hoàn thiện mô hình nhận diện tiếng Việt thật cho `POST /nlp` và mở chính thức endpoint `POST /recommend` theo hướng kiến trúc **Backend chủ động đẩy lịch sử (Push)** đã thống nhất ở trên, thay thế trạng thái đề xuất nháp trước đó. Toàn bộ mã nguồn đã vượt qua **98/98 kiểm thử tự động** (`36` test NLP/API + `57` test Recommender core + `5` test HTTP `/recommend`).

##### 8.1. Thông số vận hành & xác thực service AI
* **Base URL mặc định (local/dev):** `http://127.0.0.1:9000` (chạy độc lập với Backend ở cổng `8000`).
* **Lệnh khởi chạy:**
  ```powershell
  Set-Location src/core-ai/michan-ai
  .\.venv\Scripts\uvicorn.exe src.api.main:app --host 127.0.0.1 --port 9000
  ```
* **Endpoints hoạt động:**
  * `GET /health` → `200 OK` `{"status":"ok","model":"<MODEL_NAME>"}` (trả `503` nếu model NLP chưa nạp xong; model được nạp sẵn trong `lifespan` lúc khởi động nên không có cold-start ở request đầu).
  * `POST /nlp` → Nhận diện ý định tiếng Việt.
  * `POST /recommend` → Khai phá thói quen và trả danh sách gợi ý tự động hóa.
* **Xác thực (`AI_CREDENTIAL`):** Dùng chung cơ chế `Authorization: Bearer <AI_CREDENTIAL>` cho cả `/nlp` và `/recommend`. Nếu `AI_CREDENTIAL` để trống ở môi trường dev local, `michan-ai` tự động bỏ qua kiểm tra header. Secret trao đổi qua kênh riêng, không đưa vào log hoặc repo.
* **Cấu hình `.env` đề xuất phía Backend:**
  ```dotenv
  NLP_URL=http://127.0.0.1:9000/nlp
  NLP_TIMEOUT_SECONDS=2
  RECOMMEND_URL=http://127.0.0.1:9000/recommend
  RECOMMEND_TIMEOUT_SECONDS=5
  ```

##### 8.2. Xác nhận triển khai `POST /nlp` (Model thật)
* **Tuân thủ 100% contract §3:** Nhận `{"text":"..."}` và trả về HTTP `200` chứa **đúng 2 key** `{"intent":"...","confidence":...}` (số thực hữu hạn trong `[0,1]`), không bọc wrapper và không kèm `entities`/`target`/`model_version`.
* **8 nhãn `intent` cố định:** `TURN_ON_FAN`, `TURN_OFF_FAN`, `TURN_ON_LIGHT`, `TURN_OFF_LIGHT`, `OPEN_DOOR`, `CLOSE_DOOR`, `GET_ENV_STATUS`, `UNKNOWN`.
* **Calibration & trường hợp biên:** AI trả về xác suất thực của mô hình (không tự ép nhãn về `UNKNOWN` khi `confidence < 0.6`) để Backend tự kiểm tra ngưỡng `0.6` (`VOICE_LOW_CONFIDENCE`) và ghi log chính xác. Các câu phủ định (*"đừng bật quạt"*, *"không mở cửa"*), câu đa lệnh và câu ngoài miền được phân loại thành `UNKNOWN`.

##### 8.3. Contract chính thức cho `POST /recommend`

| Thuộc tính | Contract thực tế |
| :--- | :--- |
| **Method & URL** | `POST /recommend` (stateless; Backend chủ động gọi định kỳ, AI không tự chạy cron job và không gọi ngược `/api/v1/command-logs` hay `/api/v1/sensor-logs`). |
| **Header** | `Content-Type: application/json`; kèm `Authorization: Bearer <AI_CREDENTIAL>` nếu cấu hình. |
| **Input (`RecommendRequest`)** | `{"command_history": [...], "observation_days": 14, "max_recommendations": 10}`. Khuyến nghị gửi lịch sử **14–30 ngày** gần nhất; `observation_days` (`1..365`, tùy chọn), `max_recommendations` (`1..50`, mặc định `10`). |
| **Phần tử `command_history`** | `{command_id: string\|null, device_id: string, intent: string, timestamp: string, status: string, source: string}`. |
| **Ràng buộc `timestamp`** | Chuỗi ISO-8601 **bắt buộc có múi giờ** (vd: `2026-11-10T07:15:00+07:00` hoặc `Z`). Thiếu múi giờ trả về HTTP `422 Unprocessable Entity`. |
| **Bộ lọc đầu vào phía AI** | Chỉ phân tích lệnh có `status == "SUCCEEDED"`; tự động loại bỏ intent truy vấn (`GET_ENV_STATUS`, `UNKNOWN`) và nguồn tự động (`source` thuộc `RECOMMENDER`, `TEMP_RULE`). |
| **Success (`200 OK`)** | `{status, status_reason, recommendations, total, has_recommendations, schema_scope, metadata}`. Không bao giờ chứa cờ thực thi (`auto_execute`, `executed`). |
| **Mã lỗi HTTP** | `401` (sai/thiếu Bearer token), `422` (sai schema hoặc `timestamp` thiếu múi giờ), `500` (lỗi xử lý nội bộ). |

**Quy ước xử lý 4 trạng thái vòng đời (`status`) phía Backend:**

| `status` trả về | Điều kiện dữ liệu hợp lệ | Hành động phía Backend |
| :--- | :--- | :--- |
| `COLD_START` | `0` lệnh hợp lệ | Bỏ qua, không tạo suggestion, không coi là lỗi. |
| `INSUFFICIENT_DATA` | `1 – 9` lệnh hợp lệ (dưới ngưỡng tối thiểu 10 lệnh) | Bỏ qua, chờ tích lũy thêm lịch sử. |
| `NO_PATTERNS` | `>= 10` lệnh hợp lệ nhưng chưa có quy luật đạt ngưỡng | Bỏ qua, giữ nguyên trạng thái/rule hiện tại. |
| `READY` | Có `>= 1` đề xuất đạt ngưỡng | Duyệt `recommendations` theo `rank` tăng dần và đưa vào `AutomationService.suggest(..., source="RECOMMENDER")`. |

**Ràng buộc an toàn & chống lặp với `AutomationService`:**
1. **Xác nhận cửa bắt buộc:** Mọi đề xuất liên quan đến cửa (`door-*`, `OPEN_DOOR`, `CLOSE_DOOR`) đều có `"requires_confirmation": true`. Backend giữ ở trạng thái `PENDING` chờ xác nhận qua `POST /api/v1/suggestions/{suggestion_id}/decision` kể cả ở chế độ `Auto` (khớp §7).
2. **Chống vòng lặp tự học lại gợi ý:** Khi người dùng xác nhận gợi ý từ AI và Backend phát lệnh thực thi, Backend cần lưu `source = "RECOMMENDER"` trong bảng log lệnh để AI tự động lọc bỏ bản ghi này ở các lần phân tích tiếp theo.
3. **Identity chống lặp (Cooldown):** Backend có thể dùng trường `recommendation_id` (vd: `time:door-01:OPEN_DOOR:7:ALL_DAYS` hoặc `scenario:door-01:CLOSE_DOOR+led-01:TURN_ON_LIGHT`) làm trigger/identity cho cơ chế cooldown của suggestion.

**Payload mẫu `POST /recommend`:**

*Input BE → AI:*
```json
{
  "observation_days": 14,
  "max_recommendations": 10,
  "command_history": [
    {
      "command_id": "cmd-001",
      "device_id": "door-01",
      "intent": "OPEN_DOOR",
      "timestamp": "2026-11-10T07:15:00+07:00",
      "status": "SUCCEEDED",
      "source": "VOICE"
    }
  ]
}
```

*Output AI → BE (`200 OK` — `READY`):*
```json
{
  "status": "READY",
  "status_reason": null,
  "total": 1,
  "has_recommendations": true,
  "schema_scope": "INTERNAL_FORMATTER_V1",
  "metadata": {
    "valid_command_count": 10,
    "active_days": 10,
    "max_recommendations": 10
  },
  "recommendations": [
    {
      "rank": 1,
      "recommendation_id": "time:door-01:OPEN_DOOR:7:ALL_DAYS",
      "type": "TIME_AUTOMATION",
      "device_id": "door-01",
      "intent": "OPEN_DOOR",
      "actions": [
        {
          "device_id": "door-01",
          "intent": "OPEN_DOOR",
          "action_key": "door-01:OPEN_DOOR"
        }
      ],
      "score": 0.95,
      "score_metric": "pattern_score",
      "reason": "Bạn thường mở cửa vào khoảng 07:15 hằng ngày (10/10 ngày quan sát).",
      "schedule": {
        "hour": 7,
        "suggested_minute": 15,
        "suggested_time": "07:15",
        "day_scope": "ALL_DAYS"
      },
      "signal_sources": ["time_pattern"],
      "support_count": 10,
      "requires_confirmation": true
    }
  ]
}
```

##### 8.4. Phiếu phản hồi xác nhận theo mẫu §10
```text
Người phản hồi / ngày / model version / tài liệu: Team AI (michan-ai v1.1.0) / 20/11/2026 / đối chiếu tài liệu đặc tả từ phía đội Backend: BACKEND_AI_INTEGRATION.md (15/11/2026)
POST {text} → {intent,confidence}: Đồng ý — Đã hoàn thiện model thật, trả đúng 2 key, không wrapper/entities.
Intent/target duy nhất/confidence 0.6: Đồng ý — Trả xác suất thật trong [0,1] để Backend tự áp ngưỡng 0.6 và ghi log.
Timeout 2s/16KiB/fallback: Đồng ý — Model nạp sẵn lúc startup, thời gian xử lý dưới 50 ms; câu phủ định và đa lệnh trả UNKNOWN.
Rule/policy backend; recommender/history: Đã triển khai POST /recommend (stateless, Push history); khóa requires_confirmation=true cho cửa và lọc source=RECOMMENDER.
Endpoint không secret, người nhận/cấp key riêng, latency và lịch tích hợp: http://127.0.0.1:9000 (/health, /nlp, /recommend); hỗ trợ Authorization: Bearer <AI_CREDENTIAL> (tự bỏ qua nếu rỗng ở dev); Recommender E2E p50 ~ 35–37 ms, p95 ~ 41–50 ms trên tập dữ liệu mẫu; sẵn sàng chạy UAT ngay.
Corpus ví dụ/expected intent và nhu cầu entity/history tương lai: Đã bao phủ 6 lệnh thiết bị, GET_ENV_STATUS, phủ định ("đừng bật quạt"), đa lệnh, thiếu dấu và ngoài miền vào UNKNOWN; giữ nguyên contract single-device hiện tại.
Đã thử model thật chưa? Phiên bản, expected/actual, bằng chứng không secret: Đã kiểm thử model thật với 98/98 pytest PASSED (36 NLP/API + 57 Recommender Core + 5 Recommender API).
```