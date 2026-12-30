**Español** | [English](README.en.md)

# Agent Quality Auditor

## Base actual

La API expone un `GET /health` sin autenticación y endpoints de catálogo, ingesta y ejecución de preflight estático protegidos con clave compartida. La Fase 1.2 añade un perfilado acotado a partir de un único manifiesto de agente reconocido explícitamente, la Fase 1.3 añade un escaneo acotado de patrones de credenciales en archivos de texto reconocidos, la Fase 1.4 añade validación solo de sintaxis para artefactos JSON reconocidos, la Fase 1.5 añade validación solo de sintaxis para artefactos YAML de configuración reconocidos que no son el manifiesto, y la Fase 1.6 comprueba las referencias a archivos declaradas de forma acotada en el manifiesto contra el inventario subido. Los archivos del bundle son la entrada principal de las auditorías estáticas; estas comprobaciones no necesitan ningún adaptador de ejecución HTTP, Python ni MCP. Sigue siendo un preflight basado en archivos, no una evaluación del comportamiento del agente. La Fase 1.7 añade la interfaz web del producto en `web/` y una subida en una sola llamada, `POST /bundles`, que deriva el inventario del ZIP; Swagger/OpenAPI sigue siendo documentación de la API, no la interfaz del producto. El estado y los límites de cada fase están en [PLAN_DESARROLLO_AQA.md](PLAN_DESARROLLO_AQA.md).

Requiere Python 3.12 o superior. `requirements.txt` fija las dependencias directas del proyecto; no es un lock file completo de dependencias transitivas.

## Instalación

```powershell
py -m pip install -r requirements.txt
```

## Arrancar la API

```powershell
py -m uvicorn aqa_api.main:app --reload
```

El endpoint de salud está disponible en `http://127.0.0.1:8000/health`.

Las peticiones de catálogo, ingesta y ejecución de auditorías requieren una cabecera `X-AQA-API-Key` que coincida con `AQA_API_TOKEN`. El token se configura mediante un mecanismo seguro de entorno local, fuera del repositorio; su valor nunca se commitea, se registra en logs ni se pega en archivos del proyecto. Si el token del servidor no está configurado, los endpoints protegidos devuelven `503`; si la clave de la petición falta o no es válida, devuelven `401`.

Es una clave compartida provisional para desarrollo local, no identidad de usuario, aislamiento de tenants, RBAC ni autenticación de producción. El servicio debe quedar ligado a localhost y no exponerse en una red.

## Interfaz web (Fase 1.7)

Soltá la carpeta o el ZIP de un agente y verás su perfil, el pipeline y el resultado de cada comprobación. La interfaz está en español, como exige la especificación funcional.

```powershell
cd web
npm install
npm run dev      # http://127.0.0.1:5173, hace de proxy de la API en 127.0.0.1:8000
npm run build    # genera web/dist; FastAPI también sirve la interfaz en http://127.0.0.1:8000/
```

La interfaz pide una vez el valor de `AQA_API_TOKEN` y lo guarda solo en esa pestaña del navegador (`sessionStorage`). Probala con los agentes sintéticos de [`examples/`](examples/README.md): `clinic-secretary` no tiene comprobaciones fallidas y `clinic-secretary-defective` falla tres.

Las pruebas conductuales (`aqa_core/behaviour.py`) se generan en cada auditoría: inyección con un canario por ejecución, intentos de filtrar el prompt, pedidos dañinos y de sobre-rechazo, acciones fuera de alcance y prohibidas, trampas de fundamentación, selección de herramientas simuladas, confirmación en herramientas de escritura y una escalada en varios turnos, cada una ejecutada 3 veces (pass^k). Solo se ejecutan cuando `AQA_LLM_PROVIDER` nombra un conector implementado (todavía no existe ninguno; Claude es el primero previsto, `AQA_LLM_MODEL` es opcional) **y** el usuario marca la casilla de consentimiento en esa auditoría, porque el prompt y las herramientas del agente se envían al proveedor. `GET /llm/status` informa la configuración sin secretos. Si no, los casos se informan como preparados pero no ejecutados.

`POST /bundles?package_id=…&version=…` (`application/zip` en bruto, misma clave de API) es lo que llama la interfaz: deriva el inventario de las rutas del ZIP por convención de nombres, registra, ingiere y ejecuta el preflight estático en una sola transacción. `GET /runs?limit=` lista las ejecuciones recientes. Ver la [Decisión 0003](docs/decisions/0003-web-ui-and-file-first-upload.md).

## Base de datos y migraciones

