"""Inventario guiado de NUCLEO dentro del escritorio de LOCALES."""

import os
import threading
import tkinter as tk
from datetime import datetime
from queue import Empty, SimpleQueue
from tkinter import scrolledtext, simpledialog, ttk
from uuid import uuid4

from nucleo_client import NucleoClient, NucleoError, NucleoUnconfirmed


_STATES = {
    "PROPOSED": "Propuesta pendiente de aprobación",
    "APPROVED": "Aprobada, ejecución en curso",
    "EXECUTED": "Lectura completada",
    "REJECTED": "Propuesta descartada",
    "DENIED": "Permiso denegado",
    "EXPIRED": "Propuesta caducada",
    "ERROR": "Operación fallida",
}
_LIMITS = {
    "max_scanned": "entradas revisadas",
    "max_files": "archivos",
    "max_bytes": "tamaño de la respuesta",
    "timeout_ms": "tiempo",
}
_POLICY = {"allow": "Permitida", "deny": "Denegada", "unknown": "Sin confirmar"}


def submit_task(panel, message, operation, *args):
    """Inventario y código comparten el envío de red y descartan respuestas atrasadas."""
    panel.busy = True
    panel._sequence += 1
    sequence = panel._sequence
    panel.status_var.set(message)
    panel._controls()
    replies = SimpleQueue()

    def worker():
        try:
            replies.put(operation(*args))
        except NucleoError as exc:
            replies.put(exc)
        except Exception:
            replies.put(NucleoUnconfirmed("Respuesta inesperada de NUCLEO."))

    def poll():
        if sequence != panel._sequence or not panel.busy:
            return
        try:
            reply = replies.get_nowait()
        except Empty:
            panel.window.after(40, poll)
            return
        panel.busy = False
        panel._receive(reply)
        panel._controls()

    threading.Thread(target=worker, daemon=True).start()
    panel.window.after(40, poll)


