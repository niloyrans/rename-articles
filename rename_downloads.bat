@echo off
rem Double-click this file to tidy the PDF names in your Downloads folder,
rem or drag and drop any folder onto this .bat file.
rem Keep it in the same folder as rename_articles.py.
set "FOLDER=%USERPROFILE%\Downloads"
if not "%~1"=="" set "FOLDER=%~1"

set "PY="
py -3 --version >nul 2>nul
if %errorlevel%==0 (
    set "PY=py -3"
) else (
    python --version >nul 2>nul
    if %errorlevel%==0 set "PY=python"
)

if "%PY%"=="" (
    echo Python 3 was not found. Please install Python from https://www.python.org/
    pause
    exit /b 1
)

echo.
echo Looking at PDFs in "%FOLDER%" ...
%PY% "%~dp0rename_articles.py" "%FOLDER%"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

echo.
set "GO="
set /p "GO=Rename these files now? (y/n): "
if /i "%GO%"=="y" (
    %PY% "%~dp0rename_articles.py" "%FOLDER%" --apply
) else (
    echo Nothing was changed.
)
echo.
echo To undo the last rename, run:  %PY% "%~dp0rename_articles.py" "%FOLDER%" --undo
pause