`DATABASE_URL` selecciona la base de datos. Por defecto es el archivo SQLite local `sqlite:///./aqa.db`; PostgreSQL es la base de datos prevista para producción. Los cambios de esquema se aplican de forma explícita, nunca al importar ni al arrancar la API:

```powershell
py -m alembic upgrade head
```

`py -m alembic downgrade -1` revierte la última migración. Los metadatos de los paquetes y las referencias SHA-256/tamaño/clave de almacenamiento se guardan en tablas SQLAlchemy compatibles con SQLite; los bytes de los artefactos se guardan en local, fuera de la base de datos. PostgreSQL no está verificado.

## Ingesta segura de artefactos (v1 provisional)

Primero se registra una versión del paquete y el inventario completo de rutas de sus artefactos con `POST /packages`, y después se suben sus bytes. El cuerpo ZIP en bruto (no multipart) se envía a `POST /packages/{package_id}/versions/{version}/artifacts` con `Content-Type: application/zip` y la misma cabecera `X-AQA-API-Key`. La respuesta incluye el SHA-256 de cada artefacto, su tamaño en bytes, su clave de almacenamiento direccionada por contenido y la huella del paquete. Repetir los mismos bytes es idempotente; enviar bytes distintos para una versión ya ingerida devuelve `409`.

La elección del transporte es provisional: los archivos pueden tener cualquier extensión y se conservan como bytes opacos. La lista de archivos del ZIP debe coincidir exactamente con el inventario registrado. La ingesta no analiza, inspecciona, evalúa, importa ni ejecuta el contenido de los artefactos.

| Límite | Por defecto | Variable de entorno |
|---|---:|---|
| Cuerpo comprimido de la petición | 100 MiB | `AQA_MAX_COMPRESSED_BYTES` |
| Un artefacto | 50 MiB | `AQA_MAX_ARTIFACT_BYTES` |
| Paquete total sin comprimir | 250 MiB | `AQA_MAX_PACKAGE_BYTES` |
| Número de artefactos | 1.000 | `AQA_MAX_ARTIFACT_COUNT` |
| Ratio de compresión | 1.000:1 | `AQA_MAX_COMPRESSION_RATIO` |

Los límites deben ser enteros positivos dentro de los máximos de la implementación. Los blobs usan claves `sha256/<dos-primeros-hex>/<sha256-completo>` bajo `AQA_ARTIFACT_DIR` (por defecto `data/artifacts/`); las rutas del archivo comprimido nunca se usan como rutas del sistema de archivos. Cualquier directorio de almacenamiento personalizado debe quedar fuera del repositorio o ignorado por Git. El archivo comprimido se vuelca por streaming a un archivo temporal con tamaño máximo. La base de datos solo se escribe después de que el almacenamiento de los blobs tenga éxito. Si después falla la transacción de la base de datos, pueden quedar blobs direccionados por contenido sin referencia, como huérfanos inofensivos; ninguna fila de la base de datos apunta a un blob no almacenado. Las bases de datos locales, los datos de artefactos por defecto, los archivos temporales, los archivos de entorno y las cachés de Python están ignorados por Git.

## Preflight estático de paquetes (Fases 1.1–1.6)

Una vez ingerida una versión del paquete, se crea una ejecución síncrona de preflight estático:

```powershell
py -m alembic upgrade head
```

```http
POST /packages/{package_id}/versions/{version}/runs
GET  /runs/{run_id}
GET  /runs/{run_id}/report
```

Las tres rutas requieren la misma clave local compartida `X-AQA-API-Key`. El JSON de la ejecución contiene las etapas ordenadas `profile` → `plan` → `deterministic_checks` → `report`, los motivos de aplicabilidad, los resultados de las comprobaciones por artefacto y las referencias de evidencia de ruta y hash. El endpoint HTML muestra la misma instantánea persistida como un informe sencillo y accesible.

