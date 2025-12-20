@echo off
REM Script để chạy ứng dụng Log Research
REM Tự động kiểm tra và cài đặt dependencies nếu cần

echo ========================================
echo    Log Research Application
echo ========================================
echo.

REM Kiểm tra Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python chua duoc cai dat hoac khong co trong PATH
    echo.
    echo Vui long:
    echo 1. Cai dat Python tu https://www.python.org/downloads/
    echo 2. Dam bao tich chon "Add Python to PATH" khi cai dat
    echo 3. Chay lai script nay
    echo.
    pause
    exit /b 1
)

echo [OK] Python da duoc cai dat
python --version
echo.

REM Chuyển đến thư mục script
cd /d "%~dp0"

REM Kiểm tra PyQt6
python -c "import PyQt6" >nul 2>&1
if errorlevel 1 (
    echo [INFO] PyQt6 chua duoc cai dat. Dang cai dat...
    echo.
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Khong the cai dat dependencies
        echo.
        pause
        exit /b 1
    )
    echo.
    echo [OK] Da cai dat thanh cong!
    echo.
) else (
    echo [OK] PyQt6 da duoc cai dat
    echo.
)

REM Chạy ứng dụng
echo Dang khoi dong ung dung...
echo.
python main.py

if errorlevel 1 (
    echo.
    echo [ERROR] Co loi xay ra khi chay ung dung
    echo.
    pause
)

