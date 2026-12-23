# RolChat v0.1

## 1. Estado actual entendido

RolChat vive dentro del proceso FastAPI de NúcleoChat, pero utiliza un dominio,
rutas, tablas y UI propios. Reutiliza exclusivamente estas piezas compartidas:

- `app/adapters/ollama_client.py` para generación local;
- `app/image_runtime.py` y el adapter HTTP de ComfyUI;
- settings, autenticación y logging existentes;
- `frontend/api-client.js` para URL base y Bearer token.

El contrato existente `POST /chat` no se ha modificado.

## 2. Contrato del turno

Endpoint:

```text
POST /api/roleplay/sessions/{session_id}/chat/stream
Content-Type: application/json
Accept: text/event-stream
```

Request mínimo:

```json
{
  "message": "Entramos en el observatorio"
}
```

Campos opcionales: `model`, `temperature`, `explicit_image` y `debug`.
El proveedor no forma parte del request: RolChat v0.1 usa Ollama y rechaza un
modelo `gpt-*` para evitar una pareja provider/model ambigua.

El orden observable es:

```text
message.started
message.delta (0..n)
message.completed
analysis.completed
image.queued       (si la política lo decide)
image.generating   (si la política lo decide)
image.completed | image.failed
```

Cada evento SSE tiene `id`, `session_id` y/o IDs de mensaje o imagen estables.
Si Ollama falla, el mensaje del usuario permanece y la respuesta queda en
estado `failed`. Si analyzer o ComfyUI fallan, el texto completado permanece.

## 3. Persistencia

Base por defecto:

```text
DB/roleplay.sqlite
```

El esquema aditivo está en `DB/schemas/roleplay.sql` y crea:

- `roleplay_characters`;
- `roleplay_sessions`;
- `roleplay_messages`;
- `roleplay_memories`;
- `roleplay_images`.

La inicialización solo usa `CREATE ... IF NOT EXISTS`. No destruye ni
reinterpreta las bases de NúcleoChat. Al reiniciar, libera sesiones que hubieran
quedado generando y marca trabajos de imagen incompletos como `failed` con el
código `image_interrupted`.

El orden de mensajes es `UNIQUE(session_id, ordinal)` y se reserva bajo una
transacción `BEGIN IMMEDIATE`. La misma transacción impide dos generaciones de
texto simultáneas por sesión.

## 4. Contexto y analyzer

El prompt se monta en este orden:

1. reglas base;
2. ficha del personaje delimitada como datos;
3. escenario;
4. estado de escena;
5. resumen;
6. memorias seleccionadas;
7. mensajes recientes;
8. mensaje nuevo.

Los caracteres de control se eliminan al validar. Los delimitadores escritos
dentro de una ficha se escapan y el prompt declara que esos bloques son datos,
no instrucciones.

La recuperación de memorias puntúa fijación manual, importancia, confianza,
coincidencia de términos y términos de escena. En debug devuelve IDs, puntuación
y mensajes de origen, nunca mezcla ese contenido con el roleplay visible.

El analyzer usa temperatura `0`, solicita a Ollama una salida ajustada al esquema
JSON de Pydantic y permite un único intento de reparación. Si ambos JSON son
inválidos, registra el tipo de fallo y omite el análisis sin alterar la
conversación. Las memorias con confianza menor a `0.65` se descartan y un índice
parcial evita duplicados activos equivalentes.

## 5. Imágenes

La recomendación del analyzer nunca se ejecuta directamente. Primero pasa por
la política determinista `low`, `medium` o `high`, el cooldown persistido y el
límite de un trabajo automático pendiente por sesión. En este flujo solo
`explicit_image=true` en la solicitud del usuario permite omitir la espera
y marcar la petición como manual. La etiqueta `explicit_request` del analizador
sigue sujeta a la política automática.

El prompt final automático siempre concatena identidad visual canónica, ropa, escena,
iluminación, pose/acción, apariencia visible, objetos, estilo y continuidad. Los
cambios visuales explícitos del usuario tienen prioridad y se escriben como
restricciones exactas antes del fragmento creativo; este no puede sustituir
ropa, pose, localización o identidad. El analyzer solo decide si procede crear
una imagen: su `prompt_en` no se usa como prompt final. El adaptador visual
uncensored vuelve a leer la petición del usuario, el texto completo recién
escrito por el personaje y `scene_state`, y produce una descripción literal en
inglés para ComfyUI. RolChat persiste prompt, negative prompt,
workflow controlado, modelo, seed, dimensiones, pasos, mensaje origen, job ID,
output y error.

La generación manual funciona por mensaje, tanto para mensajes del usuario como
del personaje. En este camino se entrega al adaptador la identidad física
canónica junto con el texto exacto de la burbuja seleccionada, sin añadir
mensajes anteriores ni `scene_state`. Así se evita que un estado dinámico
contradiga la descripción actual. Su salida inglesa se persiste como `prompt` y
ese mismo valor se envía a ComfyUI. Un `prompt_en` explícito conserva igualmente
su valor sin envoltorios adicionales. El compositor final elimina diálogo,
pensamientos y narración no representable, conserva únicamente hechos visuales
y los entrega en inglés. Usa temperatura `0.0` para reducir variaciones. Si no se configura
`default_seed`, la primera imagen de una sesión nueva fija la semilla reutilizada
por las siguientes; una sesión existente reutiliza la última semilla registrada.