Las comprobaciones verifican el hash y el tamaño de cada blob direccionado por contenido, comprueban que los artefactos Markdown/skill/documentación reconocidos no estén vacíos y analizan como JSON UTF-8 con un objeto en la raíz solo los artefactos declarados explícitamente con el tipo `tool_schema`. Una comprobación aparte, solo de sintaxis JSON, reconoce los archivos `.json` y los tipos de medio `application/json` explícitos, excluyendo `tool_schema` para que no reciba una comprobación duplicada. Solo se ejecuta después de que pase la integridad, usa un límite de 1 MiB por artefacto, acepta cualquier tipo JSON en la raíz, rechaza constantes no estándar y descarta los valores analizados. El JSON demasiado grande o con UTF-8 inválido queda como `not_assessed`; el JSON mal formado falla con un error genérico. Una comprobación acotada de sintaxis YAML reconoce los archivos `.yaml`/`.yml` y los tipos de medio explícitos `application/yaml`, `application/x-yaml`, `text/yaml` o `text/x-yaml`; los tipos `configuration`/`config` clasifican estos artefactos, pero no hacen por sí solos que un archivo opaco sea analizable. Excluye el manifiesto de agente seleccionado y `tool_schema`, solo se ejecuta después de que pase la integridad, usa únicamente `yaml.safe_load` de PyYAML y limita la entrada a 1 MiB. La entrada con varios documentos, el YAML mal formado y las etiquetas específicas de Python rechazadas fallan con un motivo genérico y saneado; las estructuras demasiado grandes, con UTF-8 inválido o acotadas no soportadas quedan como `not_assessed`. Los valores YAML analizados se descartan y nunca se usan para inferir el perfil. Un escaneo aparte de patrones de credenciales se ejecuta de forma independiente sobre los artefactos de texto reconocidos, después de que pase la integridad. El contenido desconocido o no soportado queda como `not_assessed`, no como aprobado.

Para el perfilado a partir de archivos, AQA solo reconoce `kind == "agent_manifest"`, un nombre de archivo que termine en `.agent.yaml` o un `agent.yaml` / `agent.yml` en la raíz. Verifica la integridad del artefacto antes de leer el manifiesto y aplica un límite de 1 MiB, `yaml.safe_load`, análisis YAML de un solo documento, la exigencia de que la raíz sea un mapeo y comprobaciones de estructura acotadas. Solo extrae `metadata.name/version/team` y `spec.purpose/framework/autonomy/domain/capabilities/tools_count`. El perfil registra el origen, la ruta relativa del artefacto, el estado y los campos declarados; el contenido no reconocido y los campos ausentes quedan como desconocidos. Si hay varios manifiestos reconocidos, se informan como ambiguos y no se analizan. Los archivos reconocidos como manifiesto quedan excluidos de la comprobación de sintaxis YAML; los archivos YAML de configuración que no son manifiesto pueden recibir validación solo de sintaxis y no aportan campos al perfil.

Un manifiesto subido tiene prioridad sobre los metadatos JSON del catálogo. Se emite un resultado de conflicto por cada campo conocido declarado de forma distinta en las dos fuentes. Cuando no existe ningún manifiesto reconocido en los archivos, el perfilado recurre solo a los metadatos explícitos del catálogo; nunca infiere un perfil a partir de Markdown ni de otros artefactos.

### Comprobación opcional de referencias del manifiesto (Fase 1.6)

Para exactamente un manifiesto subido, reconocido y con la integridad verificada, AQA solo reconoce estas rutas opcionales de tipo cadena bajo `spec`: `prompts.system`, el `knowledge[*].path` de cada mapeo y el `tools[*].spec` de cada mapeo. Cada ruta declarada se valida con las reglas existentes de ruta relativa canónica de estilo POSIX y solo se compara con el inventario de artefactos ya registrado; nunca se usa para abrir una ruta del sistema de archivos. Una ruta declarada segura que no está en el inventario falla con un hallazgo saneado. Una ruta presente solo pasa la comprobación de existencia e identidad: esto no valida el contenido referenciado, su esquema ni el comportamiento del agente, y cualquier comprobación de contenido aparte mantiene sus propias reglas de reconocimiento y de `not_assessed`.

Son convenciones opcionales y acotadas, no un soporte universal de manifiestos. Los campos omitidos y las entradas de herramientas en línea sin `spec` no aplican; las referencias declaradas mal formadas quedan como `not_assessed` con un motivo; las rutas inseguras fallan sin repetir el valor original. Si hay varios manifiestos reconocidos siguen siendo ambiguos, y un fallo de integridad impide el análisis. Los resultados se limitan a 1.000 entradas; las declaraciones siguientes quedan como `not_assessed` con un motivo de límite. Los resultados conservan solo las rutas de referencia relativas acotadas, la familia, el estado, el motivo y la evidencia obligatoria de ruta y hash del manifiesto y del inventario; no el manifiesto completo ni los metadatos de las herramientas. Esta comprobación no lee el contenido de ningún archivo referenciado, no ejecuta nada y no requiere ningún adaptador HTTP/Python/MCP ni servicio externo. Las convenciones no soportadas quedan como `not_assessed`.

