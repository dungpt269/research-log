# Ứng Dụng Desktop Nghiên Cứu Log

Ứng dụng desktop Windows để nghiên cứu và phân tích log Spring Boot: đọc nhiều file log lớn, gom các dòng log theo
`REQUEST-ID`, lọc/tìm kiếm nhiều tiêu chí, xem request/response và xuất kết quả.

> Có thêm phiên bản chạy trong trình duyệt (đọc được `.gz`, có màn phân tích lỗi/API/restart, ít RAM hơn): xem
> [web/README.md](web/README.md).

## Tính Năng

- **Đọc nhiều file log lớn** (~50MB mỗi file) trong background thread, thanh tiến độ theo dung lượng đã đọc
- **Gom theo request**: mỗi hàng trong bảng là một request (tất cả dòng log cùng `REQUEST-ID`). Mỗi dòng log không có
  `REQUEST-ID` là một hàng riêng (hiển thị "(No REQUEST-ID)")
- **Lọc** (các điều kiện kết hợp bằng AND):
  - Mức độ (Level): INFO, WARN, ERROR, DEBUG, TRACE
  - Khoảng thời gian (Time range)
  - Class name (hỗ trợ regex)
  - REQUEST-ID (khớp một phần), tùy chọn "Ẩn dòng không có REQUEST-ID"
  - HTTP Method (chọn nhiều), User ID, API Path
- **Tìm kiếm** (các điều kiện kết hợp bằng OR với nhau, rồi AND với các bộ lọc ở trên):
  - Tìm trong Request body, tìm trong Response body
  - Tìm từ khóa: tìm chuỗi con, không phân biệt hoa thường; nhiều từ = phải chứa tất cả; `"..."` để tìm nguyên cụm
- **Hiển thị**:
  - Bảng: Thời gian, REQUEST-ID, Method, Path, Số dòng log, Status, File nguồn, Dòng bắt đầu, Dòng kết thúc,
    Thời gian xử lý (sắp xếp được theo từng cột)
  - Tô màu hàng theo status (>= 500 đỏ, >= 400 vàng) hoặc theo level ERROR/WARN
  - Chọn một hàng để xem Request, Response (JSON) và toàn bộ log của request đó
- **Xuất kết quả** ra Markdown hoặc CSV (theo thứ tự đang hiển thị trên bảng; CSV mã hóa UTF-8 có BOM để Excel đọc
  đúng tiếng Việt)
- **Hiệu năng**: index cho các bộ lọc, lọc và nhóm chạy ở background thread (hủy được khi đổi bộ lọc) nên giao diện
  không bị đứng, debounce khi gõ

## Cài Đặt

### Cài Đặt Nhanh (Đã có Python)

1. Cài đặt dependencies:
```bash
python -m pip install -r requirements.txt
```

2. Chạy ứng dụng:
```bash
python main.py
```

Hoặc double-click vào file `run_app.bat` (sẽ tự động kiểm tra và cài đặt dependencies nếu cần)

### Cài Đặt Cho Máy Chưa Có Python

**Xem hướng dẫn chi tiết:** [HUONG_DAN_CAI_DAT.md](HUONG_DAN_CAI_DAT.md)

Tóm tắt:
1. Cài đặt Python từ https://www.python.org/downloads/ (nhớ tích "Add Python to PATH")
2. Chạy `install_dependencies.bat` hoặc `python -m pip install -r requirements.txt`
3. Chạy `run_app.bat` hoặc `python main.py`

## Sử Dụng

1. **Mở file log**: Click "Mở Tệp" hoặc Ctrl+O, chọn một hoặc nhiều file .log
2. **Lọc log**: Sử dụng các bộ lọc ở bên trái:
   - Chọn mức độ log cần hiển thị
   - Đặt khoảng thời gian (tích "Bật lọc thời gian")
   - Nhập class name, REQUEST-ID, User ID, path hoặc từ khóa để tìm kiếm
   - Tích "Ẩn dòng không có REQUEST-ID" để chỉ giữ các dòng log thuộc một request
3. **Xem chi tiết**: Click vào một dòng trong bảng để xem Request, Response và log đầy đủ ở phần dưới
4. **Xuất kết quả**: Click "Xuất Kết Quả" hoặc Ctrl+E để xuất các request đang hiển thị

## Định Dạng Log Được Hỗ Trợ

- Dòng log chuẩn Spring Boot: `YYYY-MM-DD HH:MM:SS.mmm  LEVEL PID --- [thread] class : message`
- Các dòng không bắt đầu bằng một dòng log mới (stack trace, `Caused by:`, message nhiều dòng) được gộp vào dòng log
  đứng trước
- Block `LOGGING REQUEST` / `LOGGING PAYLOAD` / `LOGGING RESPONSE` với các nhãn `[REQUEST-ID]`, `[USER-ID]`, `[METHOD]`,
  `[PATH]`, `[STATUS]`, `[BODY REQUEST]`, `[BODY RESPONSE]` (mỗi block đọc tối đa 51 dòng)

## Cấu Trúc Dự Án

```
research-log/
├── main.py                    # Entry point
├── core/                      # Logic xử lý, không phụ thuộc giao diện
│   ├── log_parser.py          # Phân tích file log (đọc theo luồng)
│   ├── log_reader.py          # Đọc nhiều file trong background thread, báo tiến độ
│   ├── log_indexer.py         # Xây dựng index cho các bộ lọc
│   ├── log_filter.py          # Logic lọc và tìm kiếm
│   └── exporter.py            # Trích JSON, xuất Markdown/CSV
├── models/
│   ├── log_entry.py           # Một dòng log
│   └── grouped_log_entry.py   # Nhóm các dòng log cùng REQUEST-ID (một request)
├── ui/
│   ├── main_window.py         # Cửa sổ chính
│   ├── filter_panel.py        # Bảng điều khiển lọc
│   ├── filter_runner.py       # Chạy lọc + nhóm ở background thread
│   ├── log_viewer.py          # Bảng request và khung chi tiết
│   └── styles.py              # Màu sắc, font, stylesheet dùng chung
├── utils/
│   ├── group_entries.py       # Nhóm entries theo REQUEST-ID
│   ├── cancellation.py        # Hủy tác vụ chạy lâu
│   └── logger.py              # Cấu hình logging
├── tests/                     # Bộ test (unittest)
├── pyproject.toml             # Cấu hình black và ruff
└── requirements-dev.txt       # Công cụ cho người phát triển (black, ruff)
```

## Chạy Test

```bash
python -m unittest discover -s tests -t . -v
```

Các test giao diện chạy ở chế độ Qt `offscreen` nên không hiện cửa sổ nào.

## Định Dạng Và Kiểm Tra Mã

Dành cho người phát triển. Cài công cụ rồi chạy từ thư mục gốc (cấu hình trong `pyproject.toml`, độ dài dòng tối đa 120):

```bash
python -m pip install -r requirements-dev.txt
python -m black .          # định dạng mã
python -m ruff check .     # kiểm tra lỗi (import/biến không dùng, lỗi cú pháp, các lỗi hay gặp...)
```

## Yêu Cầu

- Python 3.10+
- PyQt6 (đã kiểm thử với Python 3.12 và PyQt6 6.10)

## Ghi Chú

- Ứng dụng hỗ trợ định dạng log Spring Boot
- Toàn bộ log được giữ trong bộ nhớ, khoảng 4-5 lần dung lượng file log (đo trên một file 53MB: thêm khoảng 250MB RAM),
  nên nạp nhiều file lớn cùng lúc sẽ tốn RAM tương ứng
