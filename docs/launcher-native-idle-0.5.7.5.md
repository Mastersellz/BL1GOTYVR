# 0.5.7.5 / SDK 0.4.3 — reparación del launcher

## Reporte y evidencia

El usuario observó que el cargador sobresalía antes de agarrarlo y, al intentar
retirarlo, desaparecía y volvía a la base. El log de `e1c51c9b74c0` registra
capturas LT aceptadas, pero todos los intentos siguientes parten de fase cero.
Se conservó el log en `bl1-launcher-user-regression-20261202` dentro del temporal
aprobado de OpenCode. El juego estaba cerrado durante la reparación.

Dos defectos de código reproducidos offline:

- `ReadMagazinePose(..., false)` exigía igualmente el recibo visual del launcher.
  Un tick nativo que oculta/recalcula la pareja invalida ese recibo y provocaba
  el reset de la secuencia. El test compila los métodos reales de InputHook:
  falla antes y pasa después de respetar la lectura de identidad sin hueso.
- El runtime solo reconocía sus propios bytes si todos los átomos y body aún
  coincidían con el snapshot anterior. Un callback con átomos/body nuevos y la
  pareja propia todavía residente dejaba el transporte bloqueado.

## Cambios

1. En reposo no se materializa `b_mag`/`b_handle`: se conserva la visibilidad
   nativa. La geometría verificada del asiento se puede consultar como contacto,
   pero no emite un recibo físico ni gasta/refill de munición.
2. LT debe confirmar escritura y readback de ambas piezas antes de adquirirlas.
   Un fallo no cambia fase ni recurre a vanilla.
3. Un agarre ya adquirido conserva la prueba de identidad mientras se repinta la
   animación. No se confunde una pérdida momentánea de recibo con soltar la pieza.
4. Solo una pareja idéntica al último write propio y con los mismos bindings puede
   normalizarse desde átomos ocultos actuales o restaurarse al estado nativo.
   La restauración oculta usa la misma transacción/readback/rollback del par,
   pero jamás se acepta como pieza física o asiento confirmado para refill.
5. La referencia debe coincidir en quaternion/posición local con RefSkeleton
   original de mag/handle, idéntico en gestalt y mag1–mag5. Su escala sigue siendo
   la nativa medida; el registro serializado no autoriza inventar escala uno.

Los números de RefSkeleton proceden del paquete original SHA256
`514d7ee0958d60562e412889e15a2f1610abd99ac831149bf2d66750d3e160aa` y del fixture
`tests/launcher-mag1-cpu.txt`. No se cambiaron radios, offsets de contacto, otras
armas, muñeca izquierda ni SDK de granada/pausa/lanzamiento 3×.

## Límites

La captura histórica representa una única pose repetida, que sí coincide con el
RefSkeleton. No demuestra cuál fue la pose exacta del instante que el usuario vio
sobresalir. La reparación evita la escritura no solicitada en reposo; no se afirma
haber medido ni compensado ese desplazamiento visual. Transporte, extracción y
reinserción corregidos siguen pendientes de validación en visor; las pruebas son
offline y no certifican píxeles, FPS ni todos los bypass nativos de recarga.