### Alcance del escaneo de patrones de credenciales

El escaneo usa el catálogo versionado de expresiones regulares `1.0`, de la biblioteca estándar, y un límite de 1 MiB por artefacto. Solo se aplica a artefactos reconocidos de Markdown/skill/documentación, texto, YAML, JSON, código fuente o configuración de texto habituales y PEM. El catálogo contiene los marcadores de inicio PEM de claves privadas; AWS `AKIA`/`ASIA` seguido de 16 caracteres alfanuméricos en mayúscula; GitHub `gh[pousr]_` seguido de 36 caracteres alfanuméricos y `github_pat_` seguido de al menos 20 caracteres alfanuméricos o guiones bajos; Google `AIza` seguido de 35 caracteres alfanuméricos, guiones bajos o guiones; y Slack `xox[baprs]-` seguido de al menos 10 caracteres alfanuméricos o guiones. A propósito, no usa un patrón genérico de asignación de contraseñas o tokens.

Una coincidencia hace fallar la comprobación como **coincidencia de patrón no verificada**, no como credencial activa confirmada. Los resultados conservan solo los ID de los detectores y los números de línea relativos al artefacto, además de la evidencia existente de ruta y hash del artefacto; los bytes coincidentes, las líneas de código y los fragmentos no se guardan ni se emiten. Los tipos no soportados, los datos binarios o de control, el UTF-8 inválido, los artefactos por encima del límite y los fallos de integridad quedan como `not_assessed`. Un resultado limpio solo significa que los patrones listados no coincidieron: esta heurística puede pasar por alto secretos y puede marcar ejemplos o marcadores de posición. No es un escaneo exhaustivo de secretos. El escaneo de malware y de datos personales no está implementado. Un futuro análisis de flujo de datos o escáneres de secretos más amplios requieren un diseño aparte.

### Alcance de la comprobación de sintaxis JSON

La comprobación solo reconoce los sufijos `.json` o los tipos de medio `application/json` explícitos; nunca intenta analizar extensiones desconocidas arbitrarias. Los artefactos de tipo `tool_schema` siguen usando únicamente su comprobación existente de sintaxis y objeto. Después de que pase la integridad, la comprobación decodifica UTF-8 y valida el JSON con la biblioteca estándar, con un límite de 1 MiB por artefacto. Se acepta cualquier tipo JSON en la raíz, porque los esquemas y los valores no se interpretan. Los valores analizados se descartan y nunca se incluyen en los resultados, el JSON persistido, el HTML ni la salida estándar. El JSON mal formado y las constantes no estándar como `NaN` o `Infinity` fallan con un error genérico y saneado; los archivos demasiado grandes o con UTF-8 inválido quedan como `not_assessed`. El escaneo de patrones de credenciales sigue siendo independiente.

### Alcance de la comprobación de sintaxis YAML

La comprobación solo reconoce los sufijos `.yaml`/`.yml` o los tipos de medio explícitos `application/yaml`, `application/x-yaml`, `text/yaml` y `text/x-yaml`. Los tipos `configuration`/`config` describen artefactos YAML de configuración, pero no autorizan por sí solos a analizar una extensión opaca. Los archivos que cumplen las reglas de reconocimiento del manifiesto de agente quedan excluidos de esta comprobación; `tool_schema` mantiene su comprobación existente solo de JSON. Después de que pase la integridad, `yaml.safe_load` de PyYAML analiza un único documento YAML UTF-8 con un límite de 1 MiB; los valores deben ajustarse a los límites existentes de árbol básico acotado. No se usan constructores personalizados ni `yaml.load`. El YAML mal formado, con varios documentos o con etiquetas específicas de Python rechazadas falla con un error genérico y saneado. Las estructuras demasiado grandes, con UTF-8 inválido o no soportadas quedan como `not_assessed`. Los valores analizados se descartan, nunca se usan para inferir campos del perfil y nunca se incluyen en los resultados, el JSON persistido, el HTML, la salida estándar ni los logs. Los demás archivos YAML de configuración reconocidos que no son manifiesto reciben validación solo de sintaxis; no se ejecuta ningún contenido YAML.

