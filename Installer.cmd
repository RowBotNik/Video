@echo off
setlocal
cd /d "%~dp0"
where ffmpeg.exe >nul 2>nul || goto ffmpeg
where ffprobe.exe >nul 2>nul || goto ffmpeg
if not exist ".runtime" mkdir ".runtime"
if exist "venv\Scripts\python.exe" goto dependencies
set "ARCHIVE=.runtime\python-3.12.10.zip"
if exist "%ARCHIVE%" goto verify
echo Telechargement de Python 3.12.10 x64...
curl.exe -fL --retry 3 "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg" -o "%ARCHIVE%.part" || goto fail
move /y "%ARCHIVE%.part" "%ARCHIVE%" >nul || goto fail
:verify
powershell.exe -NoProfile -Command "if ([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($env:ARCHIVE))).Replace('-','') -ne '0EB85C2DFCCCCF1B17352DE4C397F69194035B7D37149EACC16F1147D93DE3B8') { throw 'Archive Python incorrecte' }" || goto fail
if not exist ".runtime\python312" mkdir ".runtime\python312"
tar.exe -xf "%ARCHIVE%" -C ".runtime\python312" || goto fail
".runtime\python312\tools\python.exe" -m venv venv || goto fail
:dependencies
"venv\Scripts\python.exe" -B install_studio.py %* || goto fail
echo Installation terminee. Lance le raccourci REAL Video Enhancer Studio ou Studio.cmd.
exit /b 0
:ffmpeg
echo Installe FFmpeg avec ffprobe puis relance ce fichier dans un nouveau terminal.
echo winget install --id Gyan.FFmpeg -e
:fail
if not defined CI pause
exit /b 1
