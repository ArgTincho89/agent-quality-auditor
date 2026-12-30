# Hoja de ruta de desarrollo de Agent Quality Auditor (AQA)

**Estado del plan:** activo · **Fecha de corte inicial:** 2026-12-30
Este documento es la bitácora de planificación y progreso de AQA. Debe revisarse al inicio y actualizarse al cierre de cada unidad de trabajo. La especificación funcional es la fuente de requisitos del producto; este plan la organiza en entregas verificables y registra correcciones, supuestos y decisiones.

## Resumen

AQA se planifica como una plataforma para incorporar paquetes de artefactos de agentes y ejecutar evaluaciones seleccionadas según capacidades, dominio, riesgo y evidencia disponible. Un paquete puede incluir numerosos archivos, como definiciones del agente, skills, instrucciones y prompts Markdown, manifiestos, configuración, especificaciones de herramientas, código, documentación y conjuntos de datos. No se presupone un formato universal de ejecución o trazas. Las ejecuciones futuras deberán mostrarse como una canalización visible, con estados, progreso y resultados enlazados, y declarar límites sin presentar soporte universal.

**Alcance de esta unidad:** cerrar la aceptación local de Fase 0.7 con una demo reproducible de catálogo/ingesta y un reporte de decisiones. Esto acepta únicamente los cimientos locales; la evaluación de agentes, el runtime de pipeline, workers, canalización visible e interfaz siguen pendientes.

## Cómo usar este plan

1. Al comenzar una sesión, revisar estado, siguiente unidad, decisiones abiertas y riesgos.
2. Elegir una sola unidad acotada; comprobar dependencias, alcance y criterio de aceptación antes de implementarla.
3. Al cerrar, registrar cambios reales, comandos y resultados de verificación, decisiones confirmadas o pendientes y la siguiente unidad. No marcar una fase completa por haber terminado una unidad.

## Alcance y límites del producto

- **Agentes diversos:** los objetivos incluyen agentes de desarrollo de software, agentes de secretaría clínica y otros dominios. No se presupone que compartan herramientas, datos, entorno, interfaz o contrato de ejecución.
- **Paquetes heterogéneos:** un paquete puede agrupar múltiples artefactos relacionados: definición del agente, skills, instrucciones y prompts `.md`, manifiestos, configuración, especificaciones de herramientas, código, documentación y datos de prueba, según corresponda. Cada tipo tendrá manejo, límites y evidencia definidos; no se ejecutará contenido por el mero hecho de ingerirlo.
- **Evaluación extensible:** perfiles de capacidad y dominio, adaptadores y paquetes de pruebas ayudarán a seleccionar evaluaciones adecuadas; sus contratos y su implementación siguen pendientes.
- **Selección contextual:** elegir pruebas por capacidades, dominio, riesgo, precondiciones seguras y evidencia disponible. No forzar pruebas irrelevantes ni interpretar ausencia de evidencia como resultado favorable.
- **Estados honestos:** mostrar, según corresponda, estados como `inapplicable`, `unsupported`, `not run` y `degraded`, con motivo y alcance. Separar estado de ejecución, resultado y evidencia.
- **Sin contrato universal:** no se exige una traza común para todos los agentes. Los adaptadores futuros deberán expresar qué observan y qué límites tienen; la ausencia de telemetría solo restringe las evaluaciones que la necesitan.
- **Exclusión de alcance:** quedan fuera del producto el mapeo o la evaluación contra estándares, las afirmaciones de conformidad, la ingesta o descarga de estándares y las funciones de certificación. Esta decisión de alcance sustituye las partes correspondientes de la especificación funcional original para la planificación y el desarrollo de AQA. La especificación funcional no se modifica en esta unidad.

## Fases de entrega

Las dependencias son lógicas y podrán ajustarse con una decisión registrada. Los ejemplos y umbrales de la especificación son iniciales, no garantías ni valores universales. Cada fase requiere pruebas automáticas, demo reproducible y nota de decisiones antes de solicitar aceptación.

### Fase 0 — Cimientos

**Objetivo:** una base mantenible y verificable, más los límites de datos necesarios para incorporar paquetes de artefactos después. No incluye ejecutar evaluaciones de agentes.