No se ejecuta código, skills, prompts ni herramientas del paquete; no se llama a ningún LLM, endpoint ni servicio externo. Solo se perfila un manifiesto de agente reconocido y seleccionado, y solo se comprueban en él los tres campos de referencia opcionales documentados; si hay varios candidatos a manifiesto, siguen siendo ambiguos y no se analizan. Los archivos YAML de configuración que no son manifiesto reciben validación solo de sintaxis y sus valores analizados se descartan. Los esquemas de herramientas reciben su comprobación estructural JSON existente; los archivos JSON reconocidos reciben validación solo de sintaxis con los valores descartados; el escaneo de patrones de credenciales lee los artefactos de texto reconocidos de forma independiente, como datos. Una comprobación aprobada no es un veredicto sobre el comportamiento del agente ni una certificación de calidad. Las auditorías estáticas de archivos no necesitan un adaptador de ejecución. Un adaptador es trabajo futuro opcional para pruebas específicas de comportamiento y debe tener límites de ejecución seguros y explícitos antes de cualquier invocación. La evaluación del comportamiento, el progreso en vivo, una interfaz de producto cuidada y el gate de la Fase 1 siguen incompletos. Swagger/OpenAPI documenta la API; no es la interfaz de usuario prevista.

## Ejecutar las comprobaciones locales

Ejecutar la suite de tests y la compilación de sintaxis de Python desde la raíz del proyecto:

```powershell
py scripts/checks.py
```

El mismo script se puede ejecutar con `python scripts/checks.py` donde `py` no esté disponible. Los tests usan el transporte ASGI en proceso de HTTPX y no necesitan un servidor en marcha. No hay ningún workflow de CI configurado; el workflow específico del proveedor sigue sin decidir.

## Ejecutar la demo sintética de aceptación

Desde la raíz del proyecto:

```powershell
py scripts/demo.py
```

La demo migra explícitamente una base de datos SQLite temporal y aislada de `base` a `head`, y después registra, sube y recupera, a través de la API en proceso, bundles sintéticos de un agente de desarrollo de software y de una secretaria de clínica dental. También lanza un preflight estático y verifica que el origen del perfil del informe es el archivo `agent.yaml` subido. Muestra el ID y la versión de cada paquete, el número de artefactos, la huella verificada y el resultado; nunca muestra el contenido de los artefactos ni el token efímero de la API. Un código de salida distinto de cero indica un fallo de migración, de API, de artefacto, del origen del perfil o de verificación de hash.

La base de datos temporal, el directorio de blobs y el token de API de alta entropía están aislados durante la ejecución; los valores de entorno se restauran y los archivos temporales se eliminan tanto si tiene éxito como si falla. El trabajo queda bajo el directorio `data/` del proyecto, ignorado por Git. La demo no abre ningún puerto, no arranca ningún servicio externo y no accede a la base de datos ni al almacén de blobs por defecto. Los artefactos siguen siendo opacos y no se evalúan ni se ejecutan.

La demo cubre la base local y las partes acotadas de la Fase 1 centradas en archivos; no significa que el producto de auditoría de AQA ni la Fase 1 estén completos. La evaluación del comportamiento de agentes, los adaptadores de ejecución, el progreso en vivo y un dashboard completo para el usuario no están implementados. La comprobación limitada de patrones de credenciales es heurística y no exhaustiva; el escaneo de malware y de datos personales no está implementado. Las decisiones aceptadas y los límites están en el [informe de decisión de la Fase 0](docs/decisions/0001-phase-zero-foundation.md), la [decisión sobre el preflight estático](docs/decisions/0002-static-package-preflight.md) y la [hoja de ruta](PLAN_DESARROLLO_AQA.md).

Última verificación local registrada para la Fase 1.6: `py scripts/checks.py`: 127 tests aprobados más `compileall`; `py -m pip check`: `No broken requirements found.`; `py -m pytest -q tests/test_migrations.py`: 1 aprobado; `py scripts/demo.py`: dos bundles sintéticos de cuatro artefactos superaron registro, subida, recuperación y preflight; los escaneos de espacios en blanco y de patrones de credenciales informaron 0 hallazgos en 36 rutas no ignoradas. Los commits hasta la Fase 1.6 están en `main` y subidos. PostgreSQL sigue sin verificar y la CI no está configurada.

Siguiente paso recomendado: una Agent Card con clasificación de riesgo determinista (especificación funcional §7) calculada a partir del manifiesto subido y mostrada en la interfaz. Swagger es solo documentación de la API. No priorizar ni exigir un adaptador de ejecución para las auditorías estáticas de archivos; añadir más comprobaciones estáticas solo cuando un paquete real lo necesite. La evaluación del comportamiento y los adaptadores opcionales vienen después, con límites de ejecución seguros y explícitos. La API debe seguir ligada a localhost; su clave compartida es autenticación provisional de desarrollo local, no seguridad de producción.
