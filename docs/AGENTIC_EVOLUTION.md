# Evolución del chat local hacia un sistema de agentes

**Actualización de la fase 1 de integración.** El escritorio ya permite una [lectura guiada de NUCLEO](LOCALES_NUCLEO_INTEGRATION.md). El cierre que se describe a continuación documenta la etapa anterior. La numeración del plan de refactorización posterior es independiente de esta integración.

## Cierre del flujo local

### 1. Estado actual entendido

**INFORMATIVO.** Se cerró el endurecimiento de los contratos locales comprobados en esta instalación. El escritorio `locales-run` usa `POST /chat` de LOCALES. El motor de agentes de NUCLEO tiene su propia entrada, `POST /agent/run`. Las dos rutas se probaron por separado.

### 2. Problema detectado

**CRÍTICO.** En NUCLEO, una decisión de permiso (`PolicyDecision`) podía perder la comprobación del rol después de crearse. El motor comprobaba el tipo de la decisión y podía aceptar el permiso incompleto. La prueba reproduce el fallo alterando la lista de comprobaciones antes de entregársela al motor.

### 3. Impacto técnico

Una herramienta podía ejecutarse aunque faltara una comprobación obligatoria. El mismo problema afectaba a la aprobación de una propuesta guardada. En LOCALES también se detectó una incoherencia en los registros. Una respuesta vacía del modelo podía quedar marcada como correcta pese a que el cliente recibía un error.

### 4. Cambio mínimo aplicado

**CRÍTICO.** En `NUCLEO/app/runtime/orchestrator.py`, la ejecución directa y la aprobación usan el resultado de `_validate_policy_result`. Tras comprobar el tipo, esta línea vuelve a validar los datos con las reglas de `PolicyDecision`.

```python
return PolicyDecision.model_validate(decision.model_dump(mode="python", warnings="error"))
```

El planificador y el motor de permisos predeterminados comparten el registro del ejecutor. En [el motor del chat](../app/chat_runtime.py) se marca el éxito una vez validada la respuesta. Los formatos públicos de las solicitudes y respuestas se conservan.

### 5. Explicación pedagógica

Sigue una solicitud para `echo`, una herramienta que devuelve el texto que recibe.

1. `Planner` propone la acción y sus argumentos, por ejemplo `{"text":"hola"}`.
2. `PolicyEngine` verifica el contexto, el registro, los argumentos y el rol. Devuelve su decisión.
3. `AgentRuntime` coordina los pasos. Si la decisión está incompleta, detiene la solicitud con `policy_invalid_result`.
4. Si hay permiso válido, `ToolRegistry` permite localizar la herramienta. Se comprueban los argumentos antes de usarla. En simulación (`dry_run=true`), se omite la ejecución real.

