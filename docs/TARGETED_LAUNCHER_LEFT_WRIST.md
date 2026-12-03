# Launcher y orientación izquierda — WIP, no instalar

Fuente `1ede33e4e2a3`, basada en el WIP manual-only `212a01e9e9ec`, no en la
recuperación amplia de adquisición. Estado/identidades: `../manual-only-work-status.json`.

## Mano izquierda: corrección implementada y replay offline

`BuildLeftWristBasis` obtiene la base anatómica en coordenadas locales de muñeca
a partir de la matriz nativa y cuatro raíces de nudillos, sin pose inicial del
mando ni grados constantes. Usa la convención existente de targets X-forward,
Y-up, Z-across; para la izquierda across es index→pinky. **No** se modifica el
helper global QuatLookAt ni la mano derecha.

Se integra solo en la calibración pendiente de la izquierda con rig de 67 huesos,
wrist 19, cuatro padres de nudillos verificados, target en mundo e identidad
componente/mesh/paleta coincidente. Se aplica a las cachés armada/desarmada por
separado. Si el esquema o geometría no son válidos, conserva la ruta anterior;
no declara corregidos rigs no verificados. No cambia target, posición de muñeca,
perfiles/INI, callbacks, tiempos XR o código SDK.

Replay C++ del mismo helper usado en runtime: una corrección capturada una vez
y reutilizada sobre las **176** muestras nativas coincidentes. Error máximo de
vector forward **7,90e-7**, up **1,96e-6**. También cubre 216 giros de target,
90 transformaciones nativas con escala y rechazos de datos inválidos/reflejados.

**No es prueba en visor.** La corrección de muñeca afecta la orientación de los
dedos; mantener sin editar el SDK/pose de granada no demuestra que el contacto y
el centro resuelto de la granada sigan visualmente iguales. Falta validar roll,
skinning y agarre. La posición/orientación solicitada del objeto no se recalibra.

## Launcher: selección mag1 verificada; integración nativa pendiente

Paquete original SHA256
`514d7ee0958d60562e412889e15a2f1610abd99ac831149bf2d66750d3e160aa`.
El lector acotado, sin ejecutar bytecode, decodifica GestaltInfos, sus **50 Parts**
y 20 socket mappings. Las Parts identifican los rangos FirstIndex/NumPrimitives
de mag1–mag5 en el gestalt; no equivalen a pesos de vértices ni selección runtime.

La sesión previa midió b_mag con escala (0,0,0) en 147/147 muestras. No se fuerza
escala uno, se usa body/barrel/doors como cargador ni se autoriza vanilla.

Los campos serializados originales identifican la cadena de datos pertinente:
`WillowWeapon.DefinitionData` →
`WillowWeaponTypes.WeaponDefinitionData.MagazinePartDefinition` →
`WeaponPartDefinition.GestaltModeSkeletalMeshName`.
**No** se convierten offsets serializados en offsets runtime. El observador
pasivo exige reflexión viva con tipo/owner/ArrayDim/ElementSize, offsets nativos
contrastados con el scanner, identidad local y dobles lecturas.

Lectura completada, PID 2072, sin ejecución de funciones del juego:
`gd_weap_rocket_launcher.mag.mag1`, Name `mag1`, clase/identidad local verificadas.
Offsets reflejados: DefinitionData +0x808 (116 bytes), MagazinePartDefinition
+0x2C (8 bytes), GestaltModeSkeletalMeshName +0x180 (8 bytes). Son observaciones
del build instalado, no constantes a imponer a otras versiones. El primer intento
se detuvo porque el render pose no estaba inicializado; leer la definición
posteriormente no requirió pose/render ni tracking activo.

El parser offline valida esqueleto y primer LOD CPU de los mag originales;
para **mag1**: 1023 vértices rígidos, 1098 triángulos, todos referenciados.
b_mag mueve 245 vértices/354 triángulos, y su hijo b_handle 24/22. Body y doors
son otras ramas y no deben moverse con el cargador. La malla gestalt combinada
tiene un layout de chunk no soportado: se registra el error y no se fuerza.
GPU/tail no están decodificados. **Aún no se implementó el movimiento nativo**
de la rama verificada ni se restauró una pose de referencia en el juego.

Artefactos:
- `C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-launcher-part-ranges-20261130.json`
- `C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-launcher-part-reflection-inventory-20261130.json`
- `C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-launcher-left-hand-build-20261130/left-wrist-real-input-replay.json`

## Verificación y preservación

