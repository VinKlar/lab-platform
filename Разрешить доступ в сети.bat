@echo off
setlocal
chcp 65001 >nul
title Разрешить доступ в сети

net session >nul 2>&1
if errorlevel 1 (
    echo Запрашиваем права администратора...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo Открываем порты платформы для локальной подсети:
echo    TCP 8010, 8080, 8091
echo    UDP 8081, 8082
echo.

netsh advfirewall firewall delete rule name="Платформа практик (TCP)" >nul 2>&1
netsh advfirewall firewall delete rule name="Платформа практик (UDP)" >nul 2>&1

netsh advfirewall firewall add rule name="Платформа практик (TCP)" dir=in action=allow protocol=TCP localport=8010,8080,8091 remoteip=localsubnet profile=any enable=yes
netsh advfirewall firewall add rule name="Платформа практик (UDP)" dir=in action=allow protocol=UDP localport=8081,8082 remoteip=localsubnet profile=any enable=yes

echo.
echo Готово. Правила действуют только для адресов локальной подсети.
echo Чтобы удалить их позже:
echo    netsh advfirewall firewall delete rule name="Платформа практик (TCP)"
echo    netsh advfirewall firewall delete rule name="Платформа практик (UDP)"
echo.
pause
