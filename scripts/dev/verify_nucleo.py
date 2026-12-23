"""Comprobación de aceptación optativa contra una API local activa.

Desde LOCALES, con el interruptor y la clave en el entorno, ejecutar
python -m scripts.dev.verify_nucleo. Se aprueba un inventario real de nivel 1.
"""

from http.client import HTTPResponse
from unittest.mock import patch
from uuid import uuid4

from nucleo_client import NucleoClient, NucleoError


def main():
    client = NucleoClient.from_env()
    if client is None:
        raise SystemExit("Habilita NUCLEO_TASKS_ENABLED=1 para comprobar el inventario.")
    scope = client.capabilities()
    key = str(uuid4())
    proposal = client.prepare(key, scope["resource"], 1)
    if (proposal["state"] != "PROPOSED" or proposal["root"] != scope["root"]
            or proposal["limits"] != scope["limits"] or proposal["result"] is not None):
        raise SystemExit("NUCLEO no ha confirmado la propuesta esperada.")
    trace = proposal["trace_id"]
    print("Propuesta de inventario", proposal["root"], trace)

    # Dejar que el servidor responda y perder solo la primera respuesta HTTP.
    # El cliente debe consultar la misma solicitud sin volver a aprobar.
    received = []
    read = HTTPResponse.read

    def lose_first_response(response, *args, **kwargs):
        raw = read(response, *args, **kwargs)
        received.append(response.getheader("Content-Type"))
        if len(received) == 1:
            raise TimeoutError("Respuesta perdida para la prueba")
        return raw

    with patch.object(HTTPResponse, "read", lose_first_response):
        done = client.decide(key, trace, True)
    if len(received) != 2 or done["state"] != "EXECUTED" or client.status(key) != done:
        raise SystemExit("La consulta de estado no confirmó la lectura.")
    print("Resultado confirmado", done["trace_id"], done["result"]["count"], "archivos")

    key = str(uuid4())
    pending = client.prepare(key, scope["resource"], 1)
    discarded = client.decide(key, pending["trace_id"], False)
    if discarded["state"] != "REJECTED" or discarded["result"] is not None:
        raise SystemExit("El descarte no quedó confirmado.")
    print("Descarte confirmado", discarded["trace_id"])


if __name__ == "__main__":
    try:
        main()
    except NucleoError as exc:
        raise SystemExit(str(exc)) from None
