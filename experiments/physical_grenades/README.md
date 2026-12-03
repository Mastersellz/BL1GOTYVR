# SDK 0.4.3 EN DESARROLLO — no instalar ni mezclar con DLL antigua

La recarga debe ser exclusivamente manual. Se conservan el lanzamiento 3×,
la pose y la capa de profundidad de la granada de 0.4.2. Solo cambia el guard
de recarga: ya no permite vanilla por desactivar/cuarentenar granadas, pausar
o fallar el puente para una entrada local verificada. Si falla el reporting,
esa entrada sigue bloqueada. No se bloquean actores ajenos sin identidad local.

Requiere la política nativa manual-only emparejada, no la DLL instalada antigua.
El puente exige `BL1VRManualOnlyReloadContract() == 1` antes de conectar los demás
exports. El paquete declara `native_manual_only_reload_contract=1`; el verificador
rechaza mezclas con DLL/SDK antiguos en ambos sentidos, antes de crear backups o
reemplazar archivos. El contrato versiona la política, no certifica cobertura ni
funcionamiento físico. Los paquetes históricos siguen siendo verificables para
identificar los backups y preparar una actualización fijada por hash.
No se empaqueta como candidata de despliegue: falta resolver/validar recarga
física del resto de armas y comprobar cobertura de entradas forzadas del motor.
El contrato de emparejamiento ya se exige en el tooling y en el puente. Un fallo de
registro de hooks se informa como cobertura INCOMPLETA, nunca como una solución
vanilla. No afirmar que bloquear esas entradas haga funcionar el gesto manual.

## Histórico de profundidad 0.4.2 conservado

Revisión solo SDK sobre DLL de anclaje `976406665c70`, geometría ABI 2.
El usuario confirma colocación correcta, pero ve la palma a través del modelo
al girar. Los logs de 0.4.1 muestran preview en World (1), manos en Foreground (2).
Esto respalda una explicación de prioridad de dibujado, no prueba transparencia
de materiales ni el estado efectivo de profundidad del GPU.

La nueva copia cosmética recibe, antes de adjuntarse, la capa observada en
`pawn.Arms`: World o Foreground resueltos por el enum reflejado nativo, sin
suponer constantes numéricas. Exige Arms esqueléticos, con malla, adjuntos al
mismo pawn como Owner y Outer, y el mismo enum de profundidad. Si falta esa
validación conserva World y registra `depthSource=world-fallback:<motivo>`;
si coincide, `depthSource=local-arms:<componente>:SDPG_Foreground` (o World).
La selección se repite al crear cada preview, no continuamente durante el agarre.

No se modifican brazos, pawn, material/transparencia, plantillas, escala,
posición/orientación, dedos o proyectil real. Solo se cambia la capa del
componente cosmético propio mientras se sostiene. Mantiene la puerta estéreo
existente: no se crea ni reconfigura entre ojos. La oclusión visual debe
comprobarse en ambos ojos; compartir capa no demuestra contacto correcto.

El SDK de lanzamiento 3× y el observador de pausa son byte-idénticos a 0.4.1.
No reemplazar la DLL actual para esta revisión solo SDK; instalar paquete y
manifiesto juntos únicamente con autorización, juego cerrado y backup verificable.

## Anclaje local 0.4.1 conservado

Revisión posterior a contacto 0.4.0, que el usuario probó y confirmó que aún
atraviesa la palma incluso tras mantener quieta la mano durante 1–2 segundos.
No se trata el resultado `applied=1` como prueba visual de agarre correcto.

La DLL conserva el desplazamiento resuelto en coordenadas locales del target
izquierdo para transportarlo cuando la paleta del nuevo par aún no coincide.
Solo perfil Bettie validado, mismo token/identidad/rig/escala y hasta 500 ms desde
el último ajuste aceptado. Un ajuste fallido o reset invalida el anclaje. Sin
datos frescos conserva fallback. No cambia orientación, escala ni cierre.

`[GripPoseNative]` separa target, caché y centro publicado; indica la ruta
`current-palette`, `transported-local`, `palm-only` o `baseline`, edad y cierre
de la caché. Máximo 40 muestras/token, cada segundo o transición tras 250 ms.
`[GripPoseSDK]` observa LocalToWorld ANTES de setters, separando centro solicitado,
pose anterior solicitada y centro observado; incluye timestamps y Arms/DPG si
la reflexión lo permite. Máximo 40 muestras/token a intervalos de 250 ms. Un
fallo de observación no cancela el agarre. No añade hooks ni escrituras entre ojos.
Estos datos no son píxeles ni garantizan correspondencia de render en ambos ojos.

