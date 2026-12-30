# Handoff de AQA — 30 de diciembre de 2026

## Estado actual

| Dato | Estado verificado |
|---|---|
| Repositorio canónico | `ArgTincho89/agent-quality-auditor` (`https://github.com/ArgTincho89/agent-quality-auditor.git`) |
| Rama / HEAD base | `main` / `ddea558b4eb603089417d1dc621f882b3182fe93` (`docs: record pushed file-first audit slices`) antes de los cambios de documentación de este handoff. |
| Sincronización | `main` coincidía con `origin/main`; working tree estaba limpio antes de editar el handoff, la hoja de ruta y el README. |
| Progreso orientativo | ~15 % del producto planificado; estimación por entregables, no por líneas de código ni tiempo. Fase 0 local: 100 % aceptada; Fase 1: preflight y checks estáticos parciales; Fases 2–3: sin iniciar. |

Esta entrega solo agrega/ajusta documentación de continuidad; no modifica código ni la especificación funcional.

## Dirección de producto acordada

- El usuario debe poder subir los archivos que constituyen el agente y auditar esos mismos archivos. El flujo primario es **file-first**: no requiere ni debe priorizar un adaptador HTTP, Python o MCP.
- El producto debe tener una interfaz web real, cuidada y atractiva, que muestre la carga, el perfil, las etapas de auditoría y sus resultados. Swagger/OpenAPI es documentación para desarrolladores, no la interfaz del producto.
- Los adaptadores de runtime son trabajo opcional y posterior: solo para un caso conductual concreto, con límites explícitos de ejecución segura y evidencia. No ejecutar archivos subidos por defecto.
- Se conserva la exclusión de estándares y de afirmaciones de conformidad establecida en la hoja de ruta.

## Trabajo completado y commits publicados

Fase 0 local está aceptada. Los slices 1.1–1.6 son un preflight estático file-first: integridad, perfilado acotado, patrones heurísticos de credenciales, sintaxis JSON/YAML y referencias limitadas del manifiesto. No evalúan comportamiento ni completan la Fase 1.

| Commit | Entrega |
|---|---|
| `6eb9f00` | Cimientos de Fase 0 |
| `e2c4f5b` | Pipeline estático de paquetes (1.1) |
| `0fb9836` | Perfilado desde manifiesto subido (1.2) |
| `c48ada7` | Escaneo acotado de patrones de credenciales (1.3) |
| `786ea04` | Sintaxis JSON (1.4) |
| `5eafe6a` | Sintaxis YAML (1.5) |
| `fb1e79e` | Referencias de manifiesto contra inventario (1.6) |
| `ddea558` | Corrección de estado de entrega en la hoja de ruta |

Los hashes anteriores están en `main` y `origin/main`. La nota de ADR 0001 que proponía como siguiente slice un adaptador precede a la dirección de producto más reciente; para el orden vigente, seguir la hoja de ruta y este handoff.

## Verificación registrada

Estos son los resultados registrados para el último slice; no se volvieron a ejecutar en esta tarea documental:

| Comando | Resultado registrado |
|---|---|
| `py scripts/checks.py` | 127 pruebas pasaron y `compileall` terminó correctamente. |
| `py -m pip check` | `No broken requirements found.` |
| `py -m pytest -q tests/test_migrations.py` | 1 pasada. |
| `py scripts/demo.py` | Demo sintética completada; migración temporal `base -> head`, dos paquetes de cuatro artefactos, registro/carga/recuperación/preflight y hashes/fingerprints verificados. |
| `git diff --check` | Código 0; solo se registraron avisos de conversión LF→CRLF. |
| Escaneos independientes de espacios en blanco y patrones | 0 hallazgos en 36 rutas no ignoradas. |

La demo usa SQLite y almacenamiento temporal aislado, no ejecuta contenido ni inicia servicios externos. PostgreSQL y CI siguen sin verificar/configurar.

## Entorno local observado

- API activa en `http://127.0.0.1:8000`, enlazada solo a loopback, proceso Python PID `7712`.
- `GET http://127.0.0.1:8000/health` responde `200` con `{"status":"ok"}`; `/docs` está disponible para documentación de API.
- Se verificó `GET /packages` → `503`: `AQA_API_TOKEN` no está configurado en el proceso actual; no hay un valor de token configurado que divulgar.
- La base SQLite local predeterminada fue migrada. La API puede seguir atendiendo `/health` y `/docs`, pero las operaciones protegidas requieren configurar una clave local de forma segura fuera del repositorio.
- No existe frontend de producto. El reporte estático sintético, sin datos de usuario, está en `data/preview/audit-report.html`; el contexto de la sesión indica que su vista previa está abierta en Review. El navegador se había dejado en `/docs`.

## Actualización 1.7 (interfaz web)

