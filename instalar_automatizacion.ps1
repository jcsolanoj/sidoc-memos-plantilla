$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BatPath = Join-Path $ProjectDir "ejecutar_sync.bat"
$ListenerPy = Join-Path $ProjectDir "imap_listener.py"
$PythonW = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $PythonW) {
    $PyDir = Split-Path -Parent (Get-Command python.exe).Source
    $PythonW = Join-Path $PyDir "pythonw.exe"
}

# Eliminar tarea diaria anterior si existia
Unregister-ScheduledTask -TaskName "SIDOC_Sync_Diario" -Confirm:$false -ErrorAction SilentlyContinue

# 1. Listener instantaneo por correo (IMAP IDLE sobre etiqueta SIDOC, 10 min tras iniciar sesion)
$ListenerTask = "SIDOC_Mail_Listener"
$ListenerAction = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$ListenerPy`" --log" -WorkingDirectory $ProjectDir
$ListenerTrigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$ListenerTrigger.Delay = "PT10M"
$ListenerSettings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Days 0)

Register-ScheduledTask `
    -TaskName $ListenerTask `
    -Action $ListenerAction `
    -Trigger $ListenerTrigger `
    -Settings $ListenerSettings `
    -Description "Escucha en tiempo real correos no leidos de la etiqueta SIDOC mediante IMAP IDLE (arranca 10 min tras iniciar sesion)." `
    -Force | Out-Null

Write-Host "[OK] Tarea programada '$ListenerTask' creada (IMAP IDLE silencioso, retraso 10 min)." -ForegroundColor Green

# 2. Acceso directo en el Escritorio para ejecucion manual
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$ShortcutPath = Join-Path $DesktopDir "Sincronizar Memos SIDOC.lnk"

$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $BatPath
$Shortcut.Arguments = "--manual"
$Shortcut.WorkingDirectory = $ProjectDir
$Shortcut.Description = "Sincronizar memos nuevos de SIDOC manualmente"
$Shortcut.Save()

Write-Host "[OK] Acceso directo creado en: $ShortcutPath" -ForegroundColor Green
