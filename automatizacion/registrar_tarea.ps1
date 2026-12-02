<#
.SYNOPSIS
  Registra (o quita) la tarea semanal del reporte de calidad en el Programador de tareas.

.DESCRIPTION
  Crea la tarea "Reporte semanal de calidad" que corre ejecutar_reporte.ps1 cada
  semana, en el día y la hora indicados, con el usuario actual.

  Decisiones:
  - StartWhenAvailable: si la laptop estaba apagada a la hora programada, la tarea
    corre en cuanto se encienda, en lugar de saltarse la semana.
  - Sin -RunOnlyIfIdle ni condiciones de batería: el reporte tarda segundos.
  - ExecutionTimeLimit de 1 hora: si algo se cuelga, Windows termina la tarea y queda
    registrada como error, en vez de quedar abierta indefinidamente.
  - RestartCount 2 cada 10 minutos: reintenta ante fallas transitorias (red, SMTP).

.EXAMPLE
  .\automatizacion\registrar_tarea.ps1                         # lunes 07:00
.EXAMPLE
  .\automatizacion\registrar_tarea.ps1 -Dia Friday -Hora 16:30
.EXAMPLE
  .\automatizacion\registrar_tarea.ps1 -Quitar
.EXAMPLE
  Start-ScheduledTask -TaskName "Reporte semanal de calidad"   # probarla ahora
#>
param(
    [ValidateSet('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')]
    [string]$Dia = 'Monday',
    [string]$Hora = '07:00',
    [string]$Nombre = 'Reporte semanal de calidad',
    [switch]$Quitar
)

$ErrorActionPreference = 'Stop'

if ($Quitar) {
    Unregister-ScheduledTask -TaskName $Nombre -Confirm:$false
    Write-Output "Tarea '$Nombre' eliminada."
    return
}

$script = Join-Path $PSScriptRoot 'ejecutar_reporte.ps1'
$raiz = Split-Path -Parent $PSScriptRoot

$accion = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$script`"" `
    -WorkingDirectory $raiz
$disparador = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Dia -At $Hora
$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 10)

Register-ScheduledTask -TaskName $Nombre -Action $accion -Trigger $disparador -Settings $ajustes `
    -Description 'Actualiza datos, valida calidad, genera Excel (tabla dinámica) y PDF, y envía el reporte semanal.' `
    -Force | Out-Null

Write-Output "Tarea '$Nombre' registrada: cada $Dia a las $Hora."
Write-Output "Probarla ahora:   Start-ScheduledTask -TaskName '$Nombre'"
Write-Output "Ver resultado:    Get-ScheduledTaskInfo -TaskName '$Nombre' | Select LastRunTime, LastTaskResult"