Release x64, **86/86 CTest**, **115/115 SDK**, **209/209 tooling**. La prueba de
referencia compara IK/right-hand/lifecycle/replay originales tras retirar solo
el nuevo bloque de calibración izquierda, probado aparte. Fuentes de input,
recarga, SDK, cámara, tracking, HUD y granada idénticas al baseline WIP; el nuevo
planificador aislado no se incluye ni llama desde InputHook/WeaponAimSystem.

La instalación sigue `976406665c70 / SDK 0.4.2`, verificada por hash. Juego
cerrado observado; sin inicio/cierre de procesos ni instalación, rollback,
commit/push. `deployable=false`, sin `candidate/`: el verificador rechaza el WIP.
Ni bloqueo vanilla ni tests positivos completan la recarga física del launcher.

Archivo de evidencia actual:
`C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-left-basis-mag1-progress-20261130-211108/`.
Incluye lectura de parte, parser, informe CPU, replay, XML de tests y snapshots
de instalación. No confundir la selección de PID 2072 con la paleta anterior de
PID 11900: el vínculo entre sesiones es el arma indicada por el usuario, no una
identidad de puntero persistente. Instalación/INI/proxy verificados sin cambios.

## Planificador de ambas piezas — replay CPU, no recarga nativa

`src/input/LauncherMagazineBranch.hpp` captura únicamente dos matrices válidas
de componente y conserva `handleInMagazine = handle × inverse(magazine)`.
Cada plan calcula `handleDeseado = handleInMagazine × magazineDeseado` desde
la captura original; no depende de la paleta ya desplazada ni acumula deltas.
El plan de restauración devuelve las dos matrices originales byte a byte.
Solo ofrece índices 4/5; no contiene acceso al proceso, refill, offsets o input.

Exige esquema completo de seis huesos y padres coincidentes; vincula arma,
componente, mesh, paleta, parte y generación de selección. Rechaza matrices
colapsadas, singulares, reflejadas, proyectivas o no finitas. Cambiar identidad
invalida tanto movimiento como restauración; un fallo limpia el resultado.
Esto es contrato de datos del prototipo, no observación de identidad runtime.

Fixture `tests/launcher-mag1-cpu.txt`, regenerable desde el UPK fijado usando
`tools/build_launcher_branch_fixture.py`: seis referencias y los **1023**
vértices rígidos originales, con índices y pesos. SHA256
`cb7e0f95f47f1b336322d6bcf7f5f1ea0b7b95dbfdd351037db2e7aa7a3be2c7`.
El lector no cambia su cobertura GPU ni convierte el error gestalt en éxito.

Replay C++: **108** transformaciones controladas con giro/traslación/escala no
uniforme, **245 + 24** vértices móviles, las otras ramas intactas y restauración
exacta. Error máximo de posición **0,000031973 UU**. Los estados de transporte
y descarte son destinos matemáticos, no LT, gravedad nativa ni animación viva.
Se comprueban cambios de identidad, fallos de captura y reintento válido.

**No integrado en runtime.** El test reconstruye referencias con la convención
de su propia matemática: no establece la convención del bind pose del motor,
skinning combinado, pose nativa recuperable o una escritura atómica del par.
La paleta cero real sigue rechazada, sin escala uno impuesta ni fallback
vanilla. No se declara terminada la extracción/reinserción del launcher.

Evidencia nueva, build, DLL y resultados completos:
`C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-launcher-branch-progress-20261130-142730/`.
El verificador vuelve a rechazar el build WIP. SDK instalado y hashes de
DLL/manifiesto/proxy/INI coinciden antes/después; juego observado cerrado,
sin iniciarlo/cerrarlo ni leer/escribir memoria del juego en este hito.

## Primer LOD GPU y control de escala originales — 1 de diciembre

`tools/inspect_launcher_skinning.py` añade un lector independiente del stream
serializado original. No relaja el lector CPU estricto anterior: conserva las
declaraciones de influencias de chunks stripped (`0x3f7fffff`, `0x00340033`)
como palabras **sin interpretar**, y verifica los pesos GPU efectivos aparte.
El formato explícito position-first, un UV, 32 bytes/vértice queda corroborado
por todas las posiciones y pesos rígidos CPU de las cinco mallas mag originales.
No se buscan offsets alternativos ni se salta información tras un error.

El gestalt tiene **42128** vértices, dos chunks (41710 y 418), cobertura completa
de índices/secciones y pesos efectivos de una influencia. Las Parts pueden
tener varios rangos para una misma variante: se incluyen todos, sin solaparlos.
Los multiconjuntos de triángulos **orientados**, posiciones float32 y pesos de
hueso global coinciden exactamente con mag1–mag5. Mag1: 1098 triángulos y 1023
vértices referenciados, incluidos 245 de b_mag y 24 de b_handle. Normales/UV no
se comparan por igualdad y el tail posterior al primer LOD no se decodifica.
Es el buffer del archivo, **no** identificación de buffers vivos o píxeles GPU.

