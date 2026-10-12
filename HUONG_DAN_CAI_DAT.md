# Hướng Dẫn Cài Đặt Ứng Dụng Nghiên Cứu Log

Hướng dẫn này sẽ giúp bạn cài đặt ứng dụng trên máy tính Windows chưa có môi trường Python.

## Yêu Cầu Hệ Thống

- Windows 10/11 (64-bit)
- Khoảng 200MB dung lượng ổ cứng trống
- Kết nối Internet để tải các package cần thiết

## Các Bước Cài Đặt

### Bước 1: Cài Đặt Python

1. **Tải Python:**
   - Truy cập: https://www.python.org/downloads/
   - Tải phiên bản Python 3.10 trở lên (khuyến nghị Python 3.11 hoặc 3.12)
   - Chọn file installer cho Windows (ví dụ: `python-3.12.0-amd64.exe`)

2. **Cài đặt Python:**
   - Chạy file installer vừa tải
   - **QUAN TRỌNG:** Tích chọn "Add Python to PATH" ở đầu cửa sổ cài đặt
   - Chọn "Install Now" hoặc "Customize installation"
   - Nếu chọn "Customize installation":
     - Tích chọn tất cả các tùy chọn trong "Optional Features"
     - Trong "Advanced Options", đảm bảo "Add Python to environment variables" được chọn
   - Chờ quá trình cài đặt hoàn tất
   - Click "Close" khi hoàn thành

3. **Kiểm tra cài đặt:**
   - Mở PowerShell hoặc Command Prompt
   - Gõ lệnh: `python --version`
   - Nếu hiển thị phiên bản Python (ví dụ: `Python 3.12.0`) thì đã cài đặt thành công
   - Nếu không nhận diện, thử lệnh: `py --version`

### Bước 2: Cài Đặt Ứng Dụng

1. **Tải hoặc sao chép thư mục ứng dụng:**
   - Đảm bảo bạn có toàn bộ thư mục `research-log` với các file:
     - `main.py`
     - `requirements.txt`
     - Các thư mục: `ui/`, `core/`, `models/`, `utils/`

2. **Mở terminal tại thư mục ứng dụng:**
   - Mở File Explorer, điều hướng đến thư mục `research-log`
   - Click vào thanh địa chỉ, gõ `powershell` và nhấn Enter
   - Hoặc click chuột phải vào thư mục, chọn "Open in Terminal" (Windows 11)
   - Hoặc Shift + Click chuột phải, chọn "Open PowerShell window here"

3. **Cài đặt các thư viện cần thiết:**
   - Trong PowerShell, chạy lệnh:
     ```powershell
     python -m pip install --upgrade pip
     ```
   - Sau đó cài đặt dependencies:
     ```powershell
     python -m pip install -r requirements.txt
     ```
   - Quá trình này sẽ tải và cài đặt PyQt6 và các thư viện liên quan (khoảng 100MB)
   - Chờ đến khi thấy thông báo "Successfully installed..."

### Bước 3: Chạy Ứng Dụng

1. **Khởi động ứng dụng:**
   - Trong PowerShell tại thư mục ứng dụng, chạy:
     ```powershell
     python main.py
     ```
   - Cửa sổ ứng dụng sẽ hiển thị

2. **Tạo shortcut (tùy chọn):**
   - Tạo file `run_app.bat` trong thư mục ứng dụng với nội dung:
     ```batch
     @echo off
     cd /d "%~dp0"
     python main.py
     pause
     ```
   - Double-click vào file `run_app.bat` để chạy ứng dụng

## Xử Lý Lỗi Thường Gặp

### Lỗi: "python is not recognized"

**Nguyên nhân:** Python chưa được thêm vào PATH hoặc chưa cài đặt.

**Giải pháp:**
1. Kiểm tra Python đã cài đặt chưa: `py --version`
2. Nếu `py` hoạt động, sử dụng `py` thay vì `python`:
   ```powershell
   py -m pip install -r requirements.txt
   py main.py
   ```
3. Nếu không hoạt động, cài lại Python và đảm bảo tích chọn "Add Python to PATH"

### Lỗi: "No module named 'PyQt6'"

**Nguyên nhân:** PyQt6 chưa được cài đặt.

**Giải pháp:**
```powershell
python -m pip install PyQt6
```
hoặc
```powershell
py -m pip install PyQt6
```

### Lỗi: "pip is not recognized"

**Nguyên nhân:** pip chưa được cài đặt hoặc không có trong PATH.

**Giải pháp:**
1. Cài lại Python với tùy chọn "pip" được chọn
2. Hoặc sử dụng: `python -m ensurepip --upgrade`

### Lỗi khi cài đặt PyQt6: "Failed building wheel"

**Nguyên nhân:** Thiếu Visual C++ Build Tools.

**Giải pháp:**
1. Tải và cài đặt Microsoft C++ Build Tools:
   - https://visualstudio.microsoft.com/visual-cpp-build-tools/
   - Chọn "Desktop development with C++" workload
2. Hoặc cài đặt pre-built wheel:
   ```powershell
   python -m pip install --only-binary :all: PyQt6
   ```

### Ứng dụng không hiển thị cửa sổ

**Nguyên nhân:** Có thể có lỗi trong code hoặc thiếu dependencies.

**Giải pháp:**
1. Chạy trong terminal để xem lỗi:
   ```powershell
   python main.py
   ```
2. Kiểm tra tất cả file đã có đầy đủ chưa
3. Đảm bảo đã cài đặt đầy đủ dependencies

## Cài Đặt Nhanh (Tóm Tắt)

```powershell
# 1. Kiểm tra Python
python --version

# 2. Nâng cấp pip
python -m pip install --upgrade pip

# 3. Cài đặt dependencies
python -m pip install -r requirements.txt

# 4. Chạy ứng dụng
python main.py
```

## Gỡ Cài Đặt

Nếu muốn gỡ cài đặt:

1. **Gỡ Python (nếu không dùng cho mục đích khác):**
   - Settings > Apps > Python > Uninstall

2. **Xóa ứng dụng:**
   - Xóa thư mục `research-log`

3. **Xóa các package đã cài (tùy chọn):**
   ```powershell
   python -m pip uninstall PyQt6 PyQt6-Qt6 PyQt6-sip
   ```

## Hỗ Trợ

Nếu gặp vấn đề trong quá trình cài đặt:

1. Kiểm tra phiên bản Python: `python --version` (cần >= 3.10)
2. Kiểm tra pip: `python -m pip --version`
3. Xem log lỗi chi tiết trong terminal
4. Đảm bảo kết nối Internet ổn định khi tải packages

## Tạo File Thực Thi Độc Lập (Optional)

Nếu muốn tạo file .exe để chạy không cần Python:

1. Cài đặt PyInstaller:
   ```powershell
   python -m pip install pyinstaller
   ```

2. Tạo file thực thi:
   ```powershell
   pyinstaller --onefile --windowed --name "LogResearchApp" main.py
   ```

3. File .exe sẽ nằm trong thư mục `dist/`

---

**Lưu ý:** File .exe sẽ có kích thước lớn (~50-100MB) vì chứa toàn bộ Python runtime và các thư viện.