El contrato detallado está en `NUCLEO/docs/CONTRACT_POLICY_TOOLREGISTRY.md`. La [lista de comprobaciones del chat](CRITICAL_CONTRACTS.md#9-checklist-de-hardening) recoge las pruebas de LOCALES.

### 6. Pasos para repetir la comprobación

Con Ollama disponible, ejecuta `locales-run`, selecciona **Chat local (LOCALES)** y elige un modelo instalado. Envía un saludo. Al cerrar la ventana deben terminar solo los servicios que inició el lanzador.

Para reproducir el caso crítico sin usar un modelo, ejecuta desde la raíz de NUCLEO

```bash
.venv/bin/python -m pytest -q -W error tests/test_policy_tool_contract.py tests/test_approval_gate.py -k incomplete_allow
```

Para comprobar el tratamiento de una respuesta vacía, ejecuta desde la raíz de LOCALES

```bash
.venv/bin/python -m pytest -q -W error tests/test_chat_run_observability.py -k empty_model_answer
```

### 7. Resultados de la verificación

| Comprobación | Resultado observado |
| --- | --- |
| Permiso incompleto al ejecutar o aprobar | Dos pruebas superadas. Cero llamadas a la herramienta |
| Respuesta vacía de Ollama simulada | HTTP 502 y error en el registro de la ejecución |
| Pruebas completas en copias aisladas, con avisos tratados como errores | LOCALES 321 y NUCLEO 135, más 39 subpruebas |
| Escritorio y formulario web | Se abrió la ventana desde otra carpeta. El cliente de escritorio y el formulario obtuvieron respuesta de `qwen2.5-coder:7b` |
| Búsqueda en documentos de prueba | Con evidencia devolvió una referencia. Sin evidencia indicó `safe_refusal` con las referencias vacías |
| NUCLEO con el modelo local | `backend=local`, `model_id=qwen`, `agent_mode=proposal_only` y `dry_run=true` produjeron una propuesta `echo` en estado `PROPOSED`, con `executed=false` y `fallback_used=false` |

El texto que genera un modelo puede variar. Las comprobaciones de permisos y los estados de ejecución son los criterios para repetir la prueba.

### 8. Riesgos y alcance pendiente

**INFORMATIVO.** El modo `auto` de NUCLEO puede recurrir a un proveedor externo. La comprobación usó `local`. Se verificó el flujo de esta máquina, sin validar servicios externos reales ni el despliegue en otras redes. El lanzador web `nucleochat` escucha en todas las interfaces. El lanzador de escritorio inicia sus servicios en `127.0.0.1`.

La regla de `top_k` para búsqueda documental aparece en `app/chat_runtime.py` y `app/chat/retrieval.py`. Existe riesgo de divergencia si se modifica solo una copia. Las pruebas de [generación](../tests/test_chat_temperature_contract.py) fijan los límites observados en el chat.

**PREMATURO.** La delegación entre modelos sigue pendiente. Para una futura prueba acotada, un agente propondría una acción y un subagente de solo lectura la revisaría. Debería poder seguirse la relación entre las dos peticiones sin que el revisor obtenga permiso de ejecución ni se interprete su texto como un comando de chat. El plan que sigue es una referencia para fases posteriores.

## Fase 1: Runtime explícito

### Objetivo

Separar mejor orquestación de endpoints sin cambiar el contrato público.

### Cambios mínimos

- consolidar `ChatService` como punto único de ejecución;
- seguir sacando lógica de `app/chat_runtime.py` a módulos ya existentes;
- dejar `app/api/` como capa HTTP pura;
- definir un runtime interno explícito, por ejemplo `ChatRuntime`, solo si se justifica por código existente.

### Riesgos

- crear una abstracción grande demasiado pronto;
- mover lógica sin cerrar antes los contratos.

### Métricas necesarias

- tamaño y complejidad del runtime;
- número de dependencias directas del orquestador;
- cobertura de tests del flujo principal.

### Criterio para pasar a la siguiente fase

- una sola ruta interna de ejecución de chat;
- dependencias explícitas e inyectables;
- persistencia y logging fuera del bloque principal cuando sea posible.

## Fase 2: Herramientas controladas

### Objetivo

Introducir herramientas de forma explícita y auditable, sin autonomía abierta.

### Cambios mínimos

- definir un registro simple de herramientas permitidas;
- validar argumentos de cada tool;
- registrar cada tool call con `trace_id`;
- cerrar contrato de entrada y salida de tool.

### Riesgos

- dispersar tools por el runtime sin un contrato común;
- permitir ejecución implícita no auditable.

### Métricas necesarias

- número de tool calls;
- tasa de error por tool;
- latencia por tool;
- persistencia del resultado de tool.

### Criterio para pasar a la siguiente fase

- tools explícitas, validadas y observables;
- cero tool calls “mágicas” fuera de contrato.

## Fase 3: Planner limitado

### Objetivo

Introducir planificación simple, pequeña y auditable.

### Cambios mínimos

- planner determinista o semideterminista con planes cortos;
- cada paso debe tener validación previa;
- política de aprobación explícita antes de acciones sensibles;
- trazabilidad paso a paso.

### Riesgos

- meter un planner antes de tener observabilidad suficiente;
- convertir el runtime en una caja negra difícil de depurar.

### Métricas necesarias

- pasos por plan;
- porcentaje de planes abortados;
- tool calls por plan;
- errores por fase de plan.

### Criterio para pasar a la siguiente fase

- planes pequeños y repetibles;
- auditoría clara de cada decisión;
- límites explícitos de autonomía.

## Fase 4: Sistema agentic operacional

### Objetivo

Separar responsabilidades internas sin vender humo ni romper el contrato actual.

### Cambios mínimos

- separar `Planner`, `PolicyEngine`, `ToolRegistry`, `Memory`, `Evaluator`;
- mantener una capa runtime que coordine esas piezas;
- observabilidad por paso;
- evaluación de outputs;
- límites de coste y tiempo;
- política de fallback y aprobación.

### Riesgos

- expansión arquitectónica prematura;
- acoplar memoria, policy y tools sin contratos cerrados;
- multiplicar estados difíciles de probar.

### Métricas necesarias

- coste por ejecución;
- tiempo por paso;
- ratio de pasos fallidos;
- fallback por política;
- tool success rate;
- calidad de output evaluada.

### Criterio de madurez

- cada paso auditable;
- cada decisión explicable;
- cada herramienta permitida explícitamente;
- límites operativos efectivos.

## Qué ya existe hoy y ayuda a esta evolución

- `ChatDependencies`: inicio de dependencias explícitas.
- `app/chat/`: primeras extracciones del runtime.
- contratos tipados en `app/schemas.py`.
- persistencia local de runs.
- tests de contrato.

## Qué queda fuera de `POST /chat` de LOCALES

- `Planner` operativo en el backend principal.
- `PolicyEngine` explícito.
- `ToolRegistry` explícito.
- memoria compartida entre agentes. El historial de conversación del chat tiene un alcance distinto.
- evaluación de pasos internos tipo agent runtime.

## Relacionado

- [[ARCHITECTURE]]
- [[RUNTIME_FLOW]]
- [[TECH_DEBT_AND_RISKS]]
- [[GLOSSARY]]
