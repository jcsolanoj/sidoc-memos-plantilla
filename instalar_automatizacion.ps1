$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BatPath = Join-Path $ProjectDir "ejecutar_sync.bat"
$TaskName = "SIDOC_Sync_Diario"

# 1. Tarea programada al iniciar sesion con 1 hora de retraso
$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$BatPath`"" -WorkingDirectory $ProjectDir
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

Write-Host "[OK] Tarea programada '$TaskName' creada (retraso: 1 hora tras iniciar sesion)." -ForegroundColor Green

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
