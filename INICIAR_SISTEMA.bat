@echo off
title NetAdmin - Servidor Local Wi-Fi
set FLASK_DEBUG=0
echo ========================================================
echo   Iniciando NetAdmin (NetGuard Home IP) - Servidor Local
echo ========================================================
echo.
echo [INFO] Proceso unificado: Web (5000) y Proxy (8888)
echo        comparten cache, politicas y eventos en memoria.
echo [INFO] Modo depuracion desactivado por seguridad.
echo.
cd /d "%~dp0"
echo Abriendo navegador en http://127.0.0.1:5000 ...
start http://127.0.0.1:5000
echo Ejecutando run.py ...
py -3.14 run.py || py run.py || python run.py
pause
