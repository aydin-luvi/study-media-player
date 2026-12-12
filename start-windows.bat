@echo off
rem Study Media Player - start on Windows. Double-click this file.
rem
rem Needs Python 3.10 or newer (python.org) and VLC media player (videolan.org, 64-bit).
rem The first start puts the Python packages the player needs (PyQt6, python-vlc, imageio-ffmpeg;
rem about 150 MB) into a private .venv folder inside this folder, after asking. Nothing else on
rem the computer is changed.
rem
rem After the first set-up it offers to add the player to the Start menu, the desktop and "Open
rem with" for video and audio files (your Windows account only); then this file is not needed
rem for starting any more. Settings in the player can change that later.
rem
rem   start-windows.bat                     start the player
rem   start-windows.bat --check             only check that everything is in place
rem   start-windows.bat --add-shortcuts     add the Start menu / desktop shortcuts and "Open with"
rem   start-windows.bat --remove-shortcuts  remove them again (the study library stays)
rem
rem Every question is answered with one key press, Y or N: choice /C YN names the keys, and /N
rem leaves out the bare "[Y,N]?" because the question says it in words.
setlocal
title Study Media Player
cd /d "%~dp0"

rem --- the .venv of an earlier start, if its Python still works --------------------------------
if not exist ".venv\Scripts\python.exe" goto find_python
".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
if not errorlevel 1 goto have_venv
echo The .venv folder was made with a Python that is no longer installed; it is set up again.
if exist ".venv-old" rmdir /s /q ".venv-old"
ren ".venv" ".venv-old"

:find_python
rem --- Python 3.10 or newer --------------------------------------------------------------------
set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=py -3"
if defined PY goto have_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul && set "PY=python"
if defined PY goto have_python
echo Python 3.10 or newer is needed, and it is not installed yet.
echo Download it from https://www.python.org/downloads/windows/ and install it.
echo In the installer, tick "Add python.exe to PATH". Then double-click start-windows.bat again.
echo.
choice /C YN /N /M "Open the download page now? Press Y for yes or N for no."
if not errorlevel 2 start "" "https://www.python.org/downloads/windows/"
pause
exit /b 1

:have_python
rem --- the private .venv with the Python packages -------------------------------------------
echo First start: the player needs a few Python packages (PyQt6, python-vlc, imageio-ffmpeg;
echo about 150 MB). They go into a folder named .venv inside this folder.
if /I "%~1"=="--check" goto not_set_up
choice /C YN /N /M "Download and set them up now? Press Y for yes or N for no."
if errorlevel 2 goto not_set_up
%PY% -m venv .venv
if errorlevel 1 goto venv_failed
:have_venv
set "VPY=.venv\Scripts\python.exe"
"%VPY%" -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PyQt6', 'vlc', 'imageio_ffmpeg')) else 1)" >nul 2>nul
if not errorlevel 1 goto check
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 goto pip_failed

:check
if /I "%~1"=="--check" (
    "%VPY%" main.py --check
    pause
    exit /b
)
if /I "%~1"=="--add-shortcuts" goto shortcuts_command
if /I "%~1"=="--remove-shortcuts" goto shortcuts_command
"%VPY%" main.py --check >nul 2>nul
if not errorlevel 1 goto offer_shortcuts
"%VPY%" main.py --check
echo.
echo Something the player needs is missing (see above). If it is VLC: install VLC media player
echo (the normal 64-bit version) from https://www.videolan.org , then start this file again.
choice /C YN /N /M "Open the VLC download page now? Press Y for yes or N for no."
if not errorlevel 2 start "" "https://www.videolan.org/vlc/"
pause
exit /b 1

:offer_shortcuts
rem --- once per set-up: Start menu, desktop and "Open with" ----------------------------------
if exist ".venv\shortcuts-offered.txt" goto start_player
if not "%~1"=="" goto start_player
echo.
echo The player can be added to the Start menu and the desktop (with its owl icon), and to
echo "Open with" for video and audio files. Then you start it like any other program and do
echo not need this file any more. Only your own Windows account is changed.
choice /C YN /N /M "Add Study Media Player to the Start menu, the desktop and Open with? Press Y for yes or N for no."
if errorlevel 2 goto shortcuts_declined
"%VPY%" main.py --add-shortcuts
rem a problem (printed above) stays readable until a key is pressed
if errorlevel 1 pause
goto shortcuts_offered
:shortcuts_declined
echo Nothing was added. You can add it later in the player: Settings, "Start Menu, Desktop and Open With".
:shortcuts_offered
echo This question is asked only once.> ".venv\shortcuts-offered.txt"

:start_player
rem Started without this console window: closing it does not close the player
start "" ".venv\Scripts\pythonw.exe" "%~dp0main.py" %*
exit /b 0

:shortcuts_command
"%VPY%" main.py %1
pause
exit /b

:not_set_up
echo Nothing was installed. Double-click start-windows.bat again to set up the player.
pause
exit /b 1

:venv_failed
echo The .venv folder could not be created. Reinstall Python from python.org, then try again.
pause
exit /b 1

:pip_failed
echo Downloading the packages failed (no internet connection?). Double-click start-windows.bat
echo to try again. If it keeps failing, move this folder to a short path such as C:\StudyMediaPlayer.
pause
exit /b 1