DLL y SDK deben prepararse/instalarse emparejados. La geometría sigue ABI 2;
SDK 0.4.1 no introduce otra ABI ni autoriza instalar sobre una DLL antigua.

## Contacto Bettie 0.4.0 conservado

Revisión experimental para `Mesh_BouncingBettyGrenade`: perfil derivado de los
770 vértices / 764 triángulos del paquete original fijado por SHA256. Requiere
identidad de asset, Outer/Name del BodySetup, hash exacto de sus ocho vértices de
colisión y coincidencia del centro observado. No se aplican estas dimensiones a
otras granadas ni se reduce la escala del modelo. Sin validación se conserva el
fallback conservador, no se fuerza un agarre.

El perfil centra la malla usando su centro de render medido, no el centro de la
envolvente de colisión. La diferencia aquí es inferior a 0,5 UU, derivada del
asset, no un offset visual ajustado a la captura. La orientación se conserva.
La forma ya no incluye todo el aire de la envolvente de colisión más grande.

Solo con ese perfil verificado la DLL puede recuperar una cadena de dedo abierta
desde sus propios segmentos y plano de palma antes de cerrar. Lo hace con FK
conectada y límites por articulación; mantiene bases, longitudes y lado de palma
medido ANTES de abrir. No amplía el límite de desplazamiento de 12 cm ni el de
alcance de 28 cm. Puede abrir dedos inmediatamente si su pose nativa ya intersecta
el volumen. `neutralMask` identifica qué cadenas necesitaron esta recuperación.

**Puente de geometría ABI 2**, aún 64 bytes: kind 0 inválido, 1 conservador,
2 perfil de render verificado. DLL y SDK anteriores no son intercambiables con
esta revisión. El instalador rechaza versiones diferentes antes de reemplazar.
Comandos de 96 bytes y fase estéreo de 32 bytes permanecen ABI 1.

Los replays de dos poses reales reproducen el rechazo anterior, comprueban que
solo estrechar Bounds no basta, y prueban el nuevo camino bajo giros completos.
**No acreditan contacto de piel/triángulos ni identidad del vertex buffer vivo**.
La ruta real de reflexión del BodySetup/perfil se confirmó con SDK 0.4.0, pero
su resultado visual fue insuficiente. El nuevo transporte necesita otra prueba
en visor. No afirmar todavía que esté corregido.

## Ruta de medición conservadora 0.3.1 preservada

Requiere **DLL y SDK emparejados**, `nativeGrenadeGripGeometryAbi=2` además de las
ABI anteriores. No instalar
este SDK sobre una DLL 0.3.x ni sobre la DLL estable de alcance 0.2.1.
El SDK observa Bounds y LocalToWorld de su copia **antes de los setters**, sin
girar el componente para medir. Recupera un volumen local conservador resolviendo
`extent_world = abs(rotation_observada) * extent_local_escalado`, comprueba matriz,
escala, centro y dos observaciones consistentes. Los ángulos singulares o mal
condicionados se rechazan; no se inventan dimensiones. Una vez confirmado, el
volumen se conserva para el mismo asset/escala/token aunque cambie la orientación.
Si falta reflexión compatible o la geometría no es verificable, conserva el modelo
visible y no publica forma válida. Solo StaticMesh; no inferir Bounds animados.
Publica solo números con identidad/token; no modifica plantilla, escala, máscaras
de visibilidad ni colisión. La colocación/centrado visibles anteriores no cambian.

La DLL añade motivos de rechazo con dedo/articulación, valor y límite; registra
transiciones con frecuencia acotada y repite fallos persistentes cada dos segundos.
En el primer ajuste por token registra la entrada relativa a muñeca para replay
offline. El log indica resultado **después** del commit de la paleta. Se conservan
los límites de traslación y el cierre posterior; la recuperación neutral descrita
arriba es nueva y exclusiva del perfil verificado.

La DLL intenta un cierre conectado de los cinco dedos izquierdos contra un
volumen orientado aproximado y una traslación relativa a la muñeca para separar
ese volumen de la palma. Conserva la orientación de la granada y la solución del
brazo. Solo actúa con preview confirmado, datos frescos y el rig 67 conocido;
si el ajuste no es válido conserva el agarre anterior. La pose entra en la caché
estéreo existente y no se acumula en cada replay. Soltar/cancelar restaura la
ruta normal en el siguiente par.

