"""Genera web/dist/calidad-linea.html a partir de resultados/ y la plantilla.

    python web/construir.py

La página solo contiene resultados agregados (los mismos CSV de resultados/).
"""
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "web"
DIST = WEB / "dist"


def main() -> int:
    DIST.mkdir(exist_ok=True)
    datos = DIST / "datos.js"
    subprocess.run([sys.executable, str(WEB / "exportar_datos.py"), str(RAIZ / "resultados"), str(datos)], check=True)
    plantilla = (WEB / "plantilla.html").read_text(encoding="utf-8")
    pagina = plantilla.replace("/*__DATOS__*/", datos.read_text(encoding="utf-8"))
    salida = DIST / "calidad-linea.html"
    salida.write_text(pagina, encoding="utf-8")
    print(f"[web] {salida} ({len(pagina):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