| Orden / unidad | Alcance y dependencias | Entregables | Criterio de aceptación medible |
|---|---|---|---|
| 0.1 API mínima | Python y FastAPI; sin persistencia ni servicios externos | Aplicación ASGI, `GET /health`, instrucciones y tests | Aplicación se importa; `/health` devuelve HTTP 200 y JSON con esquema explícito; tests pasan. Incremento inicial completado. |
| 0.2 Reproducibilidad local y checks | Depende de 0.1; checks locales, configuración mínima y dependencias directas | `pyproject.toml`, versiones directas fijadas, comando para ejecutar tests y compilación sintáctica | En el entorno documentado, el comando ejecuta ambas comprobaciones y termina con código cero. No implica CI. |
| 0.3 Contratos y catálogo inicial de artefactos | Decidir una estructura incremental y límites de metadatos antes de persistir o procesar | Contrato planificado para paquete/manifiesto, inventario de tipos, identidad de artefactos, pipeline y resultados | Fixtures representativos contienen múltiples artefactos; los contratos diferencian metadatos, contenido, capacidades y referencias de evidencia; no exigen un formato universal de ejecución. |
| 0.4 Persistencia y versiones | Depende de la unidad 0.3 y de una decisión registrada sobre almacenamiento | Modelo versionado de paquetes y referencias a artefactos metadata-only | Pruebas demuestran persistencia, unicidad de paquete/versión y migración; no se almacenan ni ejecutan los bytes de artefactos. |
| 0.5 Identidad y operaciones de catálogo | Depende de persistencia y modelo de dominio | Clave compartida provisional para el servicio local; operaciones metadata-only de catálogo/versiones | Pruebas cubren éxito, acceso sin clave o inválido/no configurado, conflicto duplicado, paginación y 404; se conservan extensiones y orden de artefactos. No equivale a identidad de usuario, multi-tenancy, RBAC ni autenticación de producción. |
| 0.6 Ingesta segura y fingerprints | Depende de catálogo y almacenamiento | Límites de tamaño/tipo, manejo seguro, hashes por artefacto y fingerprint del paquete | Fixtures con múltiples artefactos producen hashes reproducibles; contenido inválido o excesivo se rechaza; ningún artefacto se ejecuta por ingestión. |
| 0.7 Aceptación local de Fase 0 | Depende de decisiones de infraestructura seleccionadas y unidades previas | Demo local reproducible de catálogo/ingesta y reporte de decisiones | Se incorpora un paquete representativo con varios artefactos; se muestran inventario y fingerprints; las validaciones de seguridad pasan. La automatización local pasa; CI solo se añade si existe repositorio/proveedor configurado y se decide adoptarlo. |

**Gate local de Fase 0:** aceptado el 2026-12-30 tras verificar las unidades 0.1–0.7, ejecutar la demo de catálogo/ingesta y completar los checks locales y la prueba de migración. Dos paquetes sintéticos multi-artefacto conservan su relación entre manifiesto e inventario; la demo verifica hashes de artefactos y fingerprints. Esta aceptación cubre solo la base local, no la finalización del producto AQA. Los contratos iniciales de ejecución distinguen estado y resultado, pero todavía no hay evaluación de agentes ni canalización visual.

### Fase 1 — MVP de auditoría

**Dependencia:** Gate de Fase 0 aprobado. **Entregables planificados:** perfil inicial desde manifiesto y artefactos; edición de perfil y riesgo; plan de auditoría; adaptadores iniciales priorizados; simulación de herramientas cuando corresponda; pruebas seleccionadas por capacidades, dominio, riesgo y evidencia; ejecución de auditoría; canalización visible con progreso/estados y resultados enlazados; reporte HTML/JSON y vista de resultados. La primera demo contrastará un agente de desarrollo de software con un agente de secretaría clínica, usando datos sintéticos y capacidades realmente implementadas. No se presupone que todos los tipos de agente compartan un adaptador.

**Gate de Fase 1:** en una demo reproducible, la canalización visible relaciona paquete/versiones, pruebas seleccionadas, progreso, estados y resultados/evidencias. Cada prueba informa aplicabilidad y motivo; `inapplicable`, `unsupported`, `not run` y `degraded` se distinguen de un resultado aprobado. Un caso defectuoso se identifica con referencias a pruebas y evidencia disponible; límites, cobertura y causas de degradación quedan visibles. No se exige ejecutar pruebas sin precondiciones o evidencia.

