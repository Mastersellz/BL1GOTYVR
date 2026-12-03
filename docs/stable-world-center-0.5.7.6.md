# 0.5.7.6 / SDK 0.4.3 — centro estable con 6DoF

## Objetivo confirmado

El usuario confirmó que el launcher de `091b6b126add / 0.5.7.5` funciona y eligió
**anclaje estable, manteniendo 6DoF**, no bloquear el desplazamiento de la cabeza.
Esta copia parte de ese baseline; no incorpora otras recuperaciones de armas.

Tras desplegar la 0.5.7.6 (`fb264e408903`), el usuario confirmó **«funciona bien»**.
La aceptación comunicada se registra en `docs/releases/0.5.7.6.json`; no equivale
a una prueba exhaustiva de cada runtime o pérdida de tracking.

## Cambios

- Se elimina el recenter diferido de tres segundos asociado a personaje+arma.
  Estar desarmado, cambiar arma, entrar/salir del vehículo, pausar o cambiar pawn
  no redefine el origen físico. El movimiento del avatar y el giro de joystick
  siguen funcionando como antes.
- Se captura automáticamente el primer centro de gameplay con posición y
  orientación **tracked**, de la sesión XR actual, en el primer ojo del par.
  No se ancla una pose de menú, inferida ni un ticket de una sesión anterior.
- La referencia conserva posición y rumbo horizontal, pero no pitch/roll de la
  cabeza. Mirar hacia abajo al iniciar no inclina permanentemente el horizonte.
  El pitch, roll y desplazamiento reales siguen aplicándose en cada frame.
- El origen se conserva durante la sesión. L3+R3/comando recenter siguen como
  acciones explícitas opcionales, no como requisito ni corrección periódica.
- Un evento `LOCAL` de OpenXR con delta conocido se compensa a su `changeTime`:
  `StableFromNew = StableFromOld * NewInPrevious`. Se retiene historia para
  tickets y poses congeladas. Ojos y controles se convierten al espacio estable;
  las capas de proyección, HUD en mundo, mira y teatro vuelven al LOCAL vigente
  al enviarlas al compositor. Una capa en VIEW no se transforma.
- Ambos ojos comparten un snapshot de origen; ambos grips y el aim derecho
  comparten otro snapshot único al muestrear controles. No se mezclan orígenes
  entre piezas de una misma publicación.
- La referencia compartida se publica bajo lock y deja de dar como válida una
  rotación cero/no capturada. Una sesión XR nueva se inicializa automáticamente
  al recuperar tracking válido, sin reutilizar la referencia anterior.

Especificación contrastada:
https://registry.khronos.org/OpenXR/specs/1.1/man/html/XrEventDataReferenceSpaceChangePending.html

## Preservación y pruebas

`tests/world-center-review.diff` y `.json` fijan una proyección reversible de los
ocho archivos adaptadores sobre el baseline aceptado. Los demás sources nativos
y el SDK se comparan mediante hashes de texto normalizado; las fixtures están
incluidas en `tests/baselines/`, sin carpetas externas. Los tests heredados siguen
comprobando las rutas previas mediante esa proyección: no se cambian sus hashes
simplemente para aceptar cualquier diferencia.

Los nuevos tests incluyen geometría con ejemplo independiente de ejes OpenXR,
centro nivelado, 6DoF sin congelación, eventos antes/en/después de changeTime,
consultas históricas, capas/HUD, entradas inválidas y límites de historia. Otro
ejecutable compila el bloque REAL del viewport y los métodos reales de evento,
conversión y publicación contra fakes; comprueba además publicación concurrente
sin referencia mezclada. Se compilan con MSVC `/W4 /WX`.

## Límites honestos

- Hay confirmación del usuario en visor; las pruebas automatizadas son offline
  y no sustituyen una validación exhaustiva de todas las transiciones.
- No puede eliminar deriva o errores físicos del tracking del visor ni deducir
  un delta que el runtime declare desconocido (`poseValid=false`). En ese caso,
  o si se agota la historia de 128 cambios de origen, se solicita recuperación
  de la sesión en lugar de inventar una transformación o enviar capas erróneas.
  La continuidad física entre sesiones totalmente destruidas no se garantiza.
- No se han medido FPS ni probado cargas, vehículos, pausa y pérdida/reanudación
  de tracking en visor. Esas transiciones forman parte de la validación pendiente.
- El despliegue no abre/cierra juego ni runtime VR, no cambia INI, proxy,
  perfiles, capturas, logs ni contenido del SDK de granadas.
