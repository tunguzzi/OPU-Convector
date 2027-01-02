@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo Missing 64-bit .NET Framework C# compiler.
  exit /b 1
)
set "PY=runtime\python.exe"
set "REFS=/nostdlib+ /noconfig /r:net45\mscorlib.dll,net45\System.dll,net45\System.Core.dll,net45\System.Drawing.dll,net45\System.Windows.Forms.dll"
set "COMMON=/nologo /codepage:65001 /platform:x64 /optimize+ /win32icon:opu.ico /resource:mark.png,mark.png /resource:wide.png,wide.png"
"%PY%" -X utf8 -B bundle.py || exit /b 1
"%CSC%" %COMMON% %REFS% /target:winexe /resource:runtime.gz,runtime.gz /out:OPU-0.95.exe *.cs || exit /b 1
if /i "%~1"=="test" (
  "%PY%" -X utf8 -B -u qa\run.py || exit /b 1
  for %%T in (OrderCheck Screen95 MotionCheck) do (
    "%CSC%" %COMMON% %REFS% /target:exe /main:%%T /out:qa\%%T.exe *.cs qa\%%T.cs || exit /b 1
    qa\%%T.exe || exit /b 1
  )
)
"%PY%" -X utf8 -B package.py || exit /b 1
echo Ready: release\OPU-0.95.zip
