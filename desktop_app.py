"""Cliente de escritorio Linux para NúcleoChat y el RAG opcional de LocalEsp."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Any
from urllib.parse import urlparse

import requests

from nucleo_client import tasks_enabled
from resource_monitor import ResourceMonitor, bytes_label


DEFAULT_BACKEND_URL = "http://127.0.0.1:8000"
DEFAULT_LOCALESP_BACKEND_URL = "http://127.0.0.1:8001"
CHAT_MODE_NUCLEO = "nucleo"
CHAT_MODE_LOCALESP = "localesp"
CHAT_MODE_LABELS = {
    CHAT_MODE_NUCLEO: "Chat local (LOCALES)",
    CHAT_MODE_LOCALESP: "RAG LocalEsp",
}
CHAT_MODE_VALUES = {label: mode for mode, label in CHAT_MODE_LABELS.items()}


class DesktopApiError(RuntimeError):
    """Error legible producido al comunicarse con el backend."""


def normalize_backend_url(value: str) -> str:
    """Valida y normaliza la URL base antes de realizar peticiones."""
    normalized = value.strip().rstrip("/")
    parsed = urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("La URL del backend debe comenzar por http:// o https://")
    if parsed.query or parsed.fragment:
        raise ValueError("La URL del backend no debe contener parámetros ni fragmentos")
    return normalized


def ollama_models_from_response(payload: Any) -> list[str]:
    """Extrae modelos Ollama y sitúa primero el predeterminado del backend."""
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise DesktopApiError("El backend devolvió una lista de modelos inválida")

    items = payload.get("items")
    if not isinstance(items, list):
        raise DesktopApiError("El backend no devolvió el campo 'items'")

    models: dict[str, bool] = {}
    for item in items:
        if not isinstance(item, dict) or item.get("provider") != "ollama":
            continue
        model = item.get("model")
        if isinstance(model, str) and model.strip():
            normalized_model = model.strip()
            models[normalized_model] = models.get(normalized_model, False) or item.get("is_default") is True

    return sorted(models, key=lambda model: (not models[model], model.casefold()))


def build_chat_payload(
    message: str,
    model: str,
    chat_mode: str = CHAT_MODE_NUCLEO,
) -> dict[str, Any]:
    """Construye la petición mínima del runtime seleccionado."""
    normalized_message = message.strip()
    normalized_model = model.strip()
    if not normalized_message:
        raise ValueError("Escribe un mensaje antes de enviarlo")
    if not normalized_model:
        raise ValueError("Selecciona un modelo Ollama")
    common_payload = {
        "message": normalized_message,
        "provider": "ollama",
        "model": normalized_model,
        "temperature": 0.2,
    }
    if chat_mode == CHAT_MODE_NUCLEO:
        return {
            **common_payload,
            "use_rag": False,
            "conversation_window": 0,
        }
    if chat_mode == CHAT_MODE_LOCALESP:
        return {
            **common_payload,
            "use_graph_rag": True,
            "include_rag_debug": False,
            "graph_top_k": 5,
            "graph_retriever": "auto",
        }
    raise ValueError("Selecciona un modo de chat válido")


def _api_error_message(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"El backend devolvió HTTP {response.status_code}"

    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, dict):
        message = detail.get("message") or detail.get("code")
        if isinstance(message, str) and message.strip():
            return message.strip()
    if isinstance(detail, str) and detail.strip():
        return detail.strip()
    return f"El backend devolvió HTTP {response.status_code}"


class BackendClient:
    """Cliente HTTP mínimo de los dos contratos usados por la ventana."""

    def __init__(
        self,
        base_url: str,
        localesp_base_url: str = DEFAULT_LOCALESP_BACKEND_URL,
    ) -> None:
        self.base_url = normalize_backend_url(base_url)
        self.localesp_base_url = normalize_backend_url(localesp_base_url)

    def list_ollama_models(self) -> list[str]:
        try:
            response = requests.get(f"{self.base_url}/api/models/chat", timeout=10)
        except requests.RequestException as exc:
            raise DesktopApiError(
                "No se pudo conectar con NúcleoChat. Comprueba que FastAPI está iniciado."
            ) from exc
        if response.status_code != 200:
            raise DesktopApiError(_api_error_message(response))
        try:
            payload = response.json()
        except ValueError as exc:
            raise DesktopApiError("El backend devolvió JSON inválido") from exc
        return ollama_models_from_response(payload)

    def send_message(
        self,
        message: str,
        model: str,
        chat_mode: str = CHAT_MODE_NUCLEO,
    ) -> dict[str, Any]:
        payload = build_chat_payload(message, model, chat_mode)
        if chat_mode == CHAT_MODE_NUCLEO:
            target_url = f"{self.base_url}/chat"
            service_name = "NúcleoChat"
        elif chat_mode == CHAT_MODE_LOCALESP:
            target_url = f"{self.localesp_base_url}/chat"
            service_name = "LocalEsp"
        else:
            raise ValueError("Selecciona un modo de chat válido")
        try:
            response = requests.post(
                target_url,
                json=payload,
                timeout=120,
            )
        except requests.Timeout as exc:
            raise DesktopApiError("El modelo agotó el tiempo de respuesta") from exc
        except requests.RequestException as exc:
            raise DesktopApiError(f"Se perdió la conexión con {service_name}") from exc
        if response.status_code != 200:
            raise DesktopApiError(_api_error_message(response))
        try:
            data = response.json()
        except ValueError as exc:
            raise DesktopApiError("El backend devolvió JSON inválido") from exc
        answer = data.get("answer") if isinstance(data, dict) else None
        if not isinstance(answer, str) or not answer.strip():
            raise DesktopApiError("El backend devolvió una respuesta vacía")
        return {**data, "_desktop_chat_mode": chat_mode}


class NucleoDesktopApp:
    """Ventana nativa para los servicios locales de chat."""

    def __init__(self, root: tk.Tk, backend_url: str, localesp_backend_url: str) -> None:
        self.root = root
        self.client = BackendClient(backend_url, localesp_backend_url)
        self.model_var = tk.StringVar()
        self.chat_mode_var = tk.StringVar(value=CHAT_MODE_LABELS[CHAT_MODE_NUCLEO])
        self.status_var = tk.StringVar(value="Conectando con NúcleoChat…")
        self.resource_window: ResourceWindow | None = None

        root.title("NúcleoChat · Ollama")
        root.geometry("900x680")
        root.minsize(620, 480)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        header = ttk.Frame(root, padding=(16, 14, 16, 8))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)

        ttk.Label(header, text="Modelo Ollama:").grid(row=0, column=0, padx=(0, 8))
        self.model_select = ttk.Combobox(
            header,
            textvariable=self.model_var,
            state="disabled",
            width=42,
        )
        self.model_select.grid(row=0, column=1, sticky="ew")
        self.refresh_button = ttk.Button(header, text="Actualizar", command=self.refresh_models)
        self.refresh_button.grid(row=0, column=2, padx=(8, 0))
        self.resources_button = ttk.Button(header, text="Recursos", command=self.open_resources)
        self.resources_button.grid(row=0, column=3, padx=(8, 0))
        self.tasks_window = None
        if tasks_enabled():
            self.tasks_button = ttk.Button(header, text="Tareas NUCLEO", command=self.open_tasks)
            self.tasks_button.grid(row=1, column=2, columnspan=2, padx=(8, 0), pady=(10, 0), sticky="ew")

        ttk.Label(header, text="Modo:").grid(row=1, column=0, padx=(0, 8), pady=(10, 0))
        modes = tuple(CHAT_MODE_LABELS.values())
        if os.getenv("LOCALESP_ENABLED", "true") != "true":
            modes = (CHAT_MODE_LABELS[CHAT_MODE_NUCLEO],)
        self.chat_mode_select = ttk.Combobox(
            header,
            textvariable=self.chat_mode_var,
            values=modes,
            state="readonly",
            width=42,
        )
        self.chat_mode_select.grid(row=1, column=1, sticky="ew", pady=(10, 0))
        self.chat_mode_select.bind("<<ComboboxSelected>>", self._chat_mode_changed)

        self.transcript = scrolledtext.ScrolledText(
            root,
            wrap=tk.WORD,
            state=tk.DISABLED,
            padx=14,
            pady=14,
            font=("Sans", 11),
        )
        self.transcript.grid(row=1, column=0, sticky="nsew", padx=16, pady=8)
        self.transcript.tag_configure("user", foreground="#1f5f99", spacing1=10, spacing3=8)
        self.transcript.tag_configure("assistant", foreground="#236b3d", spacing1=10, spacing3=8)
        self.transcript.tag_configure("error", foreground="#a12622", spacing1=10, spacing3=8)

        composer = ttk.Frame(root, padding=(16, 8, 16, 8))
        composer.grid(row=2, column=0, sticky="ew")
        composer.columnconfigure(0, weight=1)
        self.message_input = tk.Text(composer, height=4, wrap=tk.WORD, font=("Sans", 11))
        self.message_input.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.send_button = ttk.Button(composer, text="Enviar", command=self.send_message, state=tk.DISABLED)
        self.send_button.grid(row=0, column=1, sticky="ns")

        ttk.Label(root, textvariable=self.status_var, anchor="w", padding=(16, 4, 16, 12)).grid(
            row=3,
            column=0,
            sticky="ew",
        )
        self.message_input.bind("<Control-Return>", self._send_from_keyboard)
        self.refresh_models()

    def _run_in_background(self, operation, on_success) -> None:
        def worker() -> None:
            try:
                result = operation()
            except Exception as exc:
                error_message = str(exc)
                self.root.after(0, lambda: self._show_error(error_message))
            else:
                self.root.after(0, lambda: on_success(result))

        threading.Thread(target=worker, daemon=True).start()

    def refresh_models(self) -> None:
        self.status_var.set("Consultando modelos instalados…")
        self.refresh_button.configure(state=tk.DISABLED)
        self.model_select.configure(state="disabled")
        self.send_button.configure(state=tk.DISABLED)
        self._run_in_background(self.client.list_ollama_models, self._models_loaded)

    def _models_loaded(self, models: list[str]) -> None:
        self.refresh_button.configure(state=tk.NORMAL)
        if not models:
            self.model_select.configure(values=(), state="disabled")
            self.model_var.set("")
            self.status_var.set("Ollama no tiene modelos instalados")
            return
        self.model_select.configure(values=models, state="readonly")
        if self.model_var.get() not in models:
            self.model_var.set(models[0])
        self.send_button.configure(state=tk.NORMAL)
        self.status_var.set(f"{len(models)} modelo(s) Ollama disponible(s)")
        self.message_input.focus_set()

    def send_message(self) -> None:
        chat_mode = CHAT_MODE_VALUES.get(self.chat_mode_var.get(), "")
        try:
            payload = build_chat_payload(
                self.message_input.get("1.0", tk.END),
                self.model_var.get(),
                chat_mode,
            )
        except ValueError as exc:
            messagebox.showwarning("Mensaje incompleto", str(exc), parent=self.root)
            return

        self._append_message("Tú", payload["message"], "user")
        self.message_input.delete("1.0", tk.END)
        self.send_button.configure(state=tk.DISABLED)
        self.model_select.configure(state="disabled")
        self.chat_mode_select.configure(state="disabled")
        destination = CHAT_MODE_LABELS[chat_mode]
        self.status_var.set(f"{destination}: generando con {payload['model']}…")
        self._run_in_background(
            lambda: self.client.send_message(payload["message"], payload["model"], chat_mode),
            self._answer_loaded,
        )

    def _answer_loaded(self, data: dict[str, Any]) -> None:
        self._append_message("Asistente", data["answer"].strip(), "assistant")
        self.model_select.configure(state="readonly")
        self.chat_mode_select.configure(state="readonly")
        self.send_button.configure(state=tk.NORMAL)
        latency = data.get("latency_ms")
        suffix = f" · {latency} ms" if isinstance(latency, int) else ""
        chat_mode = data.get("_desktop_chat_mode", CHAT_MODE_NUCLEO)
        retrieval_status = data.get("retrieval_status")
        retrieval_suffix = f" · RAG {retrieval_status}" if retrieval_status else ""
        self.status_var.set(
            f"{CHAT_MODE_LABELS.get(chat_mode, 'Chat')} · "
            f"{data.get('model', self.model_var.get())}{suffix}{retrieval_suffix}"
        )
        self.message_input.focus_set()

    def _show_error(self, message: str) -> None:
        self.refresh_button.configure(state=tk.NORMAL)
        if self.model_select.cget("values"):
            self.model_select.configure(state="readonly")
            self.chat_mode_select.configure(state="readonly")
            self.send_button.configure(state=tk.NORMAL)
        self.status_var.set(message)
        self._append_message("Error", message, "error")

    def _append_message(self, author: str, text: str, tag: str) -> None:
        self.transcript.configure(state=tk.NORMAL)
        self.transcript.insert(tk.END, f"{author}\n", tag)
        self.transcript.insert(tk.END, f"{text}\n")
        self.transcript.configure(state=tk.DISABLED)
        self.transcript.see(tk.END)

    def _send_from_keyboard(self, _event) -> str:
        if str(self.send_button.cget("state")) != str(tk.DISABLED):
            self.send_message()
        return "break"

    def _chat_mode_changed(self, _event=None) -> None:
        self.status_var.set(f"Modo seleccionado: {self.chat_mode_var.get()}")

    def open_tasks(self) -> None:
        from nucleo_client import NucleoClient, NucleoError
        from nucleo_tasks import InventoryWindow

        if self.tasks_window is not None:
            self.tasks_window.show()
            return
        try:
            client = NucleoClient.from_env()
        except NucleoError as exc:
            messagebox.showerror("Tareas NUCLEO", str(exc), parent=self.root)
            return
        if client is not None:
            self.tasks_window = InventoryWindow(self.root, client, self.model_var)

    def open_resources(self) -> None:
        if self.resource_window is not None and self.resource_window.window.winfo_exists():
            self.resource_window.window.lift()
            self.resource_window.window.focus_force()
            return
        self.resource_window = ResourceWindow(self.root, on_close=self._resource_window_closed)

    def _resource_window_closed(self) -> None:
        self.resource_window = None


class ResourceWindow:
    """Panel gráfico de recursos locales actualizado periódicamente."""

    REFRESH_MS = 2000

    def __init__(self, parent: tk.Tk, *, on_close=None) -> None:
        self.parent = parent
        self.on_close = on_close
        self.window = tk.Toplevel(parent)
        self.window.title("NUCLEO · Recursos del sistema")
        self.window.geometry("920x650")
        self.window.minsize(720, 520)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.monitor = ResourceMonitor(os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
        self._closed = False
        self._refreshing = False

        self.cpu_var = tk.StringVar(value="CPU: tomando muestra…")
        self.ram_var = tk.StringVar(value="RAM: tomando muestra…")
        self.gpu_var = tk.StringVar(value="GPU: tomando muestra…")
        self.vram_var = tk.StringVar(value="VRAM: tomando muestra…")
        self.warning_var = tk.StringVar(value="")

        summary = ttk.Frame(self.window, padding=14)
        summary.pack(fill=tk.X)
        for column in (0, 1):
            summary.columnconfigure(column, weight=1)
        for index, variable in enumerate((self.cpu_var, self.ram_var, self.gpu_var, self.vram_var)):
            ttk.Label(summary, textvariable=variable, anchor="center", relief="groove", padding=12).grid(
                row=index // 2,
                column=index % 2,
                sticky="ew",
                padx=4,
                pady=4,
            )

        ttk.Label(self.window, text="Consumo de RAM por componente", padding=(14, 8, 14, 4)).pack(
            fill=tk.X
        )
        self.component_table = ttk.Treeview(
            self.window,
            columns=("component", "processes", "ram"),
            show="headings",
            height=4,
        )
        self.component_table.heading("component", text="Componente")
        self.component_table.heading("processes", text="Procesos")
        self.component_table.heading("ram", text="RAM")
        self.component_table.column("component", width=280)
        self.component_table.column("processes", width=100, anchor="center")
        self.component_table.column("ram", width=160, anchor="e")
        self.component_table.pack(fill=tk.X, padx=14)

        ttk.Label(self.window, text="Modelos cargados en Ollama", padding=(14, 12, 14, 4)).pack(
            fill=tk.X
        )
        self.model_table = ttk.Treeview(
            self.window,
            columns=("model", "total", "vram", "ram", "context"),
            show="headings",
            height=7,
        )
        for column, title in (
            ("model", "Modelo"),
            ("total", "Tamaño cargado"),
            ("vram", "VRAM"),
            ("ram", "RAM estimada"),
            ("context", "Contexto"),
        ):
            self.model_table.heading(column, text=title)
        self.model_table.column("model", width=260)
        for column in ("total", "vram", "ram", "context"):
            self.model_table.column(column, width=130, anchor="e")
        self.model_table.pack(fill=tk.BOTH, expand=True, padx=14)

        footer = ttk.Frame(self.window, padding=14)
        footer.pack(fill=tk.X)
        ttk.Label(footer, textvariable=self.warning_var, foreground="#a12622").pack(
            side=tk.LEFT, fill=tk.X, expand=True
        )
        ttk.Button(footer, text="Actualizar ahora", command=self.refresh).pack(side=tk.RIGHT)
        self.refresh()

    def refresh(self) -> None:
        if self._closed or self._refreshing:
            return
        self._refreshing = True

        def worker() -> None:
            try:
                snapshot = self.monitor.collect()
            except Exception as exc:
                error_message = str(exc)
                self.parent.after(0, lambda: self._render_error(error_message))
            else:
                self.parent.after(0, lambda: self._render(snapshot))

        threading.Thread(target=worker, daemon=True).start()

    def _render(self, snapshot: dict[str, Any]) -> None:
        if self._closed:
            return
        self._refreshing = False
        cpu = snapshot.get("cpu_percent")
        self.cpu_var.set(f"CPU: {cpu:.1f}%" if isinstance(cpu, float) else "CPU: calculando…")

        memory_used = snapshot.get("memory_used_bytes")
        memory_total = snapshot.get("memory_total_bytes")
        memory_percent = 100 * memory_used / memory_total if memory_total else 0
        self.ram_var.set(
            f"RAM: {memory_percent:.1f}% · {bytes_label(memory_used)} / {bytes_label(memory_total)}"
        )

        gpu = snapshot.get("gpu", {})
        if gpu.get("available"):
            self.gpu_var.set(
                f"GPU {gpu['name']}: {gpu['utilization_percent']:.0f}% · "
                f"{gpu['temperature_c']:.0f} °C · {gpu['power_w']:.1f} W"
            )
            self.vram_var.set(
                f"VRAM: {bytes_label(gpu['memory_used_bytes'])} / "
                f"{bytes_label(gpu['memory_total_bytes'])}"
            )
        else:
            self.gpu_var.set("GPU: no disponible")
            self.vram_var.set("VRAM: no disponible")

        self._replace_rows(
            self.component_table,
            [
                (item["name"], item["processes"], bytes_label(item["rss_bytes"]))
                for item in snapshot.get("components", [])
            ],
        )
        self._replace_rows(
            self.model_table,
            [
                (
                    item["name"],
                    bytes_label(item["size"]),
                    bytes_label(item["size_vram"]),
                    bytes_label(item["ram_estimated"]),
                    item["context_length"] if isinstance(item["context_length"], int) else "n/d",
                )
                for item in snapshot.get("models", [])
            ],
        )
        warnings = snapshot.get("warnings", [])
        self.warning_var.set(" · ".join(warnings[:2]))
        self.window.after(self.REFRESH_MS, self.refresh)

    def _render_error(self, message: str) -> None:
        if self._closed:
            return
        self._refreshing = False
        self.warning_var.set(f"No se pudieron leer los recursos: {message}")
        self.window.after(self.REFRESH_MS, self.refresh)

    @staticmethod
    def _replace_rows(table: ttk.Treeview, rows: list[tuple[Any, ...]]) -> None:
        for item_id in table.get_children():
            table.delete(item_id)
        for row in rows:
            table.insert("", tk.END, values=row)

    def close(self) -> None:
        self._closed = True
        self.window.destroy()
        if self.on_close is not None:
            self.on_close()


def main() -> None:
    backend_url = os.getenv("BACKEND_BASE_URL", DEFAULT_BACKEND_URL)
    localesp_backend_url = os.getenv("LOCALESP_BACKEND_URL", DEFAULT_LOCALESP_BACKEND_URL)
    try:
        root = tk.Tk()
        NucleoDesktopApp(root, backend_url, localesp_backend_url)
    except (tk.TclError, ValueError) as exc:
        raise SystemExit(f"No se pudo iniciar la aplicación de escritorio: {exc}") from exc
    root.mainloop()


if __name__ == "__main__":
    main()
