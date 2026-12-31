# Elimina la Tarea Programada de inicio automatico de NetAdmin.
$ErrorActionPreference = "Stop"
$TaskName = "NetAdmin_Servidor_Local"

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($null -eq $existing) {
    Write-Host "La tarea '$TaskName' no estaba instalada."
    exit 0
}

Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
Write-Host "Tarea programada '$TaskName' eliminada correctamente."
