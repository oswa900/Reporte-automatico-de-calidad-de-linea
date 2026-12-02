# Reglas de uso del dataset

Dataset: [Bosch Production Line Performance](https://www.kaggle.com/competitions/bosch-production-line-performance),
competencia de Kaggle organizada por Bosch en 2016.

## Lo verificado

Datos obtenidos de la API oficial de Kaggle con la cuenta del autor, el 2 de
diciembre de 2026:

| Dato | Valor |
|---|---|
| Organizador | Bosch |
| Categoría | Featured, con premio de 30,000 USD |
| Periodo | 17 de agosto a 11 de noviembre de 2016 |
| Licencia de los datos | "Subject to Competition Rules" |
| Reglas aceptadas por el autor | Sí (`user_has_entered = True`) |
| Equipos participantes | 1,370 |

- **No es una licencia abierta.** Los datos no son CC0 ni CC-BY: su uso lo rigen
  las reglas de la competencia.
- **El acceso exige aceptar las reglas.** Sin aceptarlas, la API rechaza la
  descarga con un error 403. Así ocurrió antes de aceptarlas.
- **El texto de las reglas no se reproduce aquí.** Kaggle solo lo muestra a
  usuarios con sesión iniciada y no lo expone por su API. Se puede leer en
  la pestaña Rules de la competencia.

## Cómo cumple el repositorio

El criterio es el más conservador: tratar los datos como **no redistribuibles**.

- **Sin datos en Git.** `.gitignore` excluye `data/`, `*.csv` (salvo los
  resultados agregados), `*.zip`, `*.parquet`, `*.duckdb` y `*.pbix`.
- **Descarga individual.** Cada persona descarga los datos con su propia cuenta,
  después de aceptar las reglas (`python -m bosch_calidad.pipeline descargar`).
- **Solo resultados agregados.** `resultados/` contiene totales, tasas por ruta,
  estación y semana, métricas de rendimiento y el registro de validación. No
  incluye filas de piezas ni identificadores de piezas individuales: el registro
  público de calidad de datos omite los ejemplos con Id de pieza, que solo quedan
  en el warehouse local.
- **CI sin datos reales.** GitHub Actions usa datos sintéticos generados por el
  propio código.
- **Sin afiliación.** El proyecto es independiente y no usa marcas ni logotipos
  de Bosch.

## Precedente público

Sirve como contexto, no como permiso. Hay repositorios públicos y artículos
académicos que publican código y análisis de esta competencia sin incluir los
datos:

- **Repositorios de código:**
  [liamculligan/bosch-production-line-performance](https://github.com/liamculligan/bosch-production-line-performance),
  [pm831/bosch-production-line-failure-rate-modeling](https://github.com/pm831/bosch-production-line-failure-rate-modeling)
  y [waringc/Kaggle-Bosch-Competition](https://github.com/waringc/Kaggle-Bosch-Competition).
- **Artículos académicos:** Mangal y Kumar,
  [arXiv:1701.00705](https://arxiv.org/abs/1701.00705), y Pavlyshenko,
  [arXiv:1612.05740](https://arxiv.org/pdf/1612.05740).

## Qué decir en la entrevista

"Trabajo con el dataset público que Bosch liberó en Kaggle, bajo las reglas de
esa competencia, que acepté con mi cuenta. Por eso el repositorio tiene el código
y los resultados agregados, pero no los datos."
