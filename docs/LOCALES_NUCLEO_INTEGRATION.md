# Tareas NUCLEO en LOCALES

Esta guía recoge la fase de inventario. En la versión actual también puedes [analizar código y aprobar una edición](REVISION_CODIGO.md) después de obtener el inventario con el lanzador gestionado.

## 1. Qué puedes hacer

Desde el escritorio Linux puedes revisar y aprobar **un inventario de solo lectura**. NUCLEO enumera las rutas relativas y los tamaños de archivos de su propio repositorio. La selección se limita a su raíz registrada y visible. El inventario funciona sin modelo, sin contenidos de archivos y sin ejecutar código del proyecto. El chat sigue usando sus servicios habituales.

## 2. Cómo abrirlo

Coloca los repositorios LOCALES y NUCLEO en carpetas hermanas con sus entornos `.venv`. Sigue primero la [configuración de la sesión gestionada](../README.md#configure-the-managed-session). Si las variables ya están configuradas y el enlace está instalado, usa el siguiente comando.

```bash
locales-run --nucleo
```

El lanzador solicita sin eco una **clave de lectura de NUCLEO** si no has proporcionado `NUCLEO_API_KEY`. Para el perfil `reader`, el servidor necesita la variable `NUCLEO_READER_KEY` al arrancar. El cliente debe presentar ese mismo valor. No hay claves predeterminadas en el código. Evita ponerla en el comando, el repositorio o capturas de pantalla.

Si aparece **Clave rechazada (401)** antes de preparar una tarea, pulsa **Introducir clave**. Introduce la clave de lectura configurada en el servidor, sin comillas, sin `Bearer` y sin escribir la contraseña de Linux. La entrada está oculta. La nueva sesión solo comprueba la disponibilidad y no guarda la clave en disco ni cambia el entorno. Si la terminal tiene una clave antigua exportada, cierra la ventana principal y usa `env -u NUCLEO_API_KEY locales-run --nucleo` para volver a introducirla al arrancar.

Un **403** indica una restricción de acceso. Comprueba el origen local y los permisos. Si ya hay una acción pendiente, se conserva su sesión para consultar la traza y se bloquea el cambio de identidad.

Si el enlace de la terminal no está instalado, ejecuta `./scripts/locales-run --nucleo` desde LOCALES. Se conservan los requisitos de Python, Tk, Bash y `curl` del [escritorio habitual](../README.md#linux-desktop).

1. El lanzador inicia o reutiliza LOCALES en 8000 e intenta habilitar el servicio opcional LocalEsp en 8001. Para este inventario no hace falta LocalEsp, Ollama ni ComfyUI.
2. Con `--nucleo`, inicia NUCLEO en `127.0.0.1:8010` con un único proceso. Si falta el servidor, no hay clave o el puerto ya responde, abre el chat con un aviso y desactiva las tareas. No envía la clave al servicio que ocupa el puerto.
3. Pulsa **Tareas NUCLEO**. La comprobación de disponibilidad de este panel verifica versión, autenticación y recurso. El estado de salud general se puede consultar aparte con `curl --noproxy '*' http://127.0.0.1:8010/health`.
4. Selecciona **NUCLEO**, verifica la ruta mostrada y escoge una profundidad de 1 a 5. Con 1 verás los archivos de la raíz. Pulsa **Preparar inventario**. Revisa la decisión, el alcance, el vencimiento y el identificador de traza. Todavía no se ha ejecutado la lectura.
5. Pulsa **Aprobar y ejecutar** o **Descartar**. El resultado aparece en **Archivos** y el detalle se conserva en **Alcance y detalles**. Si aparece **Resultado parcial**, revisa el límite alcanzado antes de interpretar el listado. La traza es seleccionable para copiarla.
6. Si pierdes conexión, usa **Consultar estado**. El cliente intenta recuperar la misma operación una vez por consulta tras una escritura dudosa. No vuelve a enviar la aprobación. Una referencia perdida al reiniciar no permite averiguar por sí sola si una lectura anterior terminó. Consulta las trazas en disco antes de decidir si preparar otra.
7. Cierra la ventana principal para finalizar los procesos que inició el lanzador. Para volver al comportamiento habitual abre `locales-run` sin la opción. Si exportaste variables de la integración manualmente, ejecuta antes `unset NUCLEO_TASKS_ENABLED NUCLEO_API_KEY NUCLEO_BASE_URL NUCLEO_TIMEOUT_SECONDS`.

## 3. Configuración separada y diagnóstico

El interruptor está apagado por defecto. El lanzador gestionado usa `--nucleo` para activarlo de forma temporal y fija el puerto 8010. Si ya tienes un servidor de confianza, usa el arranque separado. No ejecutes ambas modalidades a la vez.

**Primera terminal** · inicia NUCLEO desde un directorio de estado externo a la raíz analizada. El ejemplo parte de la carpeta de LOCALES y usa el puerto 8010. Elige una clave aleatoria de tu gestor de contraseñas y usa el mismo valor en ambas terminales. La entrada queda oculta.

```bash
repo="$(dirname "$PWD")/NUCLEO"
read -r -s -p "Clave de lectura para el servidor " NUCLEO_READER_KEY
echo
estado="${XDG_STATE_HOME:-$HOME/.local/state}/nucleo"
mkdir -p -m 700 "$estado" && cd "$estado" &&
NUCLEO_READER_KEY="$NUCLEO_READER_KEY" NUCLEO_TASKS_ENABLED=1 "$repo/.venv/bin/python" -B -m uvicorn app.main:app \
  --app-dir "$repo" --host 127.0.0.1 --port 8010 --workers 1 --no-proxy-headers --no-access-log
unset NUCLEO_READER_KEY
```

**Segunda terminal** · inicia el cliente con la dirección local y la clave autorizada.

```bash
export NUCLEO_TASKS_ENABLED=1
export NUCLEO_BASE_URL=http://127.0.0.1:8010
export NUCLEO_TIMEOUT_SECONDS=5
read -r -s -p "Clave de lectura de NUCLEO " NUCLEO_API_KEY
echo
export NUCLEO_API_KEY
locales-run
```

Estas variables proceden del entorno del proceso. `nucleo_client.tasks_enabled` controla la interfaz y `NUCLEO/app/main.py` monta las rutas al arrancar. Se admite solo HTTP directo a `127.0.0.1` con puerto explícito y un tiempo de espera de conexión y lectura superior a cero y de hasta 60 segundos. El cliente de tareas no sigue redirecciones ni usa proxies del entorno.

La raíz se fija en `ProjectInventoryTool` de NUCLEO. La interfaz elige un alias autorizado, sin un campo de ruta libre. El contrato de referencia y los límites exactos están en `../NUCLEO/docs/INVENTORY_V1.md` desde LOCALES. La pantalla muestra los límites recibidos de esa API. Los registros operativos residen fuera de la raíz. Para encontrar una traza sustituye el valor por el identificador de la ventana.

```bash
traza='trace-UUID'
find "${XDG_STATE_HOME:-$HOME/.local/state}/nucleo/inventory" -type f -name "$traza.*"
```

El archivo `.events.jsonl` guarda los estados del recorrido. El JSON contiguo contiene la propuesta de NUCLEO y, cuando corresponde, el resultado del motor. El lanzador gestionado deja el diagnóstico de arranque en `inventory-server.log` del directorio de estado de NUCLEO. Los archivos contienen metadatos de rutas. La limpieza de este historial es manual.

## 4. Prueba repetible

Con el servidor y las variables del arranque separado, después de cerrar el escritorio puedes ejecutar una comprobación que **aprueba una lectura real de nivel 1** y descarta otra. El programa provoca la pérdida de la primera respuesta de aprobación después de que el servicio responda. La consulta de recuperación debe conservar la traza.

```bash
# Desde la raíz de LOCALES
.venv/bin/python -B -m scripts.dev.verify_nucleo
unset NUCLEO_API_KEY NUCLEO_TASKS_ENABLED NUCLEO_BASE_URL NUCLEO_TIMEOUT_SECONDS
```