### Fase 2 — Profundidad de calidad

**Dependencia:** contratos de paquetes, adaptadores, ejecución, resultados y pruebas de Fase 1 estables. **Entregables planificados:** pruebas multi-turn, RAG y de trayectoria cuando exista observabilidad suficiente; técnicas metamórficas, diferenciales, A/B y combinatorias; calibración de jueces y revisión humana; conectores adicionales priorizados por usuarios; perfiles y paquetes de prueba para nuevos dominios.

**Gate de Fase 2:** la calibración del evaluador se registra con conjunto y métrica declarados; el reporte enlaza criterios, justificación de aplicabilidad, evidencia disponible y limitaciones; comparación entre versiones se reproduce con entradas controladas y no convierte pruebas no ejecutadas o sin evidencia en aprobadas.

### Fase 3 — Plataforma y ciclo continuo

**Dependencia:** resultados, adaptadores y gobierno de auditoría estabilizados. **Entregables planificados:** catálogo/portafolio; CLI e integración CI/CD cuando se acuerde un entorno compatible; despliegue progresivo, observación y monitoreo solo donde la integración pueda evitar efectos reales no autorizados; conversión controlada de incidentes en regresiones revisables; adaptadores y entornos virtuales adicionales.

**Gate de Fase 3:** las integraciones automatizadas aplican una política declarada; un incidente aprobado se convierte en caso de regresión y se ejecuta en una auditoría posterior; pruebas demuestran que los modos de observación no provocan acciones reales no autorizadas.

## Arquitectura y decisiones transversales

Las siguientes filas describen dirección y trabajo futuro; salvo los elementos identificados como implementados en el progreso, no son capacidades existentes.

| Área | Dirección planificada | Pendiente / condición |
|---|---|---|
| Paquetes | Tratar un paquete de agente como conjunto versionado de referencias a artefactos; el manifiesto es opcional y conserva campos desconocidos; los tipos de artefacto son cadenas extensibles. | La ingesta ZIP provisional de 0.6 guarda bytes opacos fuera de la DB y persiste referencias SHA-256/tamaño/clave/fingerprint. No analiza ni ejecuta archivos. Procedencia, escaneo, retención y transporte alternativo siguen pendientes. |
| Evaluación | Orquestar perfiles, pruebas y resultados con contratos extensibles. | Elegir motores y familias por valor, compatibilidad, licencia y mantenimiento; versionar contratos. |
| Adaptación | Contratos específicos por adaptador para invocación, identidad, capacidades, herramientas, estado y observabilidad. | Definir mínimos y negociación de capacidades sin exigir un contrato universal de ejecución o trazas. |
| Perfiles | Combinar capacidad y dominio; seleccionar pruebas por aplicabilidad, riesgo, precondiciones y evidencia. | Diseñar perfiles y datos sintéticos iniciales para desarrollo de software y secretaría clínica; documentar límites. |
| Pipeline y resultados | Contratos iniciales separados para aplicabilidad, estado de ejecución, resultado y modo de evidencia; un resultado `passed` exige aplicabilidad, ejecución completada y evidencia `supported` o `not_required`. | Orquestación, progreso visible, persistencia, reglas completas de agregación y experiencia de usuario siguen pendientes. |
| Persistencia | PostgreSQL es la base de datos de producción prevista; SQLAlchemy 2 y Alembic gestionan el esquema. SQLite y tipos JSON genéricos permiten pruebas locales aisladas. | La integración PostgreSQL no se ha ejecutado. Los bytes se guardan en un blob store local direccionado por contenido, fuera de la DB; retención, limpieza de huérfanos y almacenamiento de objetos siguen pendientes. |
| Evidencia | El estado de etapa admite referencias opacas y modos `supported` / `degraded` / `unavailable` / `not_required`; `degraded` o `unavailable` no autorizan `passed`. | Procedencia, integridad, confianza, validación de referencias y políticas de evidencia requieren diseño antes de ejecutar evaluaciones. |
| Seguridad y privacidad | No exponer secretos ni datos reales a modelos externos sin aprobación; tratar artefactos y salidas como no confiables; minimizar retención. | `AQA_API_TOKEN` fuera del repositorio y header `X-AQA-API-Key` protegen provisionalmente solo el catálogo local. No es identidad/RBAC ni producción; no exponer por red. Threat model y controles adicionales antes de procesar paquetes, conectar agentes o ejecutar acciones. |
| Stack | Mantener el incremento actual pequeño y local. | Versiones transitivas, verificación PostgreSQL, cola, almacenamiento de objetos, interfaz y CI requieren comprobación y decisión al implementarse. |

