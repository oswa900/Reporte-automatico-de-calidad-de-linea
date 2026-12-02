"""Genera la página de resultados a partir de resultados/ y la plantilla.

    python web/construir.py

Salidas en web/dist/:
    calidad-linea.html  fragmento (sin <html>/<head>), el formato que publica Claude Artifacts
    index.html          documento HTML completo, el que publica GitHub Pages

La página solo contiene resultados agregados (los mismos CSV de resultados/).
"""
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "web"
DIST = WEB / "dist"

CABECERA = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="description" content="Resultados reales de un pipeline de calidad sobre el dataset público de producción de Bosch en Kaggle: PPM, Pareto, carta p' de Laney, alerta temprana y reporte automático.">
<style>html{color-scheme:light dark}:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}body{margin:0}img{max-width:100%}[hidden]{display:none!important}</style>
</head>
<body>
"""


def main() -> int:
    DIST.mkdir(exist_ok=True)
    datos = DIST / "datos.js"
    subprocess.run([sys.executable, str(WEB / "exportar_datos.py"), str(RAIZ / "resultados"), str(datos)], check=True)
    plantilla = (WEB / "plantilla.html").read_text(encoding="utf-8")
    pagina = plantilla.replace("/*__DATOS__*/", datos.read_text(encoding="utf-8"))
    fragmento = DIST / "calidad-linea.html"
    fragmento.write_text(pagina, encoding="utf-8")
    completo = DIST / "index.html"
    completo.write_text(CABECERA + pagina + "\n</body>\n</html>\n", encoding="utf-8")
    print(f"[web] {fragmento} ({len(pagina):,} bytes) y {completo.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