class InventoryWindow:
    """Conserva una sola solicitud y su sesión al ocultar o reabrir el panel."""

    def __init__(self, parent: tk.Tk, client: NucleoClient, model_var: tk.StringVar | None = None) -> None:
        self.client = client
        self.model_var = model_var
        self.code_button = self.code_window = None
        self.capabilities = {}
        self.snapshot = {}
        self.request_id = None
        self.busy = False
        self.unconfirmed = False
        self._sequence = 0
        self._build_widgets(parent)
        self.connect()

    def _build_widgets(self, parent):
        self.window = tk.Toplevel(parent)
        self.window.title("NúcleoChat · Tareas NUCLEO")
        self.window.geometry("860x610")
        self.window.minsize(760, 530)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        body = ttk.Frame(self.window, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(5, weight=1)

        top = ttk.Frame(body)
        top.grid(row=0, sticky="ew")
        ttk.Label(top, text="Inventario del repositorio", font=("Sans", 14, "bold")).pack(side="left")
        self.refresh_button = ttk.Button(top, text="Comprobar servicio", command=self.connect)
        self.refresh_button.pack(side="right")
        ttk.Label(body, text="El inventario solo lee nombres y tamaños. No modifica archivos ni ejecuta código.").grid(
            row=1, sticky="w", pady=(5, 14)
        )

        request = ttk.Frame(body)
        request.grid(row=2, sticky="ew")
        ttk.Label(request, text="Repositorio").pack(side="left")
        self.resource_combo = ttk.Combobox(request, width=15, state="disabled")
        self.resource_combo.pack(side="left", padx=(8, 24))
        ttk.Label(request, text="Profundidad").pack(side="left")
        self.depth_combo = ttk.Combobox(request, values=(1, 2, 3, 4, 5), width=4, state="readonly")
        self.depth_combo.current(2)
        self.depth_combo.pack(side="left", padx=8)
        for combo in (self.resource_combo, self.depth_combo):
            combo.bind("<<ComboboxSelected>>", self._selection_changed)
        self.prepare_button = ttk.Button(request, text="Preparar inventario", command=self.prepare)
        self.prepare_button.pack(side="right")
        self.root_var = tk.StringVar()
        ttk.Label(body, textvariable=self.root_var, wraplength=715).grid(row=3, sticky="w", pady=(8, 12))

        self.status_var = tk.StringVar()
        ttk.Label(body, textvariable=self.status_var, wraplength=695, padding=10, relief="groove").grid(
            row=4, sticky="ew", pady=(0, 10)
        )
        self.tabs = ttk.Notebook(body)
        self.tabs.grid(row=5, sticky="nsew")
        details_tab = ttk.Frame(self.tabs)
        self.tabs.add(details_tab, text="Alcance y detalles")
        self.details = scrolledtext.ScrolledText(details_tab, wrap="word", padx=12, pady=10, height=8, font=("Sans", 10))
        self.details.pack(fill="both", expand=True)
        files_tab = ttk.Frame(self.tabs)
        self.tabs.add(files_tab, text="Archivos", state="disabled")
        files_tab.columnconfigure(0, weight=1)
        files_tab.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(
            files_tab, columns=("path", "depth", "size"), show="headings", height=7, selectmode="browse",
        )
        for key, title, width in (("path", "Ruta relativa", 520), ("depth", "Nivel", 65), ("size", "Bytes", 115)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="w" if key == "path" else "e")
        self.table.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(files_tab, command=self.table.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scroll.set)
        if os.getenv("NUCLEO_CODE_SESSION") and self.model_var is not None:
            bar = ttk.Frame(files_tab, padding=(8, 6))
            bar.grid(row=1, columnspan=2, sticky="ew")
            ttk.Label(bar, text="Selecciona un archivo .py de app/ o tests/. El modelo se elige en NúcleoChat.").pack(
                side="left"
            )
            self.code_button = ttk.Button(bar, text="Revisar código", command=self.open_code, state="disabled")
            self.code_button.pack(side="right")
            self.table.bind("<<TreeviewSelect>>", lambda _: self._controls())

        trace = ttk.Frame(body)
        trace.grid(row=6, sticky="ew", pady=12)
        ttk.Label(trace, text="Traza").pack(side="left")
        self.trace_var = tk.StringVar()
        ttk.Entry(trace, textvariable=self.trace_var, state="readonly").pack(side="left", fill="x", expand=True, padx=8)
        self.status_button = ttk.Button(trace, text="Consultar estado", command=self.query)
        self.status_button.pack(side="right")
        actions = ttk.Frame(body)
        actions.grid(row=7, sticky="e")
        self.discard_button = ttk.Button(actions, text="Descartar", command=lambda: self.decide(False))
        self.discard_button.pack(side="left", padx=8)
        self.approve_button = ttk.Button(actions, text="Aprobar y ejecutar", command=lambda: self.decide(True))
        self.approve_button.pack(side="left")

    def show(self):
        self.window.deiconify()
        self.window.lift()
        if self._pending():
            self.query()
        elif self._review_active():
            self.code_window.show()

    def _pending(self):
        return self.unconfirmed or self.snapshot.get("state") in {"PROPOSED", "APPROVED"}

    def _review_active(self):
        return self.code_window is not None and self.code_window.active()

    def _selected_path(self):
        selection = self.table.selection()
        if self.snapshot.get("state") != "EXECUTED" or len(selection) != 1:
            return None
        path = self.table.set(selection[0], "path")
        if path.startswith(("app/", "tests/")) and path.endswith(".py"):
            return path
        return None

    def open_code(self):
        from nucleo_code import CodeWindow

        if not self.code_button or self.busy or self._pending():
            return
        if self._review_active():
            self.code_window.show()
            return
        path = self._selected_path()
        model = self.model_var.get().strip()
        if not path or not model:
            self.status_var.set("Selecciona un archivo Python y un modelo local en la ventana principal.")
            return
        if self.code_window:
            if self.code_window.path == path and self.code_window.model == model:
                self.code_window.show()
                return
            self.code_window.window.destroy()
        self.code_window = CodeWindow(self.window, self.client, self.request_id, path, model, self._controls)

    def _controls(self):
        active = self._review_active()
        editable = not self.busy and not self._pending() and not active
        if self.code_button:
            self.code_button.configure(
                text="Volver a la revisión" if active else "Revisar código",
                state="normal" if active or (editable and self._selected_path()) else "disabled",
            )
        available = editable and bool(self.capabilities)
        selected = available and self.resource_combo.get() == self.capabilities["resource"]
        review = not self.busy and not self.unconfirmed and self.snapshot.get("state") == "PROPOSED"
        self.resource_combo.configure(state="readonly" if available else "disabled")
        self.depth_combo.configure(state="readonly" if available else "disabled")
        self.refresh_button.configure(state="normal" if editable else "disabled")
        self.prepare_button.configure(state="normal" if selected else "disabled")
        self.status_button.configure(state="normal" if self._pending() and not self.busy else "disabled")
        self.approve_button.configure(state="normal" if review else "disabled")
        self.discard_button.configure(state="normal" if review else "disabled")

    def connect(self):
        if self.busy or self._pending() or self._review_active():
            return
        self.refresh_button.configure(text="Comprobar servicio", command=self.connect)
        self._reset_service()
        submit_task(self, "Comprobando disponibilidad…", self.client.capabilities)

    def _change_key(self):
        if self.busy or self._pending() or self._review_active():
            return
        key = simpledialog.askstring(
            "Acceso a NUCLEO",
            "Usa la clave de NUCLEO sin comillas ni prefijo Bearer.\n"
            "El perfil reader permite leer. Para editar se requiere admin.",
            parent=self.window,
            show="*",
        )
        if key is None:
            return
        try:
            self.client = self.client.with_api_key(key.strip())
        except NucleoError:
            self.status_var.set("Formato de clave inválido. Pulsa «Introducir clave» para intentarlo de nuevo.")
            return
        self.connect()

    def _reset_service(self):
        self.capabilities = {}
        self.unconfirmed = False
        self.resource_combo.set("")
        self.resource_combo.configure(values=())
        self.root_var.set("")
        self._clear_request()

    def _selection_changed(self, _event=None):
        if self.busy or self._pending() or self._review_active():
            return
        self._clear_request()
        self.status_var.set("NUCLEO disponible. Selecciona el repositorio y prepara la propuesta.")
        self._controls()

    def _clear_request(self):
        if self.code_window:
            self.code_window.window.destroy()
            self.code_window = None
        self.request_id = None
        self.snapshot = {}
        self.trace_var.set("")
        self.table.delete(*self.table.get_children())
        self.tabs.select(0)
        self.tabs.tab(1, state="disabled")
        self._details()

    def prepare(self):
        resource = self.resource_combo.get()
        if self.busy or self._pending() or self._review_active() or resource != self.capabilities.get("resource"):
            return
        self._clear_request()
        self.request_id = str(uuid4())
        self.depth = int(self.depth_combo.get())
        self._details()
        submit_task(self, "Preparando la propuesta…", self.client.prepare, self.request_id, resource, self.depth)

    def decide(self, approved: bool):
        if self.busy or self.unconfirmed or self.snapshot.get("state") != "PROPOSED":
            return
        message = "Solicitando aprobación y lectura…" if approved else "Descartando la propuesta…"
        submit_task(self, message, self.client.decide, self.request_id, self.snapshot["trace_id"], approved)

    def query(self):
        if not self.busy and self._pending():
            submit_task(self, "Consultando el estado…", self.client.status, self.request_id)

    def _receive(self, reply):
        if isinstance(reply, NucleoError):
            if reply.code == "invalid_key" and not self._pending():
                self._reset_service()
                self.refresh_button.configure(text="Introducir clave", command=self._change_key)
                self.status_var.set(f"{reply} Pulsa «Introducir clave» para corregirla.")
                return
            if reply.code == "unknown_request":
                self.unconfirmed = False
                self._clear_request()
                self.status_var.set(
                    "Estado no confirmado. La propuesta ya no está disponible tras un reinicio o un cambio "
                    "de sesión. Si necesitas otra lectura, prepara una propuesta nueva."
                )
                return
            self.unconfirmed = bool(self.request_id) and (
                self._pending() or isinstance(reply, NucleoUnconfirmed)
            )
            if not self.unconfirmed:
                self._clear_request()
            prefix = "Estado no confirmado. " if self.unconfirmed else ""
            self.status_var.set(prefix + str(reply))
            return
        if not self.request_id:
            self.capabilities = reply
            self.resource_combo.configure(values=(reply["resource"],))
            self.root_var.set(f"Raíz ofrecida por NUCLEO · {reply['root']}")
            self._selection_changed()
            return
        changed_scope = reply["max_depth"] != self.depth or any(
            reply[key] != self.capabilities[key] for key in ("resource", "root", "tool", "limits")
        )
        # Antes de recibir la primera propuesta todavía no se pudo enviar una aprobación.
        if changed_scope and not self.snapshot and reply["request_id"] == self.request_id:
            self._reset_service()
            self.status_var.set("Cambió el alcance del inventario. Comprueba el servicio y prepara otra propuesta.")
            return
        if (
            changed_scope
            or reply["request_id"] != self.request_id
            or (self.snapshot and reply["trace_id"] != self.snapshot["trace_id"])
        ):
            self.unconfirmed = True
            self.status_var.set("Estado no confirmado. La respuesta no corresponde a esta solicitud.")
            return

        self.snapshot = reply
        self.unconfirmed = False
        self.trace_var.set(reply["trace_id"])
        self._details()
        summary = _STATES[reply["state"]]
        result = reply["result"]
        if result is None:
            reason = reply["reason"]
            self.status_var.set(reason if reason.rstrip(".") == summary else f"{summary}. {reason}")
            return
        for entry in result["files"]:
            self.table.insert("", "end", values=(entry["path"], entry["depth"], entry["size_bytes"]))
        self.tabs.tab(1, state="normal")
        self.tabs.select(1)
        if result["truncated"]:
            summary = f"Resultado parcial por límite de {_LIMITS[result['limit_reason']]}"
        count = "1 archivo" if result["count"] == 1 else f"{result['count']} archivos"
        self.status_var.set(
            f"{summary} · {count} en {result['duration_ms']} ms. "
            f"Enlaces omitidos · {result['skipped_symlinks']}. Otras omisiones · {result['skipped']}."
        )

    def _details(self):
        lines = []
        if self.capabilities:
            limits = self.capabilities["limits"]
            lines += [
                f"Herramienta · {self.capabilities['tool']}    Profundidad · {self.depth_combo.get()}",
                f"Máximos · {limits['max_files']} archivos, {limits['max_scanned']} entradas examinadas, "
                f"{limits['max_bytes']} bytes y {limits['timeout_ms']} ms.",
            ]
            if self.request_id:
                lines.append(f"Solicitud · {self.request_id}")
            if self.snapshot:
                data = self.snapshot
                expires = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00")).astimezone()
                lines += [
                    f"Política · {_POLICY[data['policy']]}    Requiere aprobación    Revisión · {data['revision']}",
                    f"Vencimiento de la propuesta · {expires:%d/%m/%Y %H:%M:%S %Z}",
                ]
                if data["result"]:
                    lines.append(f"Entradas examinadas · {data['result']['scanned']}")
            lines += ["", "Exclusiones · " + ", ".join(limits["exclusions"])]
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("end", "\n\n".join(lines))
        self.details.configure(state="disabled")
