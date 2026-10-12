# Ứng Dụng Desktop Nghiên Cứu Log

Ứng dụng desktop Windows để nghiên cứu và phân tích log files với khả năng lọc và tìm kiếm mạnh mẽ.

## Tính Năng

- **Đọc nhiều file log lớn** (~50MB mỗi file)
- **Lọc đa tiêu chí**:
  - Mức độ (Level): INFO, WARN, ERROR, DEBUG, TRACE
  - Khoảng thời gian (Time range)
  - Class name (hỗ trợ regex)
  - API Path
  - Tìm kiếm trong Request body
  - Tìm kiếm trong Response body
  - Tìm kiếm từ khóa (tìm chuỗi con, không phân biệt hoa thường; nhiều từ = phải chứa tất cả; `"..."` để tìm nguyên cụm)
- **Hiển thị log**:
  - Bảng với các cột: Thời gian, Mức độ, Class, Thông điệp
  - Xem chi tiết đầy đủ khi click vào entry
  - Tô sáng theo mức độ (ERROR: đỏ, WARN: vàng, DEBUG: xanh)
- **Xuất kết quả**: Markdown hoặc CSV
- **Hiệu năng cao**: 
  - Index cho các bộ lọc (level, thời gian, class, path, REQUEST-ID...)
  - Đọc file theo từng dòng trong background thread, thanh tiến độ theo dung lượng đã đọc
  - Lọc và nhóm chạy ở background thread (hủy được khi đổi bộ lọc), giao diện không bị đứng
  - Debounce filter input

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

## Cấu Trúc Dự Án

```
log-research-app/
├── main.py                 # Entry point
├── ui/
│   ├── main_window.py      # Cửa sổ chính
│   ├── filter_panel.py     # Bảng điều khiển lọc
│   └── log_viewer.py       # Trình xem log
├── core/
│   ├── log_parser.py       # Phân tích log
│   ├── log_indexer.py      # Xây dựng index
│   ├── log_filter.py        # Logic lọc
│   └── log_reader.py         # Đọc file
├── models/
│   └── log_entry.py         # Mô hình dữ liệu
└── utils/
    ├── extract_logs.py      # Script tái sử dụng
    └── helpers.py           # Hàm tiện ích
```

## Sử Dụng

1. **Mở file log**: Click "Mở Tệp" hoặc Ctrl+O, chọn một hoặc nhiều file .log
2. **Lọc log**: Sử dụng các bộ lọc ở bên trái:
   - Chọn mức độ log cần hiển thị
   - Đặt khoảng thời gian (nếu cần)
   - Nhập class name, path, hoặc từ khóa để tìm kiếm
   - Tích "Ẩn dòng không có REQUEST-ID" để chỉ giữ các dòng log thuộc một request (mỗi dòng không có REQUEST-ID là một hàng riêng trong bảng)
3. **Xem chi tiết**: Click vào một dòng trong bảng để xem log đầy đủ ở phần dưới
4. **Xuất kết quả**: Click "Xuất Kết Quả" hoặc Ctrl+E để xuất các entry đã lọc

## Yêu Cầu

- Python 3.10+
- PyQt6

## Ghi Chú

- Ứng dụng hỗ trợ định dạng log Spring Boot
- File log lớn sẽ được load trong background thread để không block UI
- Index được xây dựng tự động khi load file để tăng tốc độ lọc và tìm kiếm

