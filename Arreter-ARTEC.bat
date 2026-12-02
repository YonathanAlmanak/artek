@echo off
setlocal
chcp 65001 >nul
title Fermer ARTEC

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop_artec.ps1"
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ARTEC] L'arret a rencontre un avertissement - code %EXIT_CODE%.
    if not "%ARTEC_NO_PAUSE%"=="1" (
        echo Appuyez sur une touche pour fermer cette fenetre...
        pause >nul
    )
    exit /b %EXIT_CODE%
)

if not "%ARTEC_NO_PAUSE%"=="1" (
    timeout /t 2 /nobreak >nul
)
exit /b 0