Informe SHA256 `1e7594c9cdc77179d1b3a20d923d56344260087ccb8df712e17cd0f8b9543702`.

`tools/inspect_launcher_pose_source.py` sigue la dependencia original
`weap_hands.upk`, SHA256
`ed755867e672ec652d08189a4add5ecee86f607baf09d7d1a71e70949a74027a`.
La lista SkelControlLists del AnimTree vincula **b_mag** a **mag_scale**, clase
SkelControlSingleBone, `BoneScale=0` serializado. Reload_01 contiene notifies
etiquetados mag_scale_OFF/ON hacia Behavior_SetSkelControlActive; el segundo
serializa bActive=true, el primero no serializa ese campo y **su default no se
asume**. Es un mecanismo de ocultación compatible con la paleta cero observada,
no una prueba de activación del control en el proceso anterior.

También se consumen exactamente los seis tracks constantes de fire_01:
traslación original de b_mag aproximadamente `(0,-13.201251,29.088793)` y del
hijo `(-3.97682,0,-3.032673)`. Los XYZ del quaternion se guardan explícitos;
su conversión a SpaceBases aún no se autoriza. No se ejecuta fire/reload ni se
decodifican los keys comprimidos de Reload_01.
Informe SHA256 `3f4475739a08be6b42701e0b0b8c718d8c6fbff421ec1e6171258bae904d31e2`.

### Siguiente captura: solo lectura, instalación antigua

`tools/observe_launcher_local_atoms.py` está preparado para comparar la matriz
colapsada con el candidato LocalAtoms `+0x340`, stride 32 ya usado en el lector
de brazos. **Ese layout no se declara validado para el launcher.** Registra
quat/posición candidatos y deja opaca la octava palabra; no la llama escala.
Exige seis entradas, matrices/punteros distintos, identidad local, PID y
creación explícitos, DLL instalada y helper/layout histórico fijados por hash.
Las dobles lecturas no son atomicidad del motor. No escribe, inyecta, introduce
input, inicia/cierra procesos ni modifica el control.

Juego observado cerrado; observador nuevo **no ejecutado** contra un proceso.
Hace falta que el usuario abra su instalación antigua y equipe el launcher,
sin recargar, para comprobar si conserva una pose local utilizable. No instalar
el WIP. Archivo de este hito:
`C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-launcher-gpu-pose-progress-20261201/`.
La fuente/DLL nativa sigue **d85842ee3a34**; solo cambian herramientas, tests y
documentación. `deployable=false`, launcher y validación izquierda pendientes.

## Captura autorizada «ya»: referencia nativa utilizable, sin instalar

PID **14116**, creación `1796149897.158217`, abierto por el usuario. DLL instalada
976406665c70 fijada por hash. La primera captura se detuvo: no había caché de
render inicializada y VirtualDesktopXR reportaba `xrGetSystem=-35`. No se abrió
el runtime, conectó visor o modificó configuración para superar esa condición.

Se leyó directamente **Engine.Weapon.FirstPersonMesh**, ComponentProperty +0x44C
de 8 bytes, owner Weapon presente en la cadena de clases del arma local. La
primera búsqueda de `Mesh` había encontrado WillowItem.Mesh, **clase ajena** a
WillowWeapon; ese campo produjo un puntero inválido y fue rechazado. No era un
offset utilizable a corregir sumando/restando bytes. El inventario acotado y la
reflexión aplicable distinguieron FirstPersonMesh de ThirdPersonMesh/PickupMesh.
Los índices de propiedad son observaciones de este build, no constantes nuevas.

La captura nativa de primera persona dio **145/145** brackets estables. Luego
la captura pareada FirstPersonMesh/ThirdPersonMesh dio **144/144**, sin errores:
misma arma local, asset SkeletalMesh y parte **mag1**, componentes y cuatro arrays
distintos. Las 144 entradas contienen **una sola pose estacionaria distinta**.
No se declara validación de otros giros, animaciones o equipamientos nativos.

### Esquema y control vivos

La reflexión enlaza LocalAtoms → inner StructProperty de 32 bytes →
Engine.AnimNode.BoneAtom: Rotation +0 (16), Translation +16 (12), **Scale +28 (4)**.
SpaceBases enlaza a Core.Object.Matrix, 64 bytes. En primera persona b_mag tiene
Scale **0**, rotación y traslación conservadas; b_handle tiene Scale 1 pero su
matriz de componente también colapsa por el padre. El árbol **instanciado** del
FirstPersonMesh enlaza b_mag al control `mag_scale`, BoneScale **0**, fuerza **1**.
Se releen listas/identidades y escala/fuerza, sin ejecutar/desactivar el control.
Es estado leído, no traza de llamadas o prueba de píxeles.

