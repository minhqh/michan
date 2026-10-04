##  Quy tắc làm việc nhóm

- Không push trực tiếp vào nhánh `main`
- Luôn tạo branch riêng để làm việc
- Mọi thay đổi phải thông qua Pull Request (PR)
- Chỉ Leader mới merge code
# Hướng dẫn sử dụng Git & GitHub 
##  1. Sao chép dự án về máy (Clone)

Chỉ clone lần đầu tiên thôi, từ lần sau chỉ cần pull về.

```bash
# Thay <url-cua-repo> bằng link GitHub của dự án
git clone <url-cua-repo>.git
```
Như ở repo này là url= https://github.com/minhqh/michan
```bash
# Di chuyển vào thư mục dự án sau khi clone thành công
cd <ten-thu-muc-du-an>
```
## 2. Cập nhật mã nguồn mới (pull)
```bash
# Chuyển về nhánh chính (thường là main)
git checkout main

# Kéo code mới nhất về
git pull origin main
```
## 3. Tạo nhánh mới (branch)
```bash
# Tạo nhánh mới và chuyển sang nhánh đó ngay lập tức
git checkout -b <ten-nhanh>
```
Ví dụ: git checkout -b newbranch là tạo nhánh mới tên là newbranch

>**LÚC NÀY MỚI BẮT ĐẦU CODE.**
## 4.Code và test chạy được tại máy
Tiến hành chạy các file mà mình có sửa đổi.

## 5.Lưu thay đổi và đặt tên commit (add & commit)
Sau khi hoàn thành code tiến hành chạy thử đảm bảo ổn
Lưu tất cả file cần thay đổi 
```bash
# Thêm tất cả các file đã chỉnh sửa
git add .
```
Mỗi commit trong dự án cần tuân thủ cấu trúc sau để giúp lịch sử git luôn rõ ràng, dễ đọc và dễ bảo trì:

**Định dạng chung:**

``` text
<type>(<scope>): <mô tả ngắn gọn bằng tiếng Anh>
```

| Type | Ý nghĩa & Khi nào sử dụng | Ví dụ thực tế |
| :--- | :--- | :--- |
| **`feat`** | **Thêm tính năng mới** cho người dùng hoặc hệ thống (thêm endpoint, component, trang, chức năng mới). | `feat(frontend): add repository search form`<br>`feat(backend): implement github repository endpoint` |
| **`fix`** | **Sửa lỗi** (API trả dữ liệu sai, UI hiển thị lỗi, bug logic, crash chương trình). | `fix(frontend): prevent empty search requests`<br>`fix(backend): handle github api timeout` |
| **`refactor`** | **Thay đổi cấu trúc code** nhưng **không** thay đổi hành vi/logic (tách hàm, tách component, cải thiện kiến trúc). | `refactor(frontend): extract language chart component`<br>`refactor(backend): move github logic to service layer` |
| **`docs`** | **Thay đổi tài liệu** (cập nhật README, CONTRIBUTING, API documentation). | `docs(readme): add setup instructions`<br>`docs(readme): update project structure` |
| **`style`** | **Thay đổi format code** mà không ảnh hưởng logic (sửa indentation, đổi dấu nháy, dùng Prettier/Black). | `style(frontend): format repository page`<br>`style(backend): apply black formatting` |
| **`test`** | **Thêm hoặc sửa code test** (Pytest, Playwright, Unit test, Integration test). | `test(backend): add github service tests`<br>`test(frontend): add repository page tests` |
| **`chore`** | **Các thay đổi kỹ thuật/cấu hình** (cập nhật dependency, thêm gitignore, docker compose, config dự án). | `chore(root): add gitignore`<br>`chore(frontend): update dependencies` |

---
**Phạm vi thay đổi (Scopes)**

| Scope | Phạm vi ảnh hưởng | Ví dụ thực tế |
| :--- | :--- | :--- |
| **`frontend`** | Mọi thay đổi bên trong thư mục `frontend/` | `feat(frontend): add repository tree viewer` |
| **`backend`** | Mọi thay đổi bên trong thư mục `backend/` | `feat(backend): add language statistics endpoint` |
| **`core-ai`** | Mọi thay đổi bên trong thư mục `core-ai/` | `feat(core-ai): add module TF-IDF with null` |
| **`hardware`** | Mọi thay đổi bên trong thư mục `hardware/` | `feat(hardware): add auto return for 3 seconds about temp` |
| **`hybrid`** | Tính năng tác động đồng thời cả 2 folder ví dụ cả backend và frontend trong cùng 1 commit | `feat(hybrid): add repository analysis workflow` |
| **`root`** | Các file cấu hình nằm ở thư mục gốc của dự án | `chore(root): initialize monorepo structure` |
| **`readme`** | Các thay đổi liên quan đến file README.md | `docs(readme): add project roadmap` |
| **`docker`** | Liên quan đến file cấu hình Docker (`Dockerfile`, `docker-compose`) | `chore(docker): add docker compose configuration` |
| **`ci`** | Cấu hình luồng CI/CD (Github Actions, GitLab CI) | `ci(github): add backend workflow` |

---

```bash
# Thực hiện commit
git commit -m "feat: mô tả công việc của bạn tại đây"
```
## 6.Đẩy code lên github (push)
```bash
# Đẩy nhánh của bạn lên server
git push origin <ten-nhanh-cua-ban>
```
## 7.Tạo Pull Request(PR) trên github
Sau khi push:
1. Vào GitHub
2. Bấm "Compare & pull request"

    Nếu không thấy "Compare & pull request" thì qua mục Pull requests và chọn New pull request 
3. Chọn base: main, compare: branch của bạn
4. Tạo PR và chờ review
5. Chờ CI Check
# LƯU Ý
Luôn dùng git status để xem mình đang ở đâu và có file nào chưa lưu không.

Conflict: Nếu gặp lỗi khi Pull hoặc Push (xung đột code), hãy bình tĩnh và báo cho người phụ trách để được hỗ trợ.