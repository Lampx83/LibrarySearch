# Tra cứu tài liệu thư viện

Ứng dụng tra cứu thông tin từ các file Excel/CSV tài liệu thư viện: ProQuest, Springer, Elsevier, Emerald, SAGE, IGPublishing, Sách in ngoại văn, Sách in Việt văn.

## Yêu cầu

- Node.js 18+
- Python 3.10+ (backend)
- Các file dữ liệu nằm trong thư mục cấu hình (mặc định: Synology Drive – Tra cứu tài liệu)

## Cấu hình

1. Copy `.env.example` thành `.env` (trong thư mục `backend` hoặc root).
2. Chỉnh `LIBRARY_DATA_DIR` trỏ tới thư mục chứa các file:
   - `Danh mục ebook & eTextbook ProQuest.xlsx`
   - `Ebook Springer.xlsx`
   - `Elsevier.xlsx`
   - `Emerald Insight.xlsx`
   - `IGPublishing.xlsx`
   - `Journal SAGE.xlsx`
   - `ProQuest Central NEU.xlsx`
   - `Dữ liệu 20072026.xlsx` (gồm sách in tiếng Việt, tiếng Anh)
   - `Sách in bổ sung.xlsx` (30/12/2026): 136 cuốn chỉ có trong hai tệp CSV cũ, lấy lại nhan đề đủ dấu từ OPAC. Hai tệp cũ đã bỏ vì mất dấu tiếng Việt và trùng dữ liệu mới.

## Chạy ứng dụng

### Cài đặt

```bash
cd Tools/LibrarySearch
npm install
cd backend && pip install -r requirements.txt   # hoặc: pip install pandas openpyxl fastapi uvicorn python-dotenv
```

### Chạy (frontend + backend)

```bash
# Từ thư mục Tools/LibrarySearch
npm run start
```

- Frontend: http://localhost:3002  
- Backend API: http://localhost:8001  

### Chạy riêng từng phần

**Backend:**

```bash
cd backend
export LIBRARY_DATA_DIR="/đường/dẫn/tới/Tra cứu tài liệu"  # nếu cần
uvicorn main:app --reload --port 8001
```

**Frontend (sau khi backend đã chạy):**

```bash
npm run dev
```

Mặc định frontend chạy tại http://localhost:3002 và **proxy** mọi request `/api/*` sang backend tại http://localhost:8001, nên trên Network tab bạn vẫn thấy URL là `http://localhost:3002/api/search?...` — đây là đúng, request được Vite chuyển tiếp tới backend.

Nếu bạn chạy **backend ở port khác** (vd. Docker backend tại 8021) và muốn frontend gọi trực tiếp tới backend đó, tạo/sửa file `.env` tại thư mục gốc và thêm:

```bash
VITE_API_BASE=http://localhost:8021/api
```

Sau đó chạy lại `npm run dev`. Khi đó API sẽ gọi thẳng tới `http://localhost:8021/api/search?...` thay vì qua proxy 3002.

## API

- `GET /api/sources` – Danh sách nguồn đã load và số dòng.
- `GET /api/search?q=<từ khóa>&source=<source_id>&limit=100` – Tìm kiếm trong tất cả cột.
- `POST /api/search` – Body JSON: `{ "q": "từ khóa", "source": null, "limit": 100 }`.

Tìm kiếm không phân biệt hoa thường, tìm trong mọi cột (nhan đề, tác giả, chủ đề, barcode, v.v.).

## Công cụ trong giao diện

- **Xuất CSV**: Tải danh sách kết quả hiện tại ra file CSV (UTF-8).
- **Sắp xếp**: Chuyển giữa sắp theo nguồn và sắp theo tên sách A→Z.
- **In**: In trang kết quả.
- **Chia sẻ**: Copy link tìm kiếm; mở link sẽ tự tìm theo từ khóa.
- **Trích dẫn APA**: Mỗi bản ghi có nút copy trích dẫn APA.
- **Phím tắt**: `/` focus tìm kiếm, `Esc` xóa.
- **Tải thêm**: Nút "Tải thêm kết quả" khi có đủ 150 bản ghi.

## Deploy lên Portainer (Docker)

Ứng dụng chạy độc lập (frontend + backend trong Docker), có thể deploy qua **Git repository** trong Portainer. Sau khi deploy, dùng URL này làm **API cho AI Portal** (apiProxyTarget).

### Cấu trúc Docker

- **frontend**: Build Vite → nginx, cổng **8019**.
- **backend**: FastAPI, cổng **8021**. **Dữ liệu Excel/CSV đã nhúng** trong repo (`backend/data/`), được copy vào image tại `/data` — deploy xong là dùng được, không cần mount volume.

### Deploy qua Git repository trong Portainer

