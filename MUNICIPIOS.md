# Municipio de ejecución
La sincronización usa la ubicación explícita del XML antes de aplicar
inferencias. Los códigos postales de sede no se usan como códigos de
ejecución. Si no hay municipio explícito, puede usarse un código postal
unívoco de ejecución o un lugar inequívoco en el objeto del expediente,
normalizado con el catálogo INE. Para ayuntamientos se permite una inferencia de confianza baja solo si falta el municipio y no hay evidencia contradictoria. Para aplicar solo esa segunda tanda al histórico, use la opción `--solo-inferidos` sobre una copia.
No se infiere la sede de un organismo supramunicipal. Los ámbitos
múltiples o los conflictos quedan identificados; no se crea una tabla
de lotes ni se altera la selección por CPV, importe o fecha.

El robot lee el XML de la Plataforma; no descarga ni analiza los pliegos
en esta versión. Los registros históricos no conservan siempre el XML
original: la simulación no borra municipios ni reemplaza automáticamente
los marcados como oficiales. No confundir un candidato histórico con una
ubicación validada contra el documento original.

## Simulación en una copia
La herramienta exige un destino nuevo, nunca escribe en el origen y
no publica ningún fichero. Por defecto excluye las inferencias de
confianza baja basadas solo en el ayuntamiento; para medirlas por
separado existe la opción `--incluir-inferidos`.

    python prueba_municipios_historico.py --origen licitaciones.db --copia licitaciones_municipios_prueba.db
    python -m unittest -q test_municipios_ejecucion test_sincronizacion_auditoria
