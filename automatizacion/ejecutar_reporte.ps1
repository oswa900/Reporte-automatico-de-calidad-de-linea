<#
.SYNOPSIS
  Ejecuta el reporte semanal de calidad. Es lo que llama el Programador de tareas.

.DESCRIPTION
  1. Se ubica en la raíz del repositorio (la tarea arranca en C:\Windows\System32).
  2. Usa el Python del entorno virtual .venv, sin depender del PATH del usuario.
  3. Corre: python -m bosch_calidad.reporte --actualizar
     (pipeline sin reprocesar lo que ya existe + compuerta de calidad + reporte).
  4. Escribe una línea por ejecución en data\logs\tarea_programada.log y devuelve el
     código de salida de Python, que el Programador de tareas muestra como
     "Resultado de la última ejecución" (0 = correcto, 1 = error, 2 = compuerta cerrada).

  El correo se configura con variables de entorno del usuario que ejecuta la tarea
  (SMTP_HOST, SMTP_USER, SMTP_PASSWORD, REPORTE_PARA, ALERTA_PARA). Sin ellas, el
  reporte y las alertas quedan como .eml en data\reportes\bandeja_salida.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File automatizacion\ejecutar_reporte.ps1
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File automatizacion\ejecutar_reporte.ps1 -Semana 42 -SinActualizar
#>
param(
    [int]$Semana = 0,
    [switch]$SinActualizar
)

$ErrorActionPreference = 'Stop'
$raiz = Split-Path -Parent $PSScriptRoot
Set-Location $raiz

$python = Join-Path $raiz '.venv\Scripts\python.exe'
$logDir = Join-Path $raiz 'data\logs'
New-Item -ItemType Directory -Force $logDir | Out-Null
$logTarea = Join-Path $logDir 'tarea_programada.log'

if (-not (Test-Path $python)) {
    "$(Get-Date -Format s) ERROR no existe $python (crear el entorno: python -m venv .venv)" | Out-File $logTarea -Append -Encoding utf8
    exit 1
}

$argumentos = @('-m', 'bosch_calidad.reporte')
if (-not $SinActualizar) { $argumentos += '--actualizar' }
if ($Semana -gt 0) { $argumentos += @('--semana', $Semana) }

$env:PYTHONIOENCODING = 'utf-8'
$inicio = Get-Date
& $python @argumentos
$codigo = $LASTEXITCODE
$segundos = [math]::Round(((Get-Date) - $inicio).TotalSeconds, 1)

"$(Get-Date -Format s) codigo=$codigo segundos=$segundos args=$($argumentos -join ' ')" | Out-File $logTarea -Append -Encoding utf8
exit $codigo