**Bounds no equivale a superficie de malla.** Ni las capturas ni las pruebas
simuladas prueban contacto real, ausencia de huecos, visibilidad o comodidad.
Esta candidata requiere comprobación manual en visor antes de aceptarse.

## Lanzamiento conservado (alcance 0.2.1)

Esta revisión aplica **3× a la velocidad medida**, conservando dirección y
proporción entre lanzamientos suaves/fuertes. Límite de seguridad: 4000 UU/s.
Solo eleva MaxSpeed en el proyectil propio recién creado si su límite positivo
es menor que el impulso solicitado. No cambia plantillas, otras granadas,
gravedad, daño, fusible, gesto, tracking, recargas, INI ni perfiles.
El log registra velocidad medida/aplicada y límites antes/después.
La base de alcance fue confirmada por el usuario; esta candidata completa aún necesita prueba visual. No se promete una distancia
fija, que depende también del ángulo, altura, colisión y comportamiento de la granada.

Esta variante implementa lanzamiento real. Requiere la DLL emparejada con
`nativeGrenadeMotionReleaseAbi=1`, además de pausa/fase estéreo/launcher ABI 1.
No instalar sobre la DLL estable sin su manifiesto y backup. **Implementación
simulada/offline; trayectoria, daño y consumo reales todavía sin validar en juego.**

## Uso actual

1. Izquierda a cadera derecha; aprieta y mantén LT para coger la copia visible.
2. Mueve la mano y suelta LT fuera de la bolsa para lanzar con esa velocidad.
3. Soltar quieto/lento, pérdida de tracking o devolver a la bolsa cancela sin
   crear proyectil ni consumir recurso. Se conservan los umbrales ya aceptados.

`sdk_grenade_launch.py` comprueba reflexión, autoridad, pausa, identidad, tipo
equipado y disponibilidad al soltar. Llama una sola vez a Spawn con la posición
de la mano **antes de crear el actor**, tag único y colisión normal. Conserva
definición/clase y nivel nativos, InitializeFromDefinition e InitWithVelocity;
comprueba origen y GetVelocity antes de ConsumeProjectileResource. No teleporta
una granada creada frente a la cámara, no usa ThrowGrenade/animación ni G/RB.

Una falla anterior al consumo intenta destruir solo el actor propio identificado
por tag/owner/instigador, nunca enumera proyectiles. Un error ambiguo durante el
consumo bloquea más lanzamientos, conserva el actor y no reintenta ni devuelve
munición artificialmente. Subclases con Destroyed distinto del base inspeccionado
se rechazan antes de crear. Variantes no compatibles pueden rechazarse sin gastar;
no se garantiza aún soporte de todos los modificadores/eventos o cooperativo.

Solo anfitrión/jugador local autoritativo. HUD, pausa, tracking, recargas y
calendario estéreo de la base aceptada se conservan; el cambio de dedos/posición
descrito arriba es experimental y exclusivo de la granada sostenida.

## Histórico: versión cosmética anterior (no describe el modo actual)

Lo siguiente documenta la versión 0.1.0 preservada en `ultimo LT y granadas`;
sus referencias a lanzamiento deshabilitado NO corresponden a esta candidata.

Requiere la DLL principal con el puente de granadas ABI 1. No carga DLLs ni
inicia/cierra el juego o SteamVR. Al importar registra PlayerTick, el mod, los
hooks de recarga y el observador de menú descritos abajo;
no crea componentes hasta un gesto explícito y NUNCA crea proyectiles reales.

Para la corrección de parpadeo AER también requiere la fase estéreo nativa ABI 1
(`BL1VRGrenadeRenderPhase`, 32 bytes). El calendario publica par/ojo sin llamar
al motor. El SDK actualiza pose y ciclo cosmético una sola vez antes del ojo
izquierdo, no entre ese pase y el derecho. Agarrar/soltar durante el pase derecho
se atiende en el siguiente izquierdo; pérdida de identidad/errores siguen
limpiando de inmediato por seguridad. Sin AER/reset se usa el camino normal.
Una pose idéntica no vuelve a ejecutar SetTranslation/SetRotation, evitando
marcar innecesariamente el componente para actualización de render. Esto asegura
coherencia de estado CPU por par, NO demuestra todavía eliminación del parpadeo
ni descarta otra causa de culling/oclusión en el motor.