## Criterios de perfiles y evidencia

Para cada agente, el futuro perfil y plan deberán registrar al menos: propósito, usuarios/impacto, dominio, capacidades, herramientas y permisos, efectos secundarios, autonomía, datos que puede ver, entorno, modalidad de despliegue, interfaces, observabilidad disponible, límites de acceso y supuestos. El manifiesto y el inventario deberán admitir que un paquete agrupe múltiples tipos de artefactos, sin asumir que todos los formatos son procesables.

Antes de una futura ejecución, el plan asociará cada prueba con aplicabilidad y motivo, precondiciones de seguridad, adaptador requerido, evidencia esperada, estados posibles y limitación conocida. Si falta telemetría, solo se degradarán o marcarán no disponibles las pruebas que la necesitan. Las pruebas sin precondiciones seguras no se ejecutarán; la salida final no se considerará evidencia de trayectoria, acceso o efectos secundarios.

## Resultados y límites de las afirmaciones

AQA informará evaluaciones técnicas internas de pruebas ejecutadas y evidencia disponible dentro del perfil, entorno y cobertura declarados. Los estados de aplicabilidad y ejecución no son veredictos de calidad. Un promedio no debe ocultar un hallazgo crítico ni convertir una prueba no ejecutada, no soportada o sin evidencia suficiente en aprobada.

## Registro de decisiones, supuestos y preguntas abiertas

