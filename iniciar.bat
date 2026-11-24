@echo off
rem Sobe o Genius Agenda AI: servidor (IA + Google Agenda) e ponte do WhatsApp.
rem Deixe as duas janelas abertas enquanto quiser que o assistente responda.
cd /d "%~dp0"
if not exist logs mkdir logs

start "Genius - servidor" cmd /k "set PYTHONUNBUFFERED=1 && .venv\Scripts\python -m uvicorn app.main:app --port 8000 >> logs\server.log 2>&1"
start "Genius - WhatsApp" cmd /k "cd bridge && node index.js"

echo.
echo Servidor e ponte do WhatsApp iniciados em janelas separadas.
echo Na primeira vez, escaneie o QR code da janela "Genius - WhatsApp".
echo Converse com o assistente na conversa "Voce" do seu WhatsApp.
echo.
pause
