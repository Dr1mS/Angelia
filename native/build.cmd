@echo off
rem Builds angelia_keys.dll here. Needs the C++ build tools of Visual Studio.
setlocal
cd /d "%~dp0"
set "find=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
for /f "usebackq delims=" %%i in (`"%find%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vs=%%i"
if not defined vs echo Visual Studio's C++ build tools were not found. & exit /b 1
call "%vs%\VC\Auxiliary\Build\vcvars64.bat" >nul 2>nul || exit /b 1
cl /nologo /O2 /W4 /utf-8 /LD angelia_keys.c user32.lib /link /NOLOGO /NOIMPLIB /NOEXP
set "result=%errorlevel%"
del angelia_keys.obj 2>nul
exit /b %result%
