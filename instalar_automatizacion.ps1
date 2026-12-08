$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BatPath = Join-Path $ProjectDir "ejecutar_sync.bat"
$SyncPy = Join-Path $ProjectDir "descargar_memos.py"
$ListenerPy = Join-Path $ProjectDir "imap_listener.py"
$PythonW = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $PythonW) {
    $PyDir = Split-Path -Parent (Get-Command python.exe).Source
    $PythonW = Join-Path $PyDir "pythonw.exe"
}
$TaskName = "SIDOC_Sync_Diario"

# 1. Tarea programada al iniciar sesion con 1 hora de retraso (sin ventana negra)
$Action = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$SyncPy`" --dias 7 --sync --minimized --log" -WorkingDirectory $ProjectDir
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Trigger.Delay = "PT1H"

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RunOnlyIfNetworkAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 20)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Sincroniza memos nuevos de SIDOC hacia Google Drive y Firestore 1 hora despues de iniciar sesion." `
    -Force | Out-Null

Write-Host "[OK] Tarea programada '$TaskName' creada (silenciosa, retraso 1h tras iniciar sesion)." -ForegroundColor Green

# 1b. Listener instantaneo por correo (IMAP IDLE sobre etiqueta SIDOC, sin ventana negra)
$ListenerTask = "SIDOC_Mail_Listener"
$ListenerAction = New-ScheduledTaskAction -Execute $PythonW -Argument "`"$ListenerPy`" --log" -WorkingDirectory $ProjectDir
$ListenerTrigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$ListenerTrigger.Delay = "PT2M"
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
    -Description "Escucha en tiempo real correos no leidos de la etiqueta SIDOC mediante IMAP IDLE." `
    -Force | Out-Null

Write-Host "[OK] Tarea programada '$ListenerTask' creada (IMAP IDLE al iniciar sesion)." -ForegroundColor Green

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