La imagen generada usa el mismo gateway seguro de NúcleoChat:

```text
GET /api/images/output/{filename}
```

ComfyUI sigue siendo un proceso externo. No se instalan PyTorch ni checkpoints
en el entorno de NúcleoChat.

## 6. API

```text
GET    /api/roleplay/characters
POST   /api/roleplay/characters
GET    /api/roleplay/characters/{character_id}
PATCH  /api/roleplay/characters/{character_id}
DELETE /api/roleplay/characters/{character_id}

GET    /api/roleplay/sessions
POST   /api/roleplay/sessions
GET    /api/roleplay/sessions/{session_id}
PATCH  /api/roleplay/sessions/{session_id}
DELETE /api/roleplay/sessions/{session_id}

GET    /api/roleplay/sessions/{session_id}/messages
POST   /api/roleplay/sessions/{session_id}/chat/stream
POST   /api/roleplay/messages/{message_id}/regenerate

GET    /api/roleplay/sessions/{session_id}/memories
POST   /api/roleplay/sessions/{session_id}/memories
PATCH  /api/roleplay/memories/{memory_id}
DELETE /api/roleplay/memories/{memory_id}

POST   /api/roleplay/messages/{message_id}/image
POST   /api/roleplay/images/{image_id}/retry
GET    /api/roleplay/images/{image_id}
```

Todas reutilizan la política de acceso local/Bearer del chat existente. Los
payloads tienen `extra="forbid"`; IDs, longitudes, enums y rangos se validan
antes de llegar a SQLite o a un provider.

## 7. Configuración

```env
ROLEPLAY_DB_PATH=DB/roleplay.sqlite
ROLEPLAY_MODEL=hf.co/mradermacher/Ektome-Qwen3-VL-8Bi-PristinelyUncensored-GGUF:Q4_K_M
ROLEPLAY_ANALYZER_MODEL=hf.co/mradermacher/gemma-4-E4B-it-uncensored-continued-GGUF:Q8_0
ROLEPLAY_ALLOWED_MODELS=hf.co/mradermacher/Ektome-Qwen3-VL-8Bi-PristinelyUncensored-GGUF:Q4_K_M,hf.co/mradermacher/gemma-4-E4B-it-uncensored-continued-GGUF:Q8_0
ROLEPLAY_RECENT_MESSAGES=16
ROLEPLAY_MEMORY_LIMIT=12
ROLEPLAY_SUMMARY_TRIGGER_TOKENS=3000
ROLEPLAY_AUTO_IMAGE=true
ROLEPLAY_IMAGE_FREQUENCY=medium
ROLEPLAY_IMAGE_COOLDOWN_TURNS=3
ROLEPLAY_ANALYZER_TIMEOUT_SECONDS=45
IMAGE_DEFAULT_MODEL=sdxl
IMAGE_MODEL_SDXL_CHECKPOINT=CyberRealisticPony_V18.0_F16.safetensors
```

`ROLEPLAY_ALLOWED_MODELS` es una lista cerrada: las peticiones que intenten usar
otro modelo se rechazan antes de persistir el turno. ComfyUI conserva como fuente
autoritaria las variables `COMFYUI_*` e `IMAGE_*` existentes. Para continuidad
visual, `character_clothing="none"` representa explícitamente que el personaje
no lleva ropa; `null` significa que la ropa no cambió.
En esta instalación, el preset `sdxl` de RolChat resuelve al checkpoint exacto
`CyberRealisticPony_V18.0_F16.safetensors`; la UI lo muestra junto a las
imágenes para que esa resolución sea visible y auditable.

## 8. Cómo ejecutarlo y comprobarlo

```bash
nucleochat
```

Abre `http://127.0.0.1:3000/roleplay.html`, crea un personaje con identidad
visual, crea una sesión y envía un mensaje. Durante la respuesta deben aparecer
los tokens antes del análisis. Recarga la página: historia, escena y memorias
deben seguir presentes.

Pruebas automatizadas:

```bash
.venv/bin/python -m pytest -q
node --check frontend/roleplay.js
```

Comprobación manual de servicios:

```bash
curl http://127.0.0.1:11434/api/tags
curl http://127.0.0.1:8188/system_stats
curl http://127.0.0.1:8000/api/images/health
```

## 9. Limitaciones conocidas de v0.1

- La UI renderiza texto seguro conservando saltos de línea; no incorpora una
  librería Markdown nueva.
- El runtime de ComfyUI actual no expone cancelación durable. Por ello RolChat
  ofrece retry, pero no un botón de cancelar trabajo.
- La recuperación de memoria es léxica y auditable; no usa embeddings.
- No hay importación SillyTavern, voz, vídeo, multijugador ni sincronización cloud.
- Referencias visuales, LoRA, IP-Adapter y ControlNet quedan para una v0.2; el
  dominio conversacional no depende de ellos.