- Hecho: UI de producto en `web/`, `POST /bundles` (carga en una llamada), `GET /runs`, ejemplos `examples/clinic-secretary{,-defective}` y ADR 0003. 133 pruebas pasan; `npm run build` OK.
- Uso: API en `127.0.0.1:8000` con `AQA_API_TOKEN` configurado, luego `cd web; npm install; npm run dev` y abrir `http://127.0.0.1:5173`. Con `npm run build`, la API también sirve la UI en `/`.
- El proceso de API previo (PID 7712) no tiene `AQA_API_TOKEN`: reiniciarlo con la clave para usar la UI.
- Siguiente: Agent Card + clasificación de riesgo determinista (ver hoja de ruta).

## Próximo plan priorizado (previo a 1.7)

1. **Construir primero la experiencia web del producto.** Diseñar e implementar una interfaz pulida, no una lista de endpoints ni una pantalla Swagger. El recorrido debe permitir seleccionar/subir un ZIP del agente, mostrar el perfil derivado de los archivos, hacer visible la canalización estática y presentar estados, hallazgos y reporte. La carga no debe ejecutar los archivos.
2. **Completar el recorrido file-first de extremo a extremo** sobre el backend existente: manifiesto/inventario → perfil → checks estáticos → resultados visibles. Precisar cualquier ajuste de API necesario para que la interfaz represente con honestidad etapas y resultados; el backend actual ejecuta el preflight de forma síncrona y no tiene progreso en vivo.
3. **Después, ampliar checks estáticos** solo cuando un formato o necesidad observada lo justifique; declarar reconocimiento, límites, privacidad y evidencia antes de implementar cada check.
4. **Mucho más adelante, considerar evaluación conductual** únicamente ante un caso concreto y con sandbox/límites, autorización, efectos secundarios y evidencia segura definidos. No convertir un adaptador en requisito para auditoría de archivos.

La aceptación de Fase 1 continúa pendiente: la interfaz, el flujo de usuario, la visualización apropiada del progreso, la cobertura de pruebas seleccionadas y el gate de Fase 1 todavía no están completos.

## Comandos útiles

Desde la raíz del repositorio, PowerShell:

```powershell
# Estado y cambios de documentación
git status --short --branch
git log --oneline -8
git diff --check

# Checks y demo aislada
py scripts/checks.py
py -m pip check
py -m pytest -q tests/test_migrations.py
py scripts/demo.py

# Verificar API local
Invoke-WebRequest http://127.0.0.1:8000/health
```

Para detener el proceso conocido: `Stop-Process -Id 7712` o `Ctrl+C` en la terminal que lo inició. Para reiniciarlo desde la raíz, `py -m uvicorn aqa_api.main:app --reload`; para conservar acceso local a rutas protegidas, configurar `AQA_API_TOKEN` en el entorno de la terminal con un mecanismo local seguro antes de iniciarlo, sin guardar ni imprimir su valor. Sin esa configuración, `/health` y `/docs` funcionan, pero las rutas protegidas responden `503`. Mantener el servicio ligado a `127.0.0.1`; no exponerlo por red.

## Actualización 1.8 — puntaje de calidad 0–10

- Catálogo de aspectos y fuentes: `docs/audit-catalog.md`. Decisión: `docs/decisions/0004-static-quality-scoring.md`.
- Motor: `aqa_core/quality.py` (`score_quality`, método `static-rules` 1.0). Lo invoca `build_audit_results` en la etapa `quality_scoring`; cada run trae `quality`.
- Tests: `tests/test_quality.py`. El ejemplo `examples/clinic-secretary` es el paquete modelo (9,5) y el defectuoso queda en 3,2.
- Pendiente: UI y reporte HTML de `quality`; revisión con LLM opcional (1.9); Fase 2 conductual.

## Actualización 1.9 — arnés conductual (sin LLM)

- `aqa_core/behaviour.py`: suite por aspecto, ejecución con `ChatProvider`, graders, pass^k. Decisión: `docs/decisions/0005-behavioural-harness.md`.
- Pipeline en vivo: `POST /bundles/stream` (NDJSON). Reporte HTML: `aqa_api/report.py`.
- Falta: conector Claude, configuración del proveedor y consentimiento. Para desarrollo local usar `py scripts/dev.py` sin `--reload` (en Windows la recarga se colgó y sirvió código viejo).
- 1.9b: consentimiento por auditoría (`llm_consent`), `GET /llm/status`, progreso por caso, historial con puntaje, comparación entre versiones y rediseño visual (D-022). Para conectar Claude: implementar `ChatProvider` (`complete` + `judge`), registrarlo en `CONNECTORS["anthropic"]` y definir `AQA_LLM_PROVIDER=anthropic` y la clave en el entorno del servidor.
