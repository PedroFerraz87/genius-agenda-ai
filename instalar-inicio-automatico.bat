@echo off
rem Faz o Genius Agenda AI subir sozinho, sem janelas, toda vez que voce entrar no Windows.
rem Cria um atalho na pasta Inicializar do usuario (nao precisa de administrador) e ja inicia agora.
rem Para desfazer: apague "Genius Agenda AI.vbs" da pasta que aparece abaixo.
cd /d "%~dp0"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "LAUNCHER=%STARTUP%\Genius Agenda AI.vbs"
> "%LAUNCHER%" echo ' Sobe o Genius Agenda AI sem janelas ao entrar no Windows
>> "%LAUNCHER%" echo CreateObject("WScript.Shell").Run "wscript.exe ""%~dp0iniciar-oculto.vbs""", 0, False
echo Atalho criado em: %LAUNCHER%
wscript.exe "%~dp0iniciar-oculto.vbs"
echo.
echo Assistente iniciado em segundo plano. Logs em logs\supervisor.log, logs\server.log e logs\bridge.log.
echo Para parar: parar.bat. Para subir de novo sem reiniciar o PC: iniciar-oculto.vbs
pause
