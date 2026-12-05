# Documentation Index

Trang này là mục lục các tài liệu kiến trúc, API, tích hợp và bàn giao của Mi-chan. Điểm bắt đầu chung: [README](../README.md), [Project Overview](../OVERVIEW.md) và [Setup Guide](../SETUP.md).

## Tổng quan và kiến trúc

- [Backend Overview](BACKEND_OVERVIEW.md) – module map, kiến trúc Backend, các luồng xuyên module và ERD rút gọn.
- [Hardware Architecture Specification](HARDWARE_ARCHITECTURE_SPEC.md) – đặc tả kiến trúc phần cứng/Gateway và các ranh giới giao tiếp.

## Tích hợp và bàn giao

| Tài liệu | Nội dung |
|---|---|
| [Backend ↔ Frontend Integration Handoff](BACKEND_FE_INTEGRATION_HANDOFF.md) | Hướng dẫn tích hợp FE, API mapping, Mock và các khác biệt cần lưu ý. |
| [Frontend Feedback Implementation](FRONTEND_FEEDBACK_IMPLEMENTATION.md) | Lịch sử phản hồi/triển khai liên quan Frontend và kiểm thử. |
| [Backend ↔ Hardware Integration](BACKEND_HW_INTEGRATION.md) | Đối chiếu giao thức và yêu cầu tích hợp Gateway/firmware với Backend. |
| [Backend ↔ Hardware Simulation Handoff](BACKEND_HW_SIMULATION_HANDOFF.md) | Kịch bản mô phỏng, test peer và các giới hạn nghiệm thu. |
| [Hardware ↔ Frontend Feedback Handoff](HARDWARE_FRONTEND_FEEDBACK_HANDOFF.md) | Các yêu cầu/đối chiếu liên quan hành vi phần cứng và giao diện. |
| [Backend ↔ AI Integration](BACKEND_AI_INTEGRATION.md) | NLP/Recommender, dữ liệu lịch sử, provenance và kết nối HTTP. |

## Tài liệu theo phân hệ

- [Frontend README](../src/frontend/README.md) · [Frontend Integration Status](../src/frontend/INTEGRATION-STATUS.md)
- [Backend README](../src/backend/README.md) · [Backend module README](../src/backend/michan_backend/README.md) · [OpenAPI contract](../src/backend/contracts/openapi.json)
- [Core AI README](../src/core-ai/README.md) · [AI Service README](../src/core-ai/michan-ai/README.md)
- [Hardware README](../src/hardware/README.md)
- [LaTeX/report README](../latex/README.md)
