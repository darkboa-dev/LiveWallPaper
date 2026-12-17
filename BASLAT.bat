@echo off
cd /d "%~dp0"
set "PY="
for %%C in (py python python3) do if not defined PY (%%C -c "import tkinter" >nul 2>&1 && set "PY=%%C")
for /d %%D in ("%LocalAppData%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "C:\Python3*") do if not defined PY if exist "%%~D\python.exe" set "PY=%%~D\python.exe"
if not defined PY goto yok
"%PY%" -m pip install -q -r requirements.txt || goto hata
"%PY%" -c "import sys,subprocess,pathlib; subprocess.Popen([str(pathlib.Path(sys.executable).with_name('pythonw.exe')),'app.py'])" || goto hata
exit /b
:yok
echo Python bulunamadi. python.org adresinden kurarken "Add python.exe to PATH" kutusunu isaretle.
pause
exit /b 1
:hata
echo Baslatma basarisiz. Yukaridaki hata mesajinin ekran goruntusunu gonder.
pause
exit /b 1
