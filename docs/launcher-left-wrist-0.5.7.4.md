# 0.5.7.4 / SDK 0.4.3 — candidato experimental

Recuperación del cargador del lanzacohetes desde la geometría nativa de tercera
persona de la misma arma, asset y parte seleccionada. Solo se escriben las
matrices de primera persona de `b_mag` y `b_handle`, juntas y con readback.
La escala medida se conserva; no se modifica `mag_scale` ni LocalAtoms.

La captura, transporte, descarte y reinserción usan esa pareja. La reinserción
requiere recibo vigente antes de cambiar fase o rellenar. Devolver el mismo
cargador no modifica munición; un fallo conserva la interacción para reintentar.
Nunca se solicita R/X, animación vanilla ni autorrecarga como recuperación.

La base anatómica izquierda afecta únicamente el rig validado de 67 huesos.
Los controles y contactos de las demás armas conservan el baseline manual-only;
no se amplían radios ni offsets. Granada, lanzamiento 3×, pausa y HUD conservados
por las comprobaciones de fuente y pruebas offline.

## Límites

Las pruebas usan fixtures capturadas y memoria simulada. No certifican píxeles,
contacto en visor, skinning, FPS ni cobertura de todos los bypass de recarga.
El guard nativo valida `ShouldAutoReloadWhileFiring`; los PRE del SDK protegen
`StartReload` y `BeginReload`. No se declara cobertura universal demostrada.

El despliegue exige juego cerrado, DLL/SDK emparejados, identidades fijadas,
backup y readback de archivos. No abre ni cierra juego/runtime. El informe de
instalación es distinto de una validación funcional en visor.