## Bloqueo adicional de recarga del lanzacohetes

Requiere ABI nativa `nativeLauncherReloadGuardAbi=1` (heartbeat + consulta de
datos). Registra PRE oficiales de `WillowGame.WillowWeapon:StartReload` y
`BeginReload`, con firma reflejada `FireModeNum:ByteProperty`, sin llamar esas
funciones ni registrar RPCs. Solo bloquea el arma equipada del jugador local
autoritativo no pausado cuando la DLL confirma modo manual, familia lanzacohetes,
hueso válido, identidad y heartbeat fresco de esa arma (máximo 1 s).
Sin ambos hooks o tras un error se conserva la ruta vanilla; no afecta otras
familias. El fallback por fallo de relleno directo tras insertar queda abierto
250 ms para respetar el pulso de recarga existente de 140 ms. Deshabilitar este
módulo también retira disponibilidad del bloqueo del lanzacohetes.
No prueba cobertura de toda ruta de recarga del motor, geometría ni píxeles de
`b_mag`; no se ha verificado en visor. La zona de contacto original de 7,5 cm y
el hover de 9,5 cm siguen sin cambiar para preservar la secuencia aceptada.

## Menú de pausa (corrección independiente, 2026-11-24)

El mismo paquete carga `sdk_pause_menu.py`, un observador de lectura independiente
del modo/granadas/munición/arma. Requiere `nativePauseMenuStateAbi=1`; nunca usar
este paquete nuevo con una DLL anterior. Consulta la función pública reflejada
`WillowPlayerController.IsPauseMenuPlaying()` desde PlayerTick local y los POST
oficiales `WillowGFxMenuPause.Start/OnTick/OnClose`. Firmas y `wpOwner` se validan;
no interpreta pulsar ESC como prueba de menú ni invoca Start, Close o SetPause.
OnTick mantiene el estado aunque el mundo esté pausado; OnClose vuelve a consultar
el getter, sin forzar una salida antes de que la UI haya terminado de cerrarse.

La DLL acepta solo estado fresco (máximo 1 s) del controller/pawn local vigente y
lo combina con la pausa del mundo. La ruta permite detectar el menú sin depender
de `WorldInfo.Pauser`, que en la sesión registrada seguía en None y mantenía la
cámara de juego. No cambia la pose cosmética ni habilita lanzar granadas. Si el observador
falla, se retira la señal y permanece el fallback de pausa de mundo; no se fuerza
pausa del juego. Hooks/lectura simulados y ABI pasan pruebas, **aún no verificado
en visor**. Nuevos logs `[PauseMenu] Movie state` y `sdkMenu/sdkFresh` de PauseTrace.

## Uso de la copia cosmética

1. Mano izquierda a la cadera derecha: misma altura que la bolsa de cargadores.
2. Aprieta LT para agarrar y mantenlo mientras llevas la granada.
3. Levanta la mano manteniendo LT para comprobar si la copia se ve en la palma.
4. Suelta LT para retirar el modelo. NO se lanza ni se gasta una granada.

Esta es una prueba visual de seguridad, NO la función terminada de granadas.
El ensayo del 18 de noviembre solicitó un lanzamiento con velocidad cero y
creó una granada nativa cuyo traslado posterior a la mano fue rechazado.
Ese camino se ha RETIRADO de este módulo: no llama Spawn, ThrowGrenade,
Behavior_SpawnCurrentProjectile, ConsumeProjectileResource ni SetLocation en
actores del juego. No hay botón para reactivar el lanzamiento en esta prueba.

Corrección tras el primer ensayo: la adquisición usa aimPosition y 42 cm de
tolerancia, como la bolsa de cargadores aceptada, pero solo en el lado derecho
del cuerpo. La posición/velocidad de lanzamiento siguen la mano/grip, no el rayo
de apuntado. La copia de la malla no usa bOnlyOwnerSee, para no depender del actor
de vista del viewport VR; la plantilla compartida no se modifica. Los logs
distinguen filtros de adquisición, modelo adjunto y lanzamiento. Modelo adjunto
no significa todavía que sus píxeles se hayan visto en VR.

