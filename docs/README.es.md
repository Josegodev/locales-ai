# NúcleoChat — notas históricas en español

> Esta página conserva las explicaciones técnicas del README anterior sobre la separación del chat, la interfaz y los servicios opcionales. Consulta el [README actual](../README.md) para instalar, configurar claves y comprobar el flujo con NUCLEO. Las rutas que aparecen como código se interpretan desde la raíz de LOCALES.

## Cómo se separó el chat

Durante la reorganización se mantuvieron `POST /chat`, `ChatRequest`, `ChatResponse` y los campos de trazabilidad. El contrato permite distinguir la respuesta del modelo de las decisiones que toma el servidor. Por ejemplo, `retrieval_status` describe la búsqueda, `evidence_used` indica si se utilizó evidencia y `answer_mode` diferencia una respuesta documental, una respuesta habitual y una negativa por falta de evidencia.

### Nueva estructura interna de chat

```text
app/chat/
  __init__.py
  dependencies.py
  service.py
  retrieval.py
  fallback.py
  response_builder.py
```

El código se repartió así.

- `app/chat/dependencies.py`
  - define `ChatDependencies`
  - agrupa dependencias explícitas del flujo de chat
  - elimina la necesidad de mutar globals desde `app/main.py`

- `app/chat/service.py`
  - define `ChatService`
  - actúa como fachada fina de compatibilidad
  - delega en el runtime existente

- `app/chat/retrieval.py`
  - encapsula la fase de retrieval
  - soporta RAG local y remoto
  - devuelve `RetrievalResult`
  - preserva `retrieval_status`, `chunk_ids`, `document_ids`, `source_filenames` y warnings

- `app/chat/fallback.py`
  - encapsula safe refusal y normalización de fallback
  - decide `answer_mode` para casos documentales, estándar o sin evidencia

- `app/chat/response_builder.py`
  - construye el `ChatResponse` final
  - preserva métricas visibles y warnings públicos

- `app/chat_runtime.py`
  - sigue siendo el orquestador temporal
  - aún contiene generación LLM, tool `/creardoc`, persistencia, logging y manejo principal de errores

## Arquitectura de la fase de reorganización

```text
Frontend
  -> FastAPI (`app/main.py`)
  -> ChatService (`app/chat/service.py`)
  -> chat_runtime (`app/chat_runtime.py`)
      -> retrieval (`app/chat/retrieval.py`)
      -> fallback (`app/chat/fallback.py`)
      -> response_builder (`app/chat/response_builder.py`)
      -> llm_client / adapters
      -> document_context (SQLite) o rag_client (HTTP)
      -> create_document_tool
      -> observability / save_chat_run
```

Estas son las piezas que intervienen.

- `app/main.py`
  - gateway FastAPI
  - CORS
  - auth
  - construcción explícita de `ChatDependencies` y `ChatService`

- `app/chat_runtime.py`
  - orquestación de chat
  - no debe considerarse todavía completamente modular

- `DB/chunks/document_context.py`
  - motor RAG local sobre SQLite

- `app/rag_client.py`
  - cliente del RAG remoto

- `app/tools/create_document.py`
  - herramienta para generar y guardar documentos

## Rutas de referencia

### Rutas principales

- `GET /health`
- `GET /`
- `POST /chat`
- `GET /api/models/chat`
- `GET /api/chat/options`

### Trazas y ejecuciones

- `GET /api/traces/chat`
- `POST /api/traces/chat/reset`
- `GET /api/chat/runs`
- `GET /api/chat-runs`
- `GET /api/chat-runs/stats`
- `GET /api/chat-runs/{trace_id}`

### Evaluaciones y métricas

- `GET /api/evals/chat`
- `GET /api/evals/runs`
- `POST /api/evals/chat/run`
- `GET /api/runs`
- `GET /api/runs/summary`
- `GET /api/runs/timeseries`
- `GET /api/runs/operational-stats`
- `GET /api/runs/by-model/{model_name}`

### Compatibilidad

- hoy conviven `GET /api/chat/runs` y `GET /api/chat-runs`
- esto mantiene compatibilidad, pero es una zona de drift que conviene vigilar

## Uso del escritorio y del lanzador web

Las guías de [inventario](LOCALES_NUCLEO_INTEGRATION.md) y [revisión de código](REVISION_CODIGO.md) conservan los nombres en español de los controles y los pasos para recuperar una traza.

El botón **Recursos** abre un panel local. Muestra CPU, RAM, GPU, VRAM, consumo de memoria por componente y los modelos cargados en Ollama. Consulta `GET /api/ps` de Ollama y utiliza `nvidia-smi` cuando está disponible.

