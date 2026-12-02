# Automatización del reporte semanal

El reporte semanal se genera, se valida y se envía sin intervención. Esta guía
explica el flujo, cómo instalarlo en una PC con Windows y qué hacer si falla.

## Flujo

```mermaid
flowchart LR
    T[Programador de tareas<br/>lunes 07:00] --> S[ejecutar_reporte.ps1]
    S --> A[Actualizar datos<br/>pipeline sin reprocesar<br/>lo que ya existe]
    A --> V{Compuerta de<br/>calidad<br/>35 reglas}
    V -- errores --> X[Alerta<br/>código 2]
    V -- ok --> D[Datos de la semana<br/>KPIs + Laney]
    D --> E[Excel<br/>fórmulas, gráficas,<br/>tabla dinámica]
    D --> P[PDF<br/>2 páginas]
    E --> C[Correo con adjuntos<br/>SMTP o bandeja .eml]
    P --> C
    C --> L[Registro de la ejecución<br/>log + JSONL + CSV]
    D -. cualquier error .-> Y[Alerta<br/>código 1]
```

## Qué produce cada ejecución

| Salida | Ubicación |
|---|---|
| Excel con hojas Resumen, Tendencia, Pareto, Estaciones, Datos y Dinámica | `data/reportes/semana_NNN/` |
| PDF de dos páginas | `data/reportes/semana_NNN/` |
| Correo con los dos adjuntos, o .eml si no hay SMTP | servidor SMTP o `data/reportes/bandeja_salida/` |
| Log detallado, rotativo | `data/logs/reporte.log` |
| Una línea JSON por ejecución | `data/logs/ejecuciones.jsonl` |
| Tiempos por paso | `resultados/ejecuciones_reporte.csv` |
| Resultado de la tarea | `data/logs/tarea_programada.log` |

## Códigos de salida

| Código | Significado | Qué pasa |
|---|---|---|
| 0 | Reporte generado, o no hay semanas nuevas | Nada más |
| 1 | Error en cualquier paso | Se envía una alerta con el error y el final del detalle |
| 2 | La compuerta de calidad encontró errores | No se publica el reporte y se envía una alerta |

El Programador de tareas muestra el código como "Resultado de la última ejecución".

## Instalación en una PC con Windows

1. **Entorno.** Desde la raíz del repositorio:

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   .venv\Scripts\python -m pip install -e ".[excel]"
   ```

2. **Correo.** Opcional. Las variables se guardan para el usuario que ejecuta la
   tarea y nunca en el repositorio:

   ```powershell
   [Environment]::SetEnvironmentVariable("SMTP_HOST", "smtp.office365.com", "User")
   [Environment]::SetEnvironmentVariable("SMTP_PORT", "587", "User")
   [Environment]::SetEnvironmentVariable("SMTP_USER", "<cuenta de servicio>", "User")
   [Environment]::SetEnvironmentVariable("SMTP_PASSWORD", "<contraseña de aplicación>", "User")
   [Environment]::SetEnvironmentVariable("REPORTE_PARA", "<lista separada por comas>", "User")
   [Environment]::SetEnvironmentVariable("ALERTA_PARA", "<responsable del reporte>", "User")
   ```

   Sin estas variables, el reporte y las alertas quedan como .eml en la bandeja
   local. Se pueden abrir con Outlook para revisar exactamente qué se enviaría.

3. **Probar a mano:**

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File automatizacion\ejecutar_reporte.ps1
   ```

4. **Registrar la tarea semanal:**

   ```powershell
   .\automatizacion\registrar_tarea.ps1                 # lunes 07:00
   Start-ScheduledTask -TaskName "Reporte semanal de calidad"
   Get-ScheduledTaskInfo -TaskName "Reporte semanal de calidad" | Select LastRunTime, LastTaskResult
   ```

   Para quitarla: `.\automatizacion\registrar_tarea.ps1 -Quitar`.

## Decisiones de diseño

- **Simulación semanal.** El dataset es histórico. `data/reportes/estado.json`
  guarda la última semana reportada y cada ejecución reporta la siguiente. Con
  `--semana N` se regenera una semana concreta sin mover el estado, así que la
  ejecución es idempotente.
- **Límites de control sin ver el futuro.** Los límites de Laney de la semana N
  usan solo las semanas 1 a N. Una prueba verifica que en la última semana
  coinciden con la vista SQL, que usa toda la historia.
- **Tabla dinámica real por Excel COM.** openpyxl no puede crear tablas
  dinámicas. Excel se abre en una instancia propia e invisible, crea la tabla
  dinámica con un campo calculado de PPM y se cierra. Si Excel no está, el
  reporte sigue sin esa hoja y lo registra en el log.
- **PDF con matplotlib.** No depende de Excel ni de una pantalla, así que funciona
  igual en CI y desde el Programador de tareas.
- **Alerta ante cualquier falla.** Toda excepción termina en una alerta y en un
  código de salida distinto de cero. Si ni la alerta se puede entregar, queda en
  el log como crítica.
- **StartWhenAvailable.** Si la laptop estaba apagada a la hora programada, la
  tarea corre al encenderla en lugar de perder la semana.

## Si algo falla

| Síntoma | Dónde mirar |
|---|---|
| La tarea no corrió | `Get-ScheduledTaskInfo`, `data/logs/tarea_programada.log` |
| Código 1 | `data/logs/reporte.log` y la alerta en la bandeja o el correo |
| Código 2 | `resultados/registro_calidad_datos.csv`: qué regla falló |
| Falta la hoja Dinámica | `data/logs/reporte.log`, advertencia "Reporte sin tabla dinámica" |
| No llega el correo | Variables SMTP; sin ellas, revisar `data/reportes/bandeja_salida` |
