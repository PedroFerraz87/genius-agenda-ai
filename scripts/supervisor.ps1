# Supervisor do Genius Agenda AI: mantém servidor e ponte rodando sem janelas.
#
# Sobe os dois processos escondidos, com log em logs\, e reinicia o que cair.
# Disparado pela tarefa agendada "Genius Agenda AI" (ver instalar-tarefa.bat)
# ou por iniciar-oculto.vbs. Para encerrar tudo: parar.bat.

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
New-Item -ItemType Directory -Force "$root\logs" | Out-Null
$log = "$root\logs\supervisor.log"

function Log($msg) { Add-Content $log "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" }

# Só um supervisor por vez
$mutex = New-Object System.Threading.Mutex($false, "Global\GeniusAgendaSupervisor")
if (-not $mutex.WaitOne(0)) { Log "Já existe um supervisor rodando; saindo."; exit 0 }

# Encerra instâncias soltas (janelas antigas do iniciar.bat, por exemplo)
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -eq "python.exe" -and $_.CommandLine -match "uvicorn app\.main:app") -or
    ($_.Name -eq "node.exe" -and $_.CommandLine -match "node(\.exe)?\s+index\.js")
} | ForEach-Object {
    try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; Log "Encerrado processo antigo $($_.ProcessId) ($($_.Name))" } catch {}
}

function Start-Servidor {
    Start-Process -FilePath "cmd.exe" -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -ArgumentList "/c", "set PYTHONUNBUFFERED=1 && .venv\Scripts\python -m uvicorn app.main:app --port 8000 >> logs\server.log 2>&1"
}

function Start-Ponte {
    Start-Process -FilePath "cmd.exe" -WorkingDirectory "$root\bridge" -WindowStyle Hidden -PassThru `
        -ArgumentList "/c", "node index.js >> ..\logs\bridge.log 2>&1"
}

Log "Supervisor iniciado em $root"
$servidor = Start-Servidor; Log "Servidor iniciado (pid $($servidor.Id))"
$ponte = Start-Ponte;       Log "Ponte iniciada (pid $($ponte.Id))"
$quedasPonte = 0

while ($true) {
    Start-Sleep -Seconds 15
    if ($servidor.HasExited) {
        Log "Servidor caiu (código $($servidor.ExitCode)); reiniciando em 10 s"
        Start-Sleep -Seconds 10
        $servidor = Start-Servidor; Log "Servidor reiniciado (pid $($servidor.Id))"
    }
    if ($ponte.HasExited) {
        $quedasPonte++
        # Ponte saindo logo após subir costuma ser sessão encerrada no celular:
        # precisa escanear o QR de novo (rode iniciar.bat uma vez). Espera mais para não inundar o log.
        $espera = if ($quedasPonte -ge 3) { 300 } else { 10 }
        Log "Ponte caiu (código $($ponte.ExitCode), queda $quedasPonte); reiniciando em $espera s"
        Start-Sleep -Seconds $espera
        $ponte = Start-Ponte; Log "Ponte reiniciada (pid $($ponte.Id))"
    } elseif ($quedasPonte -gt 0 -and ((Get-Date) - $ponte.StartTime).TotalMinutes -gt 10) {
        $quedasPonte = 0  # estável há 10 min: zera o contador
    }
}
