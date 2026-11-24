' Sobe o Genius Agenda AI sem nenhuma janela (servidor + ponte, via scripts\supervisor.ps1).
' Dois cliques aqui, ou disparado pela tarefa agendada ao ligar o PC. Para encerrar: parar.bat.
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & root & "\scripts\supervisor.ps1""", 0, False