Corrección de escala tras el segundo ensayo: el log sí registró el agarre, pero
lo cancelaba con `Unsupported native grenade preview scale`. Se respeta ahora
el sentinel nativo `Definition.Scale=(0,0,0)`: conservar la escala de la malla,
no multiplicarla por cero. Los valores se validan antes de crear objetos y los
logs de modelo adjunto incluyen escala de plantilla/definición/resultado. La DLL
nativa y la recarga aceptada no requieren cambios por esta corrección del SDK.

Se lee la definición equipada y CanThrowGrenade para disponibilidad; nunca se
consume ese recurso. Incluso si llega un paquete Release/Throw, solo se desconecta
la copia cosmética y el módulo permite un nuevo agarre seguro en la misma sesión.
La DLL también cancela al soltar sin movimiento reciente (mínimo 0,8 m/s y 6 cm
en la ventana de muestras). Esa seguridad no habilita lanzamientos en este SDK.

Durante el agarre se crea UN componente nuevo desde la clase base y se asigna
solo el asset de malla, no se clona el componente de física/proyección vanilla.
La copia no tiene colisión y usa el grupo de profundidad World. Su centro se
ajusta una vez a partir de Bounds propios cuando son válidos; no modifica el asset.
La DLL entrega una única pose congelada con roll completo, no huesos leídos entre
ojos ni rotación del rayo de apuntado. La candidata anatómica anterior, que cambió
posición absoluta, orientación y cierre de dedos a la vez, volvió invisible el
modelo y se retiró. El nuevo ajuste cambia SOLO la coordenada hacia los nudillos:
usa la distancia muñeca→palma de la paleta resuelta (65% hacia las bases), conserva
la rotación y los dos desplazamientos perpendiculares de la combinación visible,
y limita la traslación a 12 cm. No usa el origen absoluto del componente ni añade
los 2,5 cm del intento fallido. La medida requiere perfil 67/19, parentesco y
generaciones de target/render coincidentes; sin ella mantiene la posición visible
anterior. Los dedos vuelven a sus sensores normales: no hay cierre forzado en
esta candidata. Esto es aproximación de posición, NO contacto por malla ni un
agarre corregido ya verificado en VR.
La copia pone bIgnoreOwnerHidden=true sin desocultar al pawn ni modificar la
plantilla; el owner de primera persona puede estar oculto aunque las manos se
vean. Se registra ownerHidden, escala, Bounds y asset para investigar la falta
de píxeles; un componente adjunto sigue sin demostrar visibilidad real.

Corrección del grupo de render tras el ensayo de las 18:39 UTC: el código usaba
`0` como World, pero el enum serializado del Engine.u instalado identifica ese
valor como `SDPG_UnrealEdBackground`. Ahora se resuelve `SDPG_World` por reflexión
(valor nativo `1`), validando el enum antes de crear la copia. El log muestra el
nombre y valor. Esto corrige un error comprobado; la visibilidad en VR aún debe
confirmarse. No cambia la DLL, recargas, adquisición, pose ni bloqueo de lanzamientos.

El siguiente ensayo (18:51 UTC) quedó bloqueado en ese preflight: se había
comparado la ruta del enum con una reconstrucción offline que usaba puntos.
Ahora se valida su nombre reflejado y se pasa su ruta SDK exacta a `find_enum`,
sin asumir el separador de subobjetos. Si falta el enum o tiene otro nombre se
sigue rechazando antes de crear objetos. El cambio de World aún no tiene prueba VR.

`[Gameplay] ManualGrenades=1` es el modo manual; con `0` se conserva G/RB.
El menú Mods permite deshabilitar el módulo; la desconexión visual se atiende
en el siguiente PlayerTick local, no desde el callback del menú.

Limitaciones: el usuario ya confirmó la granada visible, pero el encaje/agarre
sigue en ajuste; lanzamiento real deliberadamente deshabilitado. Se necesita
verificar el agarre en VR antes de implementar una
ruta que garantice el origen de aparición ANTES de crear/gastar una granada.
Solo autoridad local; clientes remotos no habilitados.
Las simulaciones NO prueban funcionamiento en el motor ni retirada GPU.
No modifica cámara, HUD, controles de vehículo, mirillas, archivos del SDK o
configuración de otros mods. No fuerza GC ni libera memoria del motor.

Rollback: con el juego cerrado, restaurar solo DLL/manifiesto desde el backup
de esta instalación y renombrar `sdk_mods/bl1_physical_grenades` a un nombre
que empiece por punto. No restaurar INI/proxy/logs históricos.
