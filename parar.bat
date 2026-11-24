@echo off
rem Encerra o Genius Agenda AI: supervisor, servidor e ponte (modo oculto ou janelas do iniciar.bat).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-CimInstance Win32_Process | Where-Object { ($_.CommandLine -match 'supervisor\.ps1') -or ($_.Name -eq 'python.exe' -and $_.CommandLine -match 'uvicorn app\.main:app') -or ($_.Name -eq 'node.exe' -and $_.CommandLine -match 'index\.js') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host ('Encerrado: ' + $_.Name + ' ' + $_.ProcessId) }"
echo Genius Agenda AI parado.
pause
