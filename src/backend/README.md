# Backend Mi-chan

- [Kiến trúc, cấu hình và hướng dẫn chạy](michan_backend/README.md)
- [Tích hợp AI: push history, lịch, scenario và provenance](../../docs/BACKEND_AI_INTEGRATION.md)
- [Bắt đầu tích hợp FE: API guide và WebSocket](contracts/frontend-api-guide.md)
- [HTTP contract chính thức 1.1.0: 20 operations](contracts/openapi.json)
- [Bảng ánh xạ mock FE, chạy local và checklist bàn giao](../../docs/BACKEND_FE_INTEGRATION_HANDOFF.md)
- [Tổng quan chức năng](../../docs/BACKEND_OVERVIEW.md)

[OpenAPI chính thức](contracts/openapi.json) là nguồn HTTP duy nhất, phiên bản
1.1.0 / PUBLISHED, khớp 20 operations `/api/v1` hiện có. Publication theo quyết định
người dùng ngày 2026-11-23 không thay nghiệm thu: review FE/HW/AI và tích hợp bên ngoài
vẫn pending. FE cần hoàn thiện adapter/auth/realtime và browser acceptance;
contract Gateway/AI không được promote trong nhiệm vụ HTTP này.
