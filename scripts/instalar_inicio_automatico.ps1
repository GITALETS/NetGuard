# Registra una Tarea Programada de usuario para iniciar NetAdmin automaticamente
# al iniciar sesion en Windows, con reintentos ante fallos.
# No modifica Windows Defender, Firewall ni el router domestico.

$ErrorActionPreference = "Stop"
$TaskName = "NetAdmin_Servidor_Local"
$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonCmd = (Get-Command py -ErrorAction SilentlyContinue).Source
if (-not $PythonCmd) {
    $PythonCmd = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $PythonCmd) {
    throw "No se encontro Python instalado en el PATH."
}

$Arguments = "-3.14 `"$ProjectDir\run.py`""
if ($PythonCmd -notmatch "py\.exe$") {
    $Arguments = "`"$ProjectDir\run.py`""
}

$Action = New-ScheduledTaskAction -Execute $PythonCmd -Argument $Arguments -WorkingDirectory $ProjectDir
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 0)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Write-Host "Tarea programada '$TaskName' instalada correctamente para $env:USERNAME."
Write-Host "El servidor iniciara en modo seguro (FLASK_DEBUG=0) al iniciar sesion en Windows."
