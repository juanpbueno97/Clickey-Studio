@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================================
echo   Compilando Clickey Studio con icono personalizado
echo ========================================================
echo.

if not exist "clickey_studio.py" (
    echo [ERROR] No se encontro clickey_studio.py en esta carpeta.
    pause
    exit /b 1
)

if not exist "clickey_studio.ico" (
    echo [ERROR] No se encontro clickey_studio.ico en esta carpeta.
    pause
    exit /b 1
)

taskkill /F /IM "Clickey Studio.exe" >nul 2>&1

:: Verificar si PyInstaller esta disponible; si no, instalarlo
py -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo PyInstaller no esta instalado en este Python. Instalando...
    py -m pip install pyinstaller
    if errorlevel 1 (
        echo [ERROR] No se pudo instalar PyInstaller.
        pause
        exit /b 1
    )
)

:: Verificar si imageio-ffmpeg esta disponible; si no, instalarlo
py -c "import imageio_ffmpeg" >nul 2>&1
if errorlevel 1 (
    echo imageio-ffmpeg no esta instalado. Instalando dependencias de grabacion H.264...
    py -m pip install imageio-ffmpeg mss numpy pynput
    if errorlevel 1 (
        echo [ERROR] No se pudo instalar imageio-ffmpeg.
        pause
        exit /b 1
    )
)

if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "Clickey Studio.spec" del /f /q "Clickey Studio.spec"
if exist "Clickey Studio.exe" del /f /q "Clickey Studio.exe"

py -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name "Clickey Studio" ^
    --icon="%~dp0clickey_studio.ico" ^
    --add-data "%~dp0clickey_studio.ico;." ^
    --collect-binaries imageio_ffmpeg ^
    "%~dp0clickey_studio.py"

if not exist "dist\Clickey Studio.exe" (
    echo.
    echo [ERROR] PyInstaller no genero el ejecutable. Revisa los mensajes anteriores.
    pause
    exit /b 1
)

copy /Y "dist\Clickey Studio.exe" "%~dp0Clickey Studio.exe" >nul

if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "Clickey Studio.spec" del /f /q "Clickey Studio.spec"

ie4uinit.exe -show >nul 2>&1

echo.
echo [OK] Compilacion finalizada: "%~dp0Clickey Studio.exe"
for %%A in ("%~dp0Clickey Studio.exe") do echo      Tamano generado: %%~zA bytes
echo.
pause