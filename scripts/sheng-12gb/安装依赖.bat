@echo off
chcp 65001 >nul
echo 安装读取日志需要的 Python 组件 pyserial（只需运行一次）...
python -m pip install --user pyserial || goto err
echo.
echo 安装完成。以后双击“读取日志.bat”即可。
pause
exit /b 0
:err
echo 安装失败：请确认这台电脑已安装 Python，并能上网。
pause
exit /b 1
