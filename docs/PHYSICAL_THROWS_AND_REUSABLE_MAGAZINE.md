# Granadas lanzables y reinserción del mismo cargador — candidata

Base: `21a1355e19cb`, confirmada por el usuario con «funciona bien».
Fuentes preservadas en `../ultimo LT y granadas/`. Trabajo nuevo únicamente
en `../ultimo LT granadas lanzables/`; no se modifica la instalación durante
esta preparación. No se inicia ni cierra el juego o el runtime VR.

## Cargador

`InputHook::UpdateShotgunReloadSequence` distingue `seatMag(false)` para el
original y `seatMag(true)` para uno nuevo de la bolsa. Soltar LT cerca vuelve
a asentar el original sin tocar balas/reserva ni enviar recarga vanilla.
Lejos se mantiene el drop. El nuevo mantiene refill/fallback previos.
Se conservan 7,5 cm de contacto, 9,5 cm de hover y los 35 cm de inserción
existentes. No se cambia el anclaje/calibración aceptados en esta tarea.

Hash normalizado revisado del secuenciador:
`273867b9450516ed266ff7a886fab83781a4cedfe48d08d1abd5af6e24e048de`.
La política de liberación tiene tests numéricos y contratos de ambas ramas.
No se convierte un cargador vacío en lleno al devolverlo.

## Granada

Se conserva la adquisición, copia visible y cálculo nativo de gesto/velocidad.
El launcher SDK nuevo se ejecuta solo en PlayerTick local, tras un Release
con preview correspondiente. No crea granadas al cogerlas ni desde input/Present.

1. Revalida identidad, autoridad local, pausa de mundo/menú, definición equipada,
   disponibilidad y APIs/estructuras reflejadas. Excluye vehículos, Bloodwing y
   clases con destrucción sobrescrita no inspeccionada.
2. Obtiene el nivel con los helpers nativos: GetPlayerProjectileLevel(PC) para
   la definición MODGranted, o StandardGrenadeLevel mediante
   EvaluateInitializationData(ContextSource=PC) para la otra rama.
3. Retira el token antes de cualquier efecto irreversible y desconecta la copia.
4. UN Spawn con clase de la definición, owner=PC, contexto GetSpawnInstigator(),
   tag único, SpawnLocation=mano y colisión normal. No Spawn nativo desde cámara
   seguido de SetLocation: esa ruta falló en noviembre y no se recupera.
5. Verifica clase/owner/instigador/tag/origen, ejecuta InitializeFromDefinition
   e InitWithVelocity, verifica definición y velocidad pública (OUT inicializado).
6. Revalida estado y que el paquete Release no haya sido cancelado/reemplazado;
   llama UNA vez a ConsumeProjectileResource. No altera contadores de recursos,
   no hace refund/refill manual y no toca LastProjectileDefinition.

Errores previos al consumo destruyen únicamente el actor propio sin confirmar
el lanzamiento. Si falla su limpieza se bloquea el backend. Tras entrar a consumo,
un error es ambiguo: conserva el actor, bloquea más intentos y nunca duplica/reembolsa.
Los errores incluyen origen/velocidad observados para no repetir pruebas a ciegas.

## Evidencia disponible y límites

REA rechazó `WillowGame.u` como formato no soportado; no se inventa evidencia
de un proveedor Unreal inexistente. Se reutilizó el lector UE3 acotado offline:

- Engine.u SHA256 `2b2a276745e636d1f69a0ae887f64c5de8c522b1805a2c9be7e4b9ab91292b35`.
- WillowGame.u SHA256 `7ea5f5e397bfa67fa6e4d42544744c649da1b62f987fe680e57d57b7f45f3204`.
- Informe `%TEMP%/opencode/bl1-grenade-launch-api-20261128-v2.json`, SHA256
  `9336383771788f3b17746347f57c72c290456145aba4c47796dadcd3655781f5`.
- Script `%TEMP%/opencode/inspect-bl1-grenade-launch-api-20261128.py`.
- Esquemas serializados, bytes y referencias candidatas, NO ejecución ni ABI
  runtime inferida. Los números del descriptor no se usan como offsets en juego;
  el launcher exige reflexión de cada firma/tipo antes de crear el actor.
- La revisión del Destroyed base encuentra cleanup, no una llamada directa a
  Explode; no autoriza variantes con override de destrucción desconocido.

Pruebas de SDK simulan aparición en mano, dirección/velocidad, nivel, varios
lanzamientos, duplicados, pausa/identidades, falta de recurso, firmas ausentes,
colisión/origen ajustado, fallo de inicialización/velocidad/cleanup y commit ambiguo.
Los tests del backend anterior ahora comprueban además rechazo seguro de una
API de lanzamiento incompleta, no que toda esta variante sea solo cosmética.

`AcceptedInteractionsPipeline.cmake` fija 80 archivos nativos y todo InputHook
fuera del secuenciador frente a la base aceptada; también fija bolsas/gesto.
Conserva explícitamente el código que estabilizó manos y movimiento. No demuestra
por sí solo la estabilidad de píxeles ni rendimiento de la nueva ejecución SDK.

**Pendiente en motor:** compatibilidad de las APIs en esta sesión, colisión real,
trayectoria/física, daño/fusible/efectos/modificadores, contador de granadas,
eventos de misión y replicación. Solo autoridad local; clientes remotos excluidos.
No se presenta una simulación o build como prueba visual o lanzamiento confirmado.
