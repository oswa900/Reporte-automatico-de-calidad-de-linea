"""Exporta los CSV de resultados/ a datos.js para la página (solo agregados)."""
import base64
import csv
import json
import sys
from pathlib import Path

R = sys.argv[1].rstrip('/') + '/'
destino = sys.argv[2]


def rd(f):
    return list(csv.DictReader(open(R + f, encoding='utf-8')))


kpi = rd('kpi_global.csv')[0]
pareto = [{"ruta": r["ruta"], "piezas": int(r["piezas"]), "fallas": int(r["fallas"]), "ppm": round(float(r["ppm"])),
           "pct": round(float(r["pct_fallas"]), 2), "acum": round(float(r["pct_acumulado"]), 2)} for r in rd('pareto_ruta.csv')]
est = [{"e": r["estacion_completa"], "k": int(r["estacion_key"]), "n": int(r["piezas"]), "f": int(r["fallas"]),
        "ppm": round(float(r["ppm"])), "lift": round(float(r["lift"]), 3), "lo": round(float(r["ppm_ic_inf"])),
        "hi": round(float(r["ppm_ic_sup"])), "exc": round(float(r["exceso"]), 1), "s": r["senal"] == "true"}
       for r in rd('estacion_exceso.csv')]
tp = rd('tendencia_semanal.csv')
tl = {r["periodo_key"]: r for r in rd('tendencia_laney.csv')}
sem = []
for r in tp:
    lan = tl[r["periodo_key"]]
    sem.append({"k": int(r["periodo_key"]), "n": int(r["piezas"]), "f": int(r["fallas"]), "ppm": round(float(r["ppm"])),
                "lcs": round(float(r["ppm_lcs"])), "lci": round(float(r["ppm_lci"])),
                "fc": r["fuera_de_control"] == "true", "dl": r["debajo_lci"] == "true",
                "llcs": round(float(lan["ppm_lcs"])), "llci": round(float(lan["ppm_lci"])),
                "lfc": lan["fuera_de_control"] == "true", "ldl": lan["debajo_lci"] == "true"})
sigma_z = round(float(next(iter(tl.values()))["sigma_z"]), 3)
pbar = round(float(tp[0]["ppm_promedio"]))

# PPM semanal por estación, compacto: {clave: [[semana, piezas, fallas], ...]}
es = {}
for r in rd('estacion_semana.csv'):
    es.setdefault(r["estacion_key"], []).append([int(r["periodo_key"]), int(r["piezas"]), int(r["fallas"])])

lead = [{"falla": int(r["falla"]), "n": int(r["piezas"]), "p25": round(float(r["p25"]), 2), "med": round(float(r["mediana"]), 2),
         "p75": round(float(r["p75"]), 2), "p90": round(float(r["p90"]), 2)} for r in rd('lead_time.csv')]
tiempo = [{"e": r["estacion_completa"], "n": int(r["piezas"]), "med": round(float(r["mediana"]), 2), "p90": round(float(r["p90"]), 2),
           "medf": round(float(r["mediana_falla"]), 2) if r["mediana_falla"] else None,
           "medok": round(float(r["mediana_ok"]), 2) if r["mediana_ok"] else None} for r in rd('tiempo_estacion.csv')]

met_all = rd('metricas_ejecucion.csv')
# La última ejecución COMPLETA (los 10 pasos seguidos) hecha con el equipo conectado:
# los tiempos de otras ejecuciones no son comparables (ver README, lecciones de medición).
SECUENCIA = ["ingesta", "ingesta", "ingesta", "transformacion", "transformacion", "transformacion",
             "modelo_staging", "modelo_estrella", "exportar_gold", "validacion"]
met = []
for i in range(len(met_all) - len(SECUENCIA), -1, -1):
    tramo = met_all[i:i + len(SECUENCIA)]
    if [r["paso"] for r in tramo] == SECUENCIA and all(r.get("energia") == "corriente" for r in tramo):
        met = tramo
        break
if not met:
    sys.exit("No hay una ejecución completa con el equipo conectado en metricas_ejecucion.csv")
pasos = [{"paso": r["paso"], "archivo": r["archivo"], "s": float(r["segundos"]), "cpu": float(r["cpu_segundos"]),
          "ram": round(float(r["rss_pico_mb"])), "filas": int(r["filas"])} for r in met]
bench = [{"archivo": r["archivo"], "lectura": r["lectura"], "grupos": r["grupos"], "s": float(r["segundos_ingesta"]),
          "cpu": float(r["cpu_segundos"]), "ram": round(float(r["pico_proceso_mb"])), "rel": float(r["segundos_relectura"]),
          "g": int(r["grupos_parquet"])} for r in rd('benchmark_ingesta.csv')]
reps = [{"cfg": r["config"], "rep": int(r["repeticion"]), "s": float(r["segundos_ingesta"]), "cpu": float(r["cpu_segundos"])}
        for r in rd('benchmark_repeticiones_train_date.csv')]
dq_all = rd('registro_calidad_datos.csv')
ultima = max(r['fecha_ejecucion'] for r in dq_all)
dq = [{"id": r["id_regla"], "cat": r["categoria"], "sev": r["severidad"], "desc": r["descripcion"], "n": int(r["n_revisados"]),
       "a": int(r["n_afectados"]), "res": r["resultado"], "ej": r["ejemplo"]} for r in dq_all if r['fecha_ejecucion'] == ultima]

alertas = [{"k": int(r["semana"]), "sin": int(r["alertas_sin_ajuste"]), "con": int(r["alertas_con_ajuste"]),
            "f": float(r["factor_planta"]), "est": r["estaciones_con_ajuste"]} for r in rd('alertas_estacion_historico.csv')]
ejec = [r for r in rd('ejecuciones_reporte.csv') if r["estado"] == "ok" and not r["s_actualizar"]]
ultima_ejec = ejec[-1] if ejec else None
reporte = None
if ultima_ejec:
    reporte = {"total": float(ultima_ejec["segundos_total"]), "datos": float(ultima_ejec["s_datos"]),
               "excel": float(ultima_ejec["s_excel"]), "dinamica": float(ultima_ejec["s_tabla_dinamica"] or 0),
               "pdf": float(ultima_ejec["s_pdf"]), "semana": int(ultima_ejec["semana"])}
imagen = Path(R).parent / "docs" / "img" / "reporte_semana_042_p1.png"
img_b64 = base64.b64encode(imagen.read_bytes()).decode() if imagen.exists() else ""

d = {"kpi": {"piezas": int(kpi["piezas"]), "fallas": int(kpi["fallas"]), "ppm": round(float(kpi["ppm"])),
             "pct": round(float(kpi["pct_falla"]), 3), "sin_fecha": int(kpi["piezas_sin_fecha"])},
     "ups": 16.79, "pareto": pareto, "estaciones": est, "semanas": sem, "pbar": pbar, "sigma_z": sigma_z,
     "est_semana": es, "lead": lead, "tiempo": tiempo,
     "pasos": pasos, "bench": bench, "reps": reps, "dq": dq, "dq_fecha": ultima,
     "alertas": alertas, "reporte": reporte, "img_reporte": img_b64}
assert len(pasos) == 10, len(pasos)
s = "window.DATOS = " + json.dumps(d, ensure_ascii=False, separators=(',', ':')) + ";"
open(destino, 'w', encoding='utf-8').write(s)
print(len(s), "bytes;", len(es), "estaciones con serie semanal;", len(tiempo), "estaciones con tiempo")
