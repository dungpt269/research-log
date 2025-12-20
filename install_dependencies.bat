@echo off
REM Script để cài đặt dependencies cho ứng dụng

echo ========================================
echo    Cai Dat Dependencies
echo ========================================
echo.

REM Kiểm tra Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python chua duoc cai dat!
    echo Vui long cai dat Python truoc.
    pause
    exit /b 1
)

echo [OK] Python da duoc cai dat
python --version
echo.

REM Chuyển đến thư mục script
cd /d "%~dp0"

echo Dang nang cap pip...
python -m pip install --upgrade pip
echo.

echo Dang cai dat dependencies tu requirements.txt...
echo (Qua trinh nay co the mat mot chut thoi gian...)
echo.
python -m pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo [ERROR] Co loi xay ra khi cai dat
    echo.
    pause
    exit /b 1
)

echo.
echo ========================================
echo    Cai Dat Thanh Cong!
echo ========================================
echo.
echo Ban co the chay ung dung bang lenh:
echo   python main.py
echo.
echo Hoac double-click vao file run_app.bat
echo.
pause

