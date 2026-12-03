# Recarga exclusivamente manual — WIP no instalable

Build actual: `f75e3a8a5e59`, copia dirigida desde baseline WIP `212a01e9e9ec`.
No incorpora la recuperación amplia de adquisición. Estado con identidades completas y bloqueos:
`../manual-only-work-status.json`.

## Cerrado en esta continuación

- Contrato DLL/SDK v1 obligatorio en manifiesto, tooling y puente. El puente
  consulta `BL1VRManualOnlyReloadContract()` de la DLL ya cargada. Las mezclas
  antiguo/nuevo se rechazan en ambos sentidos; no se carga otra DLL.
- Pruebas con exports simulados ejercitan el constructor real sin ejecutar la
  DLL del juego. Verificación estática adicional del export y source ID reales
  en la DLL compilada.
- El diagnóstico existente del launcher ahora conserva sus 16 valores de matriz
  e identidad/timestamps, como máximo una muestra cada dos segundos. No repara
  datos inválidos ni mueve body/barrel/doors para inventar un cargador.
- Base izquierda geométrica integrada para el esquema validado, sin pose inicial
  del mando. Una corrección fija pasa replay de 176 entradas nativas; no es prueba
  en visor ni garantiza aún la colocación visual de la granada.
- Lanzacohetes identificado como mag1 por lectura pasiva; su rama móvil
  b_mag+b_handle tiene 269 vértices/376 triángulos en el LOD CPU original.
  La extracción/transporte/restauración de esa rama sigue sin implementar.
- Release x64: 83/83 CTest, 115/115 SDK y 179/179 tooling.

## No resuelto

El contrato **no** demuestra cobertura universal ni funcionamiento físico.
Las otras armas probadas funcionan según el usuario sobre la instalación estable,
no sobre este WIP. Se capturó el launcher colapsado y se identificó mag1; falta
implementar/probar su movimiento físico real. El WIP **no está instalado**.

El inventario offline de `WillowGame.u` conserva 21 funciones por nombre reload,
incluidas rutas de pawn/inventario/controller y entradas de animación/RPC. No es
un call graph decodificado ni una prueba de ejecución. No se añaden hooks con
schemas no soportados ni se bloquean NPCs por coincidencia de nombre.

No se cambian radios/centros del SMG, target de granada, mano derecha, pausa,
cámara, tracking, HUD, perfiles o lanzamiento 3×. La calibración izquierda sí
cambia bajo el esquema validado y requiere comprobar el grip visual de granada.
El asiento del mismo cargador sigue sin
refill; un refill nuevo fallido conserva cargador/fase para reintento manual.
No R, autorrecarga ni animación vanilla como sustituto.

La instalación sigue siendo source `976406665c70` / SDK 0.4.2, comprobada por hash.
El usuario abrió la sesión de lectura PID 2072; el agente no abrió/cerró juego ni runtime. No instalación,
rollback, commit o push. `deployable=false`; el verificador rechaza el WIP.

La observación pasiva posterior no autoriza instalar esta build ni convierte las
pruebas offline de la nueva corrección en un resultado de visor.
