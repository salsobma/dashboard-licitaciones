# Actualización del radar

El catálogo SQLite incluye CPV 45 y 71 de la Comunitat Valenciana desde
2025, sin filtro de importe. GitHub Actions sincroniza a las 07:00, 11:00,
15:00 y 19:00 UTC. Los domingos se programa una auditoría histórica aparte.

## Fuentes independientes, una sola base

- Ordinarias y contratos menores tienen descargas y puntos de continuación
  independientes. Si una descarga falla, no se usan páginas parciales ni se
  sobrescribe su fecha publicada. La otra fuente puede actualizarse.
- Cada intento registra en «estado_fuentes» la hora en que se consultó la
  fuente, la fecha que devolvió y la última fecha publicada en el catálogo.
  Con 48 horas o más de retraso la fuente se marca como «atrasada». Una fecha
  anterior a la ya publicada se rechaza; tampoco se sustituye por la hora del
  intento. Las claves de fecha que usa el dashboard siguen existiendo.
- Cuando la fuente responde, se retoma desde su último punto válido, con 48 h
  de solape. Se concilian versiones por identificador y fecha de actualización.
  Si el mismo identificador ya pertenece a la otra fuente, no se sobrescribe.
- Los cambios se aplican y validan sobre una sola SQLite. Solo se publica si
  concilia, mantiene la integridad y no hay duplicados. Si las dos descargas
  fallan, se conserva el catálogo y queda constancia del fallo en GitHub.

La fecha del ZIP mensual o el resultado verde de GitHub no prueban cobertura.
Para un hueco histórico que el feed ya no expone, hay que contrastar el archivo
mensual oficial antes de reimportar. Esta separación no adelanta los datos
si la Plataforma todavía sirve un feed viejo ni incorpora otra fuente.

## Prueba sin publicar

\`python -m unittest -q test_fuentes_independientes test_sincronizacion_auditoria test_municipios_ejecucion test_normalizar_nombres\`