El lanzador web `./scripts/nucleochat` es independiente de `./scripts/locales-run`. Reúne servicios de inferencia, API y frontend, y puede escuchar en todas las interfaces de red. Para comprobar los servicios sin arrancarlos, ejecuta `./scripts/nucleochat --check`. Para una prueba local, utiliza los comandos de la [guía principal](../README.md#chat-and-web-ui), que limitan la escucha a la propia máquina.

## RolChat v0.1

RolChat es una experiencia separada para roleplay que reutiliza Ollama y
ComfyUI sin mezclar fichas, sesiones ni memorias con NúcleoChat.

Con el backend y el frontend iniciados, abre la siguiente dirección.

```text
http://127.0.0.1:3000/roleplay.html
```

Sus rutas usan exclusivamente el prefijo `/api/roleplay` y sus datos se
guardan en `DB/roleplay.sqlite`. La respuesta visible llega por eventos enviados desde el servidor (SSE).
El análisis y la imagen se procesan después de completar el mensaje.

La configuración, contratos, eventos y prueba manual están detallados en
[la guía de RolChat](ROLCHAT_V0.1.md).

## Generación local de imágenes

LOCALES usa ComfyUI como un servicio local independiente. FastAPI no carga modelos
de diffusion, no instala PyTorch y no descarga checkpoints. El flujo sigue este recorrido.

```text
cliente -> POST /api/images/generate -> image_runtime -> ComfyUI HTTP API
```

### 1. Instalar y arrancar ComfyUI por separado

Sigue la instalación oficial de ComfyUI fuera de este repositorio y arráncalo,
normalmente en `http://127.0.0.1:8188`. Instala manualmente el checkpoint que
quieras usar en el directorio de modelos de ComfyUI.

La integración controla los flujos de generación. FLUX y SDXL se cargan mediante
`CheckpointLoaderSimple`. El modelo `anime` se carga desde una carpeta Diffusers
mediante `DiffusersLoader`. En ambos casos, LOCALES decide el loader y no acepta
workflows ni rutas enviados por el cliente.

### 2. Configurar LOCALES

Adapta las siguientes variables de `.env` a tu instalación.

```env
COMFYUI_BASE_URL=http://127.0.0.1:8188
COMFYUI_TIMEOUT_SECONDS=180
COMFYUI_OUTPUT_DIR=
IMAGE_RUNS_PATH=IMAGE_RUNS
IMAGE_DEFAULT_MODEL=sdxl
IMAGE_DEFAULT_WIDTH=1024
IMAGE_DEFAULT_HEIGHT=1024
IMAGE_DEFAULT_STEPS=25
IMAGE_PROMPT_MODEL=etiqueta_de_tu_modelo_local
IMAGE_MODEL_FLUX_CHECKPOINT=nombre_exacto_del_checkpoint.safetensors
IMAGE_MODEL_SDXL_CHECKPOINT=nombre_exacto_del_checkpoint_sdxl.safetensors
IMAGE_MODEL_ANIME_CHECKPOINT=anything-v5
```

`COMFYUI_OUTPUT_DIR` continúa siendo opcional. El gateway recupera las imágenes
mediante la API HTTP `/view` de ComfyUI y nunca expone una ruta interna. Si
FastAPI se ejecuta con Docker Compose, el servicio usa
`http://host.docker.internal:8188` para alcanzar ComfyUI en el host.

### 3. Comprobar salud y modelos

Comprueba el estado de ambos servicios tras el arranque.

```bash
curl http://127.0.0.1:8000/api/images/health
curl http://127.0.0.1:8000/api/models/image
```

El catálogo distingue `configured` (hay mapping en `.env`) de `available` (el
checkpoint aparece realmente en ComfyUI). Si ComfyUI está apagado, el catálogo
conserva la configuración y marca su estado como `unavailable`.

### 4. Generar una imagen

```bash
curl -X POST http://127.0.0.1:8000/api/images/generate \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "industrial cyberpunk refinery at night",
    "model": "flux",
    "width": 1024,
    "height": 1024,
    "steps": 25,
    "seed": 42
  }'
```

La respuesta incluye `trace_id`, seed, dimensiones, tiempo y nombre de archivo.
Los metadatos se guardan en `IMAGE_RUNS`. La imagen generada permanece en el
directorio de salida de ComfyUI.

Desde NúcleoChat, el mismo flujo se inicia con un comando explícito.

```text
/imagen un pequeño robot reparando una tubería industrial
```

En el frontend web este comando se ejecuta en dos fases ordenadas. Primero se
envía la descripción al modelo de texto y su respuesta se muestra en el chat.
Solo después de recibir una respuesta textual válida se ejecuta `/imagen` y se
envía el prompt visual a ComfyUI. Si ComfyUI falla, la respuesta de texto ya
mostrada se conserva.

Para generar con Anything V5 en formato anime, utiliza el siguiente comando.

```text
/anime una heroína explorando una ciudad futurista de noche
```

`/anime` fija el modelo `anime` y genera a 512x512, el tamaño base adecuado para
esta familia de modelos. `/imagen` mantiene el modelo y dimensiones generales
configurados en `.env`.

El prompt se adapta al inglés mediante el modelo Ollama configurado en
`IMAGE_PROMPT_MODEL` y el chat devuelve una URL del gateway para descargar el resultado.

```text
GET /api/images/output/{filename}
```

## Validación del cambio interno

Las pruebas específicas de esta separación cubren la fachada de chat, la recuperación documental, la respuesta sin evidencia y la construcción de la respuesta pública. Con el entorno de desarrollo activado, ejecútalas desde la raíz de LOCALES.

```bash
python -m pytest -q tests/test_chat_service.py tests/test_chat_retrieval.py \
  tests/test_chat_fallback.py tests/test_chat_response_builder.py
```

La escritura de trazas se intenta después de una petición de chat. Un fallo de persistencia puede dejar una respuesta válida sin su registro en disco. Comprueba este caso en [las pruebas de observabilidad](../tests/test_chat_run_observability.py).

## Referencias

- [Contrato de la reorganización del chat](contracts/chat_runtime_refactor_contract.md)
- [Servicio remoto de recuperación documental](remote_rag_service.md)
- [Archivo de la integración con Telegram](archive/telegram_legacy_runtime.md)
- [Contratos del sistema](CRITICAL_CONTRACTS.md)
