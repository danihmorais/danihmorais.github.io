@echo off
setlocal
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
"%CSC%" /nologo /target:exe /r:System.Runtime.Serialization.dll /out:"%TEMP%\PublicadorEdge.exe" C:\Publicador\Edge.cs
if errorlevel 1 goto falha
"%TEMP%\PublicadorEdge.exe"
if not errorlevel 1 exit /b 0
:falha
echo Falha ao iniciar o Publicador. Confira a configuracao no servidor.
timeout /t 45