| ID | Tipo | Registro | Estado |
|---|---|---|---|
| D-001 | Dirección de producto | Admitir agentes heterogéneos mediante perfiles, adaptadores y pruebas apropiadas; no afirmar compatibilidad universal. | Acordada; contratos e implementación pendientes. |
| D-002 | Dirección de evidencia | Declarar capacidad y límites de evidencia; no requerir una traza universal ni rechazar automáticamente agentes sin ella. | Acordada; esquema y reglas de confianza pendientes. |
| D-003 | Cambio de alcance | Excluir evaluación/mapeo contra estándares, afirmaciones de conformidad, ingesta/descarga de estándares y funciones de certificación. Este alcance sustituye las partes correspondientes de la especificación funcional para el desarrollo. | Acordada por la dirección actual; especificación funcional conservada sin cambios. |
| D-004 | Contrato de paquete | `AgentPackage` requiere `package_id`, `version` e inventario de referencias; `manifest` es opcional y sus campos extra se conservan. Cada referencia contiene `path`, `kind` libre, `media_type` opcional y metadatos; no incluye contenido. | Contrato y persistencia de metadatos implementados y probados; procedencia, límites, validación de rutas e ingesta pendientes. |
| D-005 | Pipeline y estados | `AuditPipelineState` agrupa etapas. Cada `AuditStageState` separa aplicabilidad, ejecución, resultado, modo de evidencia y referencias. `passed` requiere `applicable`, `completed` y evidencia `supported` o `not_required`. | Contrato inicial implementado y probado; runtime, agregación, progreso visible y persistencia pendientes. No implica una canalización ejecutable. |
| D-006 | Contrato API inicial | `GET /health` responde `{"status":"ok"}` con modelo explícito; no implica readiness de dependencias externas. | Implementado en 0.1; no se amplió en esta unidad. |
| D-007 | Reproducibilidad local | Fijar solo dependencias directas del proyecto y documentar que las transitivas no están bloqueadas por lockfile. | Implementado en 0.2; revisar estrategia completa al incorporarse más dependencias. |
| D-008 | Contratos de dominio iniciales | Usar modelos Pydantic independientes de la API; aceptar tipos de artefacto no conocidos y conservar campos extra del manifiesto/modelos; representar ejemplos como fixtures JSON metadata-only, sin ejecutar ni ingerir archivos. | Implementado y probado en 0.3; ampliar solo con necesidad concreta de los siguientes contratos. |
| D-009 | Persistencia y versiones | PostgreSQL es la base prevista para producción; SQLAlchemy 2 y Alembic son el stack de persistencia. El esquema inicial usa tipos SQLAlchemy genéricos, incluidos JSON, compatibles con PostgreSQL y SQLite. SQLite en memoria se usa para pruebas aisladas porque no hay servicio de base de datos ni Docker configurado. Solo se persisten identidad/versión, manifiesto opcional, referencias metadata-only, campos extra y marcas de tiempo; los bytes se excluyen. Las migraciones explícitas son la única autoridad del esquema. | Acordada provisionalmente e implementada en 0.4; PostgreSQL no se ha probado. La decisión puede revisarse con evidencia de despliegue. |
| D-010 | Acceso provisional al catálogo | Una única clave compartida configurable mediante `AQA_API_TOKEN` fuera del repositorio, enviada en `X-AQA-API-Key`; comparación con `secrets.compare_digest`. Clave de servidor ausente: `503`; clave de cliente ausente o inválida: `401`. `/health` sigue pública. | Implementada y probada para el slice local 0.5. No representa identidad de usuario, aislamiento multi-tenant, RBAC ni autenticación de producción; no habilita exponer el servicio por red. Revisar antes de cualquier despliegue compartido. |
| D-011 | Transporte de ingesta v1 provisional | ZIP como contenedor de transporte para una primera ingesta acotada. Extensiones y contenidos arbitrarios se guardan como bytes opacos; el inventario registrado debe coincidir exactamente. Se podrán añadir transportes alternativos sin cambiar la identidad de paquete/versión. | Implementada y probada en 0.6; decisión provisional, revisable con evidencia de uso. No se parsean ni ejecutan artefactos. |
| D-012 | Límites locales de ingesta provisionales | 50 MiB por artefacto, 250 MiB total descomprimido, 100 MiB comprimido, 1.000 archivos y relación máxima 1.000:1; configurables mediante `AQA_MAX_ARTIFACT_BYTES`, `AQA_MAX_PACKAGE_BYTES`, `AQA_MAX_COMPRESSED_BYTES`, `AQA_MAX_ARTIFACT_COUNT` y `AQA_MAX_COMPRESSION_RATIO`. | Defaults implementados y cubiertos con límites reducidos de prueba en 0.6; sujetos a calibración, con topes de configuración en código. |
| D-013 | Almacenamiento y fingerprint v1 | Archivos locales bajo `AQA_ARTIFACT_DIR` (default `data/artifacts/`), clave `sha256/<primeros-2-hex>/<sha256-completo>` y escritura atómica; la DB solo conserva hash, tamaño, clave y fingerprint. El fingerprint es SHA-256 de JSON UTF-8 compacto (`ensure_ascii=false`, separadores `,` y `:`) con filas `[ruta_NFC, sha256, tamaño]` ordenadas por ruta. | Implementado con almacenamiento fuera de la DB. Si falla la transacción DB tras escribir contenido, se permiten blobs huérfanos direccionados por contenido; no se crean referencias DB rotas. Limpieza posterior pendiente. |
| A-001 | Supuesto | Los primeros prototipos contrastarán un agente de desarrollo de software y uno de secretaría clínica, con datos sintéticos y adaptadores/fixtures seguros. | Por validar con prototipos. |
| Q-001 | Pregunta | ¿Qué adaptador/interfaz se prioriza para el primer prototipo (HTTP, Python, MCP u otro), en función de usuarios objetivo? | Abierta. |
| Q-002 | Pregunta | ¿Qué despliegue, almacenamiento y retención se requieren para datos clínicos sintéticos del ejemplo? | Abierta; no cargar datos reales. |
| Q-003 | Pregunta | ¿Qué pruebas de referencia por dominio requieren revisión humana y qué evidencia pueden observar los adaptadores iniciales? | Abierta. |

## Riesgos principales

| Riesgo | Respuesta de planificación |
|---|---|
| Afirmar compatibilidad universal pese a límites de interfaces | Publicar contratos, capacidades verificadas y matriz de adaptadores; declarar límites. |
| Evidencia parcial se interpreta como garantía completa | Mostrar modos, cobertura, incertidumbre y limitaciones por criterio y familia; no extrapolar. |
| Aislamiento uniforme es inviable o inadecuado en algunos despliegues | Elegir controles por riesgo, efectos, datos y entorno; no ejecutar efectos reales si no hay condiciones seguras. |
| Datos sanitarios, PII o secretos se exponen | Datos sintéticos por defecto, minimización y revisión de retención/conectores antes de ingesta. |
| Puntajes agregados esconden fallos críticos o aplicabilidad errónea | Separar resultado y aplicabilidad, mostrar razones, y permitir bloqueos/revisión humana para hallazgos críticos. |
| Paquetes incluyen contenido malicioso, inválido o sensible | Validar límites, tratar contenido como no confiable, no ejecutarlo durante ingesta y minimizar datos. |
| Dependencias o motores cambian/licencias limitan el uso | Verificar documentación y licencias al añadirlos, fijar dependencias directas y cubrir contratos con pruebas. |