1. Vào Portainer → **Stacks** → **Add stack**.
2. Đặt tên stack (vd. `library-search`).
3. Chọn **Git repository**:
   - **Repository URL**: `https://github.com/Lampx83/LibrarySearch.git`
   - **Compose path**: `docker-compose.yml`
   - **Branch**: `main`
4. (Tùy chọn) **Environment variables**: `HTTP_PORT` (8019), `BACKEND_PORT` (8021).
5. **Deploy the stack**. Dữ liệu đã nằm trong image, không cần cấu hình thêm.

### Dữ liệu Excel/CSV (tùy chọn)

**Mặc định:** Dữ liệu nằm trong repo (`backend/data/`) và được đóng gói vào image. Deploy từ Git là có sẵn, không bị 503.

**Muốn dùng thư mục khác trên host:** Sửa `docker-compose.yml`, bật lại `volumes` của backend và mount thư mục chứa file vào `/data`:

```yaml
volumes:
  - /đường/dẫn/trên/máy/chứa/file:/data
```

### Lỗi 503 khi tìm kiếm

Chỉ xảy ra nếu backend không đọc được file nào (vd. bạn mount volume trống lên `/data`). Deploy mặc định (dữ liệu nhúng trong image) thì không bị 503. Nếu đã bật volume: kiểm tra thư mục host có file, hoặc tắt volume để dùng dữ liệu nhúng.

### Truy cập ứng dụng

- **Giao diện (frontend)**: `http://<máy-chủ>:8019` (vd. `http://101.96.66.232:8019`).
- **API (backend)**: `http://<máy-chủ>:8021` — dùng cho AI Portal (apiProxyTarget). VD: `http://101.96.66.232:8021`.

### Kết nối AI Portal với bản deploy trên Portainer

1. Trong AI Portal: **Cài đặt** → **Cài đặt công cụ** → tool **Tra cứu tài liệu thư viện** (đã cài từ package zip) → **Cấu hình**.
2. **API Proxy Target (URL)**: nhập **địa chỉ backend**, cổng **8021**, ví dụ:
   - `http://101.96.66.232:8021` (không thêm `/api` — Portal sẽ gọi `/api/sources`, `/api/search` tới URL này).
   - Hoặc `http://<IP-máy-chủ>:8021` nếu khác IP.
3. Lưu. Portal sẽ proxy mọi request từ iframe tới backend tại cổng 8021.

**Chạy bằng docker-compose tại máy (không dùng Portainer):**

```bash
git clone https://github.com/Lampx83/LibrarySearch.git
cd LibrarySearch
cp .env.docker.example .env
# Chỉnh .env: HTTP_PORT=8019, BACKEND_PORT=8021, LIBRARY_DATA_DIR (hoặc mount volume)
docker compose up -d --build
# Giao diện: http://localhost:8019 — API: http://localhost:8021
```

---

## Đóng gói và đưa lên AI Portal

Ứng dụng có thể được nhúng vào AI Portal dưới dạng **tool (frontend-only)**. Cách đóng gói giống các app khác trong Tools: dùng `npm run pack`, zip nằm trong `dist/`.

### Bước 1: Đóng gói (pack)

```bash
cd Tools/LibrarySearch
npm install   # lần đầu (cần adm-zip)
npm run pack
```

Tạo file **`dist/library-search-app-package.zip`** (manifest + public/ trong zip, base path `/embed/library-search/`).

- **pack:basepath**: build với base path tùy chỉnh rồi tạo `dist/library-search-app-package-basepath.zip` (dùng khi nhúng ở đường dẫn khác).
- **pack:standalone**: tạo zip đầy đủ (frontend + backend + Docker) để chạy độc lập: `LibrarySearch-1.0.0.zip`.

### Bước 2: Cài vào AI Portal

1. Đăng nhập AI Portal với tài khoản admin.
2. Vào **Cài đặt** → **Cài đặt ứng dụng từ file** → chọn **`library-search-app-package.zip`** (trong thư mục `dist/`) → Cài đặt.
3. Vào **Cài đặt công cụ** → chọn tool **Tra cứu tài liệu thư viện** (alias: `library-search`) → **Chỉnh sửa**.
4. Trong **config_json** có thể thêm key `apiProxyTarget` = URL backend (vd. `http://101.96.66.232:8021`). Nếu cài từ file zip chuẩn của ứng dụng, **apiProxyTarget** đã được đặt mặc định là `http://101.96.66.232:8021` (backend LibrarySearch trên Portainer). Lưu.

### Bước 3: Chạy backend LibrarySearch

Backend Python phải chạy và truy cập được từ máy chạy Portal. Portal proxy request từ iframe tới URL này.

```bash
cd Tools/LibrarySearch/backend
python3 -m uvicorn main:app --reload --port 8001
```

Sau đó trong Portal: **Công cụ** → **Tra cứu tài liệu thư viện**.
