# Revisar y modificar código de NUCLEO

## 1. Qué puedes hacer

El escritorio de LOCALES permite elegir **un archivo Python de NUCLEO** y pedir al modelo local una explicación o un cambio concreto. NUCLEO verifica el permiso, lee el archivo, valida la propuesta y conserva la versión anterior si apruebas la escritura. El modelo no recibe acceso directo al disco.

## 2. Cómo abrir la aplicación

Cierra la ventana principal de una versión anterior para que el lanzador libere el puerto 8010. Configura la [sesión gestionada desde la raíz de LOCALES](../README.md#configure-the-managed-session). Con las variables ya definidas y el enlace instalado, usa uno de estos dos modos desde cualquier carpeta.

| Objetivo | Comando | Perfil |
| --- | --- | --- |
| Analizar un archivo | `locales-run --nucleo` | `reader` o `admin` |
| Analizar, proponer y aplicar cambios | `locales-run --nucleo --editar` | `admin` para editar |

El comando `locales-run` sigue abriendo el chat. La opción de código requiere el arranque gestionado, que genera una sesión temporal compartida con NUCLEO. El servidor manual de la fase anterior mantiene su inventario independiente.

Si tu terminal ya contiene una antigua `NUCLEO_API_KEY` de lectura, fuerza la pregunta de la clave de administrador para este arranque.

```bash
env -u NUCLEO_API_KEY locales-run --nucleo --editar
```

Para editar, el servidor necesita `NUCLEO_ADMIN_KEY` al arrancar. El cliente proporciona ese mismo valor mediante `NUCLEO_API_KEY` o desde la pregunta del lanzador. Si también configuras `NUCLEO_READER_KEY`, utiliza una clave distinta. La opción `--editar` por sí sola no concede permisos. La entrada queda oculta. No escribas la clave en el chat ni en el objetivo de revisión.

## 3. Primer análisis

1. Arranca Ollama local y selecciona en la ventana principal un modelo de texto instalado. Las pruebas utilizaron `qwen2.5-coder:7b`.
2. En **Tareas NUCLEO** selecciona el repositorio y la profundidad. Usa 3 para `app/runtime/orchestrator.py`, 4 para `app/tools/local/echo_tool.py` o 2 para las pruebas de `tests/`. Si el inventario alcanza las 500 entradas, el resultado es parcial.
3. Pulsa **Preparar inventario** y revisa el alcance. Pulsa **Aprobar y ejecutar**. Esta aprobación solo cubre la enumeración de nombres y tamaños.
4. En **Archivos**, selecciona `app/runtime/orchestrator.py` y pulsa **Revisar código**. Comprueba el nombre del archivo y el modelo local.
5. Escribe «Explica cómo AgentRuntime aplica la política y valida las aprobaciones. Indica una mejora en el manejo de errores» y pulsa **Analizar**.

La pestaña **Análisis del modelo** muestra una interpretación del código, que conviene contrastar con el archivo y sus pruebas. Esta acción no modifica el proyecto.

## 4. Primera edición supervisada

Con el modo de edición y el perfil `admin`, selecciona `app/tools/local/echo_tool.py` y abre **Revisar código**. Una petición pequeña para probar es «Mejora la descripción de EchoTool en español. Cambia únicamente la cadena de description».

1. Pulsa **Proponer cambio**. Se enviará a Ollama el archivo elegido junto con la instrucción.
2. Revisa **Cambios propuestos**. Las líneas rojas con `-` se retiran y las verdes con `+` se incorporan. La comparación la calcula NUCLEO a partir de los dos textos.
3. **Descartar** termina la propuesta sin escribir. Para guardar, pulsa **Aplicar cambio** y confirma el nombre del archivo en el diálogo. Cancelar ese diálogo mantiene la propuesta pendiente.
4. Tras la escritura, copia la **Traza** y la ruta de **Copia original**. Revisa el archivo y sus pruebas antes de reiniciar NUCLEO para cargarlo.

El servidor acepta propuestas de cinco minutos. Si el archivo cambia entre la revisión y la confirmación, NUCLEO detiene el cambio y debes solicitar una revisión actualizada. Si la respuesta se pierde, usa **Consultar estado**. El cliente intenta recuperar la misma traza sin repetir la aprobación. Al cerrar la ventana secundaria, una propuesta pendiente se puede volver a abrir mediante **Volver a la revisión**.

## 5. Límites y permisos

- Para analizar, se admiten archivos Python UTF-8 existentes, de hasta 32 KiB, incluidos en un inventario aprobado de `app/` o `tests/`. Se omiten rutas sensibles, enlaces y contenido que coincida con los filtros de credenciales. Comprueba que el fichero elegido no contiene datos privados que no deban procesarse.
- La escritura inicial se limita a `app/tools/local/echo_tool.py`, `disk_info_tool.py` y `system_info_tool.py` de la misma carpeta y a `tests/test_*.py` directamente dentro de `tests/`. Se mantienen los filtros de acceso. El orquestador y la política se pueden analizar, pero están protegidos frente a escrituras.
- Cada propuesta cambia un solo fragmento identificable, con un máximo de 120 líneas y 8192 bytes sumando altas y bajas. NUCLEO compila la propuesta para comprobar su sintaxis, sin ejecutarla. No ejecuta pruebas, cambios Git ni reinicios automáticos.
- La revisión consulta el modelo seleccionado en Ollama local en `127.0.0.1:11434`. Requiere un modelo de texto con pesos locales verificables. No descarga modelos ni utiliza servicios de respaldo. Si falta un modelo, la respuesta es inválida o el fragmento es ambiguo, revisa el mensaje y prueba una instrucción más específica.
- El inventario conserva `inventory.v1`. La revisión usa el contrato documentado en `docs/CODE_REVIEW_V1.md` del repositorio hermano NUCLEO. El servidor vuelve a validar el alcance y la política en el momento de guardar. La autoridad de escritura nunca procede del texto generado.

## 6. Verificación y recuperación

El directorio privado `${XDG_STATE_HOME:-$HOME/.local/state}/nucleo/inventory/<arranque>/` guarda el registro `<traza>.code.jsonl` y, si se preparó la escritura, `<traza>.original`. La copia contiene texto fuente y debe conservarse en privado. Los registros de estado excluyen la instrucción, la explicación y el texto del cambio.

Para comparar una copia con la versión actual, desde la raíz de NUCLEO sustituye la ruta de ejemplo por la que muestra el panel.

```bash
# Desde la raíz de NUCLEO
original='/ruta/mostrada/en/Copia original'
diff -u -- "$original" app/tools/local/echo_tool.py
```

Si quieres deshacer ese cambio, comprueba primero que la copia pertenece al archivo correcto y que no hay ediciones posteriores que necesites conservar. Usa el editor para restaurar el fragmento revisado desde la copia. El reemplazo conserva los permisos básicos y evita una escritura parcial. No bloquea otros editores ni garantiza preservar ACL, grupo o atributos extendidos.

## 7. Registro histórico de validación

Se usaron copias aisladas de los árboles de trabajo con sus intérpretes originales y `python -B -m pytest -q -p no:cacheprovider --tb=short -W error`. Ruff pasó en LOCALES y en los módulos Python modificados de NUCLEO. También se verificaron `bash -n scripts/locales-run` y `git diff --check`.

| Proyecto | Línea base | Resultado | Subpruebas finales |
| --- | ---: | ---: | ---: |
| LOCALES | 347 | 357 | 34 |
| NUCLEO | 154 | 224 | 25 |

El panel Tk automatizado con un servidor local temporal y Qwen leyó el `orchestrator.py` del repositorio real y obtuvo `ANALYZED` sin modificarlo. Una primera respuesta del modelo había sido inválida y se rechazó. Se acotó la extensión solicitada para el análisis. En una copia independiente de NUCLEO se probó la edición de `echo_tool.py` mediante el panel, con el mismo modelo local. Se simularon las respuestas negativa y afirmativa del diálogo de confirmación. Se verificaron la escritura única, el estado `APPLIED`, la igualdad exacta del respaldo y el rechazo de otra sesión. Ninguna propuesta generada se aplicó al código real durante estas pruebas.

Las pruebas de regresión cubren además denegación por rol, caducidad, cambios externos, sintaxis incorrecta, enlaces, límites, repetición de confirmaciones, pérdida de respuesta y aislamiento del transporte local.