## Progreso vivo

| Unidad | Estado | Evidencia / nota |
|---|---|---|
| Hoja de ruta y cambio de alcance | Actualizada | Se explicitan paquetes heterogéneos, evaluaciones contextuales y pipeline visible futuro; se excluye el trabajo de estándares. La arquitectura futura queda pendiente salvo lo implementado en la API, los contratos y la persistencia metadata-only de 0.4. |
| Fase 0.1 API mínima y pruebas | Hecha (slice acotado) | `aqa_api.main:app`; `GET /health` devuelve HTTP 200 con `{"status":"ok"}` y esquema OpenAPI. Dos pruebas verifican respuesta y esquema. |
| Fase 0.2 reproducibilidad local | Hecha | `py scripts/checks.py`: `2 passed` sin warnings; `compileall -q aqa_api tests scripts` terminó correctamente. `py -m pip check`: `No broken requirements found.` Las pruebas usan HTTPX ASGI transport en lugar de `TestClient`, lo que elimina la advertencia de Starlette observada antes. Las dependencias directas fijadas no tienen lockfile transitivo y no hay CI configurada. |
| Fase 0.3 contratos iniciales | Hecha (slice acotado) | `aqa_core` define contrato de paquete/manifiesto opcional extensible, referencias metadata-only y estados de pipeline/etapa separados. Dos fixtures contrastan ingeniería de software (SKILL.md, prompt, configuración y esquema de herramienta) con secretaría clínica (política/skill Markdown y esquema de herramienta); no contienen datos de pacientes ni código ejecutable. Tests cubren tipos/campos desconocidos, manifiesto opcional, separación de estados, rechazo de enums inválidos y la regla que impide etiquetar como `passed` una etapa inapplicable, no ejecutada, no soportada o degradada. `py scripts/checks.py`: `14 passed` y compilación sintáctica completa; `py -m pip check`: `No broken requirements found.` |
| Fase 0.4 persistencia y versiones | Hecha (slice acotado) | PostgreSQL se registra como destino de producción previsto; SQLAlchemy 2/Alembic con migración inicial explícita y SQLite en memoria para pruebas. El repositorio persiste identidad/versión, manifiesto opcional, campos extra, referencias de artefacto ordenadas y timestamps. `py scripts/checks.py`: 17 pruebas pasan y compila el código; `py -m pip check`: sin requisitos rotos; la prueba de migración sube desde una base vacía y revierte a `base`. La integración PostgreSQL no se ha ejecutado. No se persisten bytes ni se crean esquemas desde la API. |
| Fase 0.5 identidad y operaciones de catálogo | Hecha (slice acotado) | `POST /packages` crea metadata-only y devuelve 201; duplicado paquete/versión devuelve 409 estable. `GET /packages` pagina determinísticamente (50 por defecto, máximo 100, offset no negativo). Rutas de versiones listan en orden o devuelven 404 estable para paquete/versión desconocidos. Las rutas de catálogo requieren la clave compartida local de D-010; `/health` permanece pública. Tests HTTPX ASGI usan SQLite en memoria, preservan campos de extensión y orden de artefactos. No se crea esquema al iniciar la API. Verificación: `py scripts/checks.py` — 35 pruebas y compilación sintáctica completas; `py -m pip check` — `No broken requirements found.`; `git diff --check` — sin salida, código 0 (los archivos están sin rastrear en este clon, por lo que Git no evaluó su contenido); escaneo independiente de espacios finales — pasó en los cinco archivos editados. |
| Fase 0.6 ingesta segura y fingerprints | Hecha (slice acotado) | `POST /packages/{package_id}/versions/{version}/artifacts` requiere la clave local y cuerpo raw `application/zip`; el paquete/versión y el inventario completo deben existir previamente. ZIP se escribe primero a temporal con límite comprimido, después se leen miembros con `zipfile` en streaming, validando rutas portables, tipos de entrada, cifrado, colisiones, inventario, tamaño real y límites. No se extrae por ruta ni se interpreta/ejecuta contenido. Blobs SHA-256 se escriben atómicamente bajo `AQA_ARTIFACT_DIR`; DB registra hash/tamaño/clave/fingerprint. Fingerprint determinista por JSON canónico descrito en D-013. Reintento idéntico: idempotente; bytes cambiados en versión ingerida: 409. Se ignoran en Git DB, datos, temporales, secretos locales y cachés Python. Verificación de la unidad: `py scripts/checks.py` — 55 passed y compilación sintáctica completa; `py -m pip check` — `No broken requirements found.`; `py -m pytest -q tests/test_migrations.py` — 1 passed (upgrade, downgrade/re-upgrade con registro previo); comprobación independiente de espacios finales — pasó en los 12 archivos editados. SQLite únicamente; PostgreSQL no verificado. La aceptación local de Fase 0 se registra en 0.7. |
| Fase 0.7 aceptación local de Fase 0 | Aceptada (cimientos locales únicamente) | `py scripts/demo.py` migra una SQLite temporal de `base` a `head` y usa la API ASGI en proceso, sin puerto ni servicios externos. Registra, carga y recupera dos paquetes sintéticos: desarrollo de software y secretaría de clínica dental, ambos con 4 artefactos Markdown/skill, configuración y esquema de herramienta. Verifica existencia, contenido mediante SHA-256, metadatos recuperados y fingerprint calculado independientemente; no imprime contenidos ni el token efímero. DB, blobs y clave se aíslan bajo `data/`, el entorno se restaura y los temporales se eliminan. `py scripts/checks.py`: 55 pruebas y compilación sintáctica completas; `py -m pip check`: `No broken requirements found.`; `py -m pytest -q tests/test_migrations.py`: 1 passed; escaneo independiente de espacios finales: sin hallazgos. Reporte: `docs/decisions/0001-phase-zero-foundation.md`. |
| Fases 1–3 | Planificadas, no iniciadas | Evaluaciones, pipeline visible/resultados, profundidad de pruebas e integración continua permanecen sin implementar y dependen de sus gates. |