La tercera persona de **la misma arma y asset** conserva los dos huesos con
matrices utilizables y Scale positivo. Las posiciones/rotaciones locales de la
rama coinciden con la primera persona; no se usan body/doors/barrel como
cargador ni se copia una posición mundial de tercera persona a la mano.

### Adaptador C++ fuera del runtime

`src/input/LauncherNativeReference.hpp` comprueba claves de arma/mesh/parte/
generación, componentes/paletas/locales distintos, esquema, q/posición de ambas
piezas y concordancia LocalAtoms→SpaceBases. Transporta las **matrices nativas
válidas** de mag/handle relativas al body de referencia al body destino. Conserva
la escala medida del origen: no cambia LocalAtoms.Scale ni impone escala uno.
El resultado solo contiene huesos 4/5 y puede alimentar el planificador anterior.

Prueba con una pose nativa distinta y **54** casos sintéticos de escalas/giro/
body: preservación de escala medida, otras ramas intactas, restauración del par
reconstruido byte-exacta, rechazo de identidades ajenas/alias y poses dispares.
Fixture SHA256 `10a50016c823f3db5bb06eafabe5d49862cb730effb66c1410b45aa818e4667d`,
extraído de captura SHA256
`97272ac77fbdddd9fce144da20052ebb4e09bf84bf9e1f242c387e100eddd7da`.

**Adaptador dormido, no conectado a InputHook/WeaponAimSystem**. Roles/reflexión,
rig, activación, frescura y sincronización deben vincularse en el futuro lector
runtime antes de autorizar writes/readiness. No hay escritor del par ni recarga
física completada. La referencia válida observada no demuestra funcionamiento
en visor. Control, esquema y poses son lecturas separadas del mismo PID, no una
captura atómica. Izquierda/granada y frame pacing siguen sin validar en visor.

Archivo actual:
`C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-launcher-native-reference-progress-14116-20261201/`.
Conserva capturas, intentos rechazados, lectores, fixture, fuentes, DLL y tests.
Nada instalado; sin input, escrituras en juego, inyección, inicio/cierre de
procesos, commit/push. DLL/manifiesto/proxy/INI/SDK instalados sin cambios.

## Después de «ya cerre»: escritura del par, contrato offline

Proceso ausente comprobado, sin cerrarlo desde el agente. Se añadió
`src/input/LauncherBranchWrite.hpp`: adaptador de callbacks **todavía dormido**,
sin Read/WriteProcessMemory ni llamadas desde InputHook/WeaponAimSystem.

La solicitud de escritura cubre solo los **128 bytes** contiguos de b_mag(4) y
b_handle(5). Un recibo positivo exige payload completo, lectura posterior igual
byte a byte, identidad/parte/control/arrays iguales y el mismo epoch de pose.
Los arrays de referencia y destino no pueden aliasarse. El recibo se invalida
al cambiar el binding; no es una autorización autónoma ni prueba de frescura.

Si la escritura falla parcialmente, solo intenta restaurar cuando la memoria
coincide exactamente con el prefijo que reporta haber escrito y el resto sigue
igual al snapshot anterior. Relee antes de restaurar; si cambió owner, pose o
aparece información ajena, no hace rollback a ciegas. Un rollback incompleto o
resultado ilegible nunca produce recibo positivo. El snapshot anterior puede
ser el par oculto legítimo, pero no se acepta como pieza física disponible.

Pruebas C++ con callbacks sobre **memoria falsa**: éxito completo; prefijos 3,
64, 96 y 128 bytes con fallo; rollback; fallo sin cambios; cambio de ownership;
datos ajenos; rollback parcial; readback fallido y snapshot inestable. No se
escribió en ningún proceso. Un solo bloque de 128 bytes **no garantiza atomicidad
del motor**, y todavía faltan sincronización nativa y binding del I/O real.

El futuro consumidor debe exigir el recibo vigente antes de avanzar fases o
autorizar refill; **ese consumidor no está integrado aún**. No se afirma que
este helper ya proteja el flujo real de munición del launcher. Las rutas
runtime de input/recarga y SDK siguen intactas; no hay fallback vanilla nuevo.

Fuente **1ede33e4e2a3**: **86/86 CTest, 115/115 SDK, 209/209 tooling**.
Archivo: `C:/Users/Mastersell/AppData/Local/Temp/opencode/bl1-launcher-branch-write-progress-20261201/`.
`deployable=false`, sin instalación/candidato ni nueva prueba en visor.
