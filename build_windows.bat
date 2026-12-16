@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ==========================================
echo          ROSA CAD - СБОРКА EXE
echo ==========================================
echo.

where py >nul 2>nul
if errorlevel 1 (
    echo ОШИБКА: Python Launcher (py) не найден.
    echo Установите Python 3.11 или 3.12 с сайта python.org
    echo При установке отметьте Add Python to PATH.
    pause
    exit /b 1
)

py -3 -m venv .venv
if errorlevel 1 goto error

call .venv\Scripts\activate.bat
if errorlevel 1 goto error

python -m pip install --upgrade pip
if errorlevel 1 goto error

python -m pip install -r requirements.txt
if errorlevel 1 goto error

python -m pip install "pyinstaller>=6.10"
if errorlevel 1 goto error

echo.
echo Проверка вычислительных тестов...
python -m unittest -v
if errorlevel 1 (
    echo ВНИМАНИЕ: тесты завершились с ошибкой. Сборка остановлена.
    goto error
)

echo.
echo Сборка приложения...
python -m PyInstaller --noconfirm --clean --windowed --onedir ^
  --name ROSA_CAD ^
  --add-data "assets;assets" ^
  --hidden-import PySide6.QtMultimedia ^
  --collect-submodules PySide6 ^
  main.py

if errorlevel 1 goto error

echo.
echo ==========================================
echo СБОРКА ЗАВЕРШЕНА!
echo Файл запуска:
echo dist\ROSA_CAD\ROSA_CAD.exe
echo.
echo Передавайте ПОЛНУЮ папку dist\ROSA_CAD,
echo а не один EXE отдельно.
echo ==========================================
pause
exit /b 0

:error
echo.
echo СБОРКА НЕ УДАЛАСЬ. Смотрите сообщения выше.
pause
exit /b 1