**Límites de esta aceptación:** ZIP es solo el transporte v1 provisional. El servicio admite contenidos opacos; no realiza análisis de malware, detección de secretos/PII, parseo, evaluación ni ejecución. El catálogo/ingesta se protege solo mediante una clave compartida local de desarrollo; no exponer por red. Blobs huérfanos tras fallos DB no se limpian automáticamente. Las pruebas y la demo usan SQLite; PostgreSQL no está verificado. No hay workflow de CI adoptado/configurado. Perfilado, planificación de auditoría, ejecución, reporte, workers, pipeline visible y UI siguen pendientes; la demo no implica que exista el producto de auditoría ni su interfaz. La base local de Fase 0 está aceptada, no AQA como producto. La especificación funcional no se modificó. Se excluyen del producto estándares, conformidad y certificación.

## Protocolo de actualización por sesión

- [ ] Revisar esta hoja y los archivos relevantes a la unidad; confirmar su estado y alcance vigente.
- [ ] Mantener una sola unidad de trabajo acotada; anotar dependencias y fuera de alcance.
- [ ] Cambiar estado solo con evidencia: tests, comprobación manual o demo reproducible, según gate.
- [ ] Registrar comandos exactos y resultado (incluidos fallos); no declarar fase aceptada sin su gate completo.
- [ ] Mover decisiones desde pendientes a acordadas solo cuando se hayan decidido; fechar cambios de alcance.
- [ ] Revisar riesgos, preguntas abiertas, impacto en perfiles/agentes diversos y limitaciones de evidencia.
- [ ] Dejar una siguiente unidad concreta y sus precondiciones.

## Próxima unidad de trabajo

**Fase 1 — MVP de auditoría, slice vertical inicial.** Definir primero los límites entre perfilado del agente, planificación de auditoría, ejecución y reporte; después implementar una demo reproducible que conecte esas etapas. Es trabajo recomendado, todavía no implementado. La aceptación local de Fase 0 no implica evaluación, pipeline visible ni UI.
