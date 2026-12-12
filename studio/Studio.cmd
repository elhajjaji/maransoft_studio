@echo off
rem MaranSoft Studio: double-click to open the application creation wizard.
setlocal
set "SERVER=%~dp0server.py"
cd /d "%USERPROFILE%"
where py >nul 2>nul && (py -3 "%SERVER%" --open %* & goto :end)
where python >nul 2>nul && (python "%SERVER%" --open %* & goto :end)
echo Python 3.12+ cannot be found. Install it from https://www.python.org/downloads/ then run again.
pause
:end
endlocal
