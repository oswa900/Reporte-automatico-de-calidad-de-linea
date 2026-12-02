// =====================================================================
// Power Query (M) para cargar la capa gold desde Parquet.
// En Power BI Desktop: Inicio > Transformar datos > Nuevo origen > Consulta en blanco
// > Editor avanzado, y pegar cada bloque en su propia consulta.
// =====================================================================

// ---------------------------------------------------------------------
// 1) Parámetro CarpetaGold (Inicio > Administrar parámetros > Nuevo)
//    Tipo: Texto. Valor: la ruta completa a la carpeta data\gold del repo.
//    Usar un parámetro permite mover el proyecto o cambiar a datos de
//    prueba sin tocar cada consulta.
// ---------------------------------------------------------------------
"C:\ruta\al\repo\data\gold" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]


// ---------------------------------------------------------------------
// 2) fact_pieza  (una fila por pieza)
// ---------------------------------------------------------------------
let
    Origen = Parquet.Document(File.Contents(CarpetaGold & "\fact_pieza.parquet")),
    // Solo las columnas que usa el reporte: menos memoria y un .pbix más chico.
    Columnas = Table.SelectColumns(Origen,
        {"id_pieza", "falla", "ruta_key", "periodo_key", "lead_time", "n_estaciones"}),
    Tipos = Table.TransformColumnTypes(Columnas, {
        {"id_pieza", Int64.Type}, {"falla", Int64.Type}, {"ruta_key", Int64.Type},
        {"periodo_key", Int64.Type}, {"lead_time", type number}, {"n_estaciones", Int64.Type}})
in
    Tipos


// ---------------------------------------------------------------------
// 3) dim_periodo
// ---------------------------------------------------------------------
let
    Origen = Parquet.Document(File.Contents(CarpetaGold & "\dim_periodo.parquet")),
    Tipos = Table.TransformColumnTypes(Origen, {
        {"periodo_key", Int64.Type}, {"periodo", type text},
        {"t_desde", type number}, {"t_hasta", type number}})
in
    Tipos


// ---------------------------------------------------------------------
// 4) dim_ruta
// ---------------------------------------------------------------------
let
    Origen = Parquet.Document(File.Contents(CarpetaGold & "\dim_ruta.parquet")),
    Tipos = Table.TransformColumnTypes(Origen, {
        {"ruta_key", Int64.Type}, {"ruta", type text}, {"n_lineas", Int64.Type}})
in
    Tipos


// ---------------------------------------------------------------------
// 5) Para las páginas 2 y 3 (fase 5): dim_estacion, dim_linea y
//    agg_estacion_periodo_ruta se cargan igual, cambiando el nombre del archivo.
// ---------------------------------------------------------------------
