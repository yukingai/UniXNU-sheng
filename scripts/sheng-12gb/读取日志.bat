@echo off
chcp 65001 >nul
cd /d "%~dp0"
set FB=
if exist "%~dp0fastboot.exe" set FB="%~dp0fastboot.exe"
if not defined FB where fastboot >nul 2>nul && set FB=fastboot
if not defined FB (
  echo 找不到 fastboot.exe：请把 Android platform-tools 里的 fastboot.exe、AdbWinApi.dll、AdbWinUsbApi.dll 复制到本文件夹，
  echo 或者把 platform-tools 所在目录加进系统 PATH。
  pause
  exit /b 1
)
python -c "import serial" 2>nul || (
  echo 还没装 pyserial，请先双击“安装依赖.bat”。
  pause
  exit /b 1
)
echo 第 1 步：确认平板在 fastboot 模式...
%FB% devices
echo.
echo 第 2 步：启动 Linux 日志读取系统（只在内存里运行，不会改动平板）...
%FB% boot sheng-linux-log.img || goto err
echo.
echo 第 3 步：等待平板连上并读取日志，大约 1 到 2 分钟，请不要拔线...
python read-sheng-log-win.py --out sheng-logs
echo.
echo 完成！日志在本文件夹的 sheng-logs 里。
pause
exit /b 0
:err
echo 出错了。
pause
exit /b 1
