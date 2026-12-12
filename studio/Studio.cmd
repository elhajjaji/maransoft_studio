@echo off
rem MaranSoft Studio : double-cliquez pour ouvrir l'assistant de création d'applications.
setlocal
set "SERVER=%~dp0server.py"
cd /d "%USERPROFILE%"
where py >nul 2>nul && (py -3 "%SERVER%" --open %* & goto :end)
where python >nul 2>nul && (python "%SERVER%" --open %* & goto :end)
echo Python 3.12+ est introuvable. Installez-le depuis https://www.python.org/downloads/ puis relancez.
pause
:end
endlocal
