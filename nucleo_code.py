"""Revisión de un archivo seleccionado en un inventario confirmado de NUCLEO."""

import tkinter as tk
from datetime import datetime
from tkinter import messagebox, scrolledtext, ttk
from uuid import uuid4

from nucleo_client import NucleoClient, NucleoError, NucleoUnconfirmed, code_edit_enabled
from nucleo_tasks import submit_task


class CodeWindow:
    def __init__(self, parent, client: NucleoClient, inventory_id, path, model, inventory_controls):
        self.client = client
        self.inventory_id = inventory_id
        self.path = path
        self.model = model
        self.inventory_controls = inventory_controls
        self.edit_enabled = code_edit_enabled()
        self.snapshot = {}
        self.request_id = None
        self.busy = self.unconfirmed = self.proposing = False
        self._sequence = 0
        self._build_widgets(parent)
        self._controls()

    def _build_widgets(self, parent):
        self.window = tk.Toplevel(parent)
        self.window.title("NúcleoChat · Revisión de código")
        self.window.geometry("900x690")
        self.window.minsize(760, 580)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)
        body = ttk.Frame(self.window, padding=16)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(6, weight=1)

        ttk.Label(body, text=self.path, font=("Sans", 13, "bold"), wraplength=705).grid(row=0, sticky="w")
        ttk.Label(body, text=f"Modelo local · {self.model}", wraplength=705).grid(row=1, sticky="w", pady=4)
        ttk.Label(body, text="¿Qué quieres revisar o cambiar? Hasta 1000 caracteres.").grid(
            row=2, sticky="w", pady=(8, 4)
        )
        self.instruction = tk.Text(body, height=3, width=48, wrap="word", padx=8, pady=5, font=("Sans", 10))
        self.instruction.grid(row=3, sticky="ew")
        actions = ttk.Frame(body)
        actions.grid(row=4, sticky="ew", pady=10)
        help_text = (
            "La edición de herramientas y pruebas requiere permiso de administrador y tu confirmación."
            if self.edit_enabled else "Para editar, usa locales-run --nucleo --editar con una clave admin."
        )
        ttk.Label(actions, text=help_text, wraplength=390).pack(side="left")
        self.propose_button = ttk.Button(actions, text="Proponer cambio", command=lambda: self.review(True))
        self.propose_button.pack(side="right")
        self.analyze_button = ttk.Button(actions, text="Analizar", command=lambda: self.review(False))
        self.analyze_button.pack(side="right", padx=8)

        self.status_var = tk.StringVar(value="El archivo se enviará a Ollama en este equipo al iniciar la revisión.")
        ttk.Label(body, textvariable=self.status_var, wraplength=695, padding=8, relief="groove").grid(
            row=5, sticky="ew", pady=(0, 10)
        )
        self.tabs = ttk.Notebook(body)
        self.tabs.grid(row=6, sticky="nsew")
        self.analysis = scrolledtext.ScrolledText(
            self.tabs, state="disabled", wrap="word", width=60, height=8, padx=10, pady=10, font=("Sans", 10)
        )
        self.diff = scrolledtext.ScrolledText(
            self.tabs, state="disabled", wrap="char", width=60, height=8, padx=10, pady=10, font=("Monospace", 10)
        )
        self.diff.tag_configure("add", foreground="#155836", background="#dcfce7")
        self.diff.tag_configure("remove", foreground="#842524", background="#fee2e2")
        self.diff.tag_configure("context", foreground="#164d72", background="#e0f2fe")
        self.tabs.add(self.analysis, text="Análisis del modelo")
        self.tabs.add(self.diff, text="Cambios propuestos", state="disabled")

        info = ttk.Frame(body)
        info.grid(row=7, sticky="ew", pady=10)
        info.columnconfigure(1, weight=1)
        self.trace_var = tk.StringVar()
        self.backup_var = tk.StringVar()
        for row, (label, var) in enumerate((("Traza", self.trace_var), ("Copia original", self.backup_var))):
            ttk.Label(info, text=label).grid(row=row, column=0, sticky="w", pady=2)
            ttk.Entry(info, state="readonly", textvariable=var).grid(row=row, column=1, sticky="ew", padx=(8, 0))

        buttons = ttk.Frame(body)
        buttons.grid(row=8, sticky="ew")
        self.status_button = ttk.Button(buttons, text="Consultar estado", command=self.query)
        self.status_button.pack(side="left")
        self.apply_button = ttk.Button(buttons, text="Aplicar cambio", command=lambda: self.decide(True))
        self.apply_button.pack(side="right")
        self.discard_button = ttk.Button(buttons, text="Descartar", command=lambda: self.decide(False))
        self.discard_button.pack(side="right", padx=8)

    def active(self):
        return self.busy or self.unconfirmed or self.snapshot.get("state") in {"ANALYZING", "PROPOSED", "APPLYING"}

    def show(self):
        self.window.deiconify()
        self.window.lift()
        self.query()

    def _can_decide(self):
        return (
            self.edit_enabled and self.proposing and not self.busy and not self.unconfirmed
            and self.snapshot.get("state") == "PROPOSED" and bool(self.snapshot["diff"].strip())
        )

    def _controls(self):
        ready = not self.active()
        self.instruction.configure(state="normal" if ready else "disabled")
        self.analyze_button.configure(state="normal" if ready else "disabled")
        self.propose_button.configure(state="normal" if ready and self.edit_enabled else "disabled")
        self.status_button.configure(state="normal" if not self.busy and not ready else "disabled")
        for button in (self.apply_button, self.discard_button):
            button.configure(state="normal" if self._can_decide() else "disabled")
        self.inventory_controls()

    def review(self, propose: bool):
        if self.active() or (propose and not self.edit_enabled):
            return
        instruction = self.instruction.get("1.0", "end-1c").strip()
        if len(instruction) > 1000 or (propose and not instruction):
            self.status_var.set("Escribe una instrucción de 1 a 1000 caracteres.")
            return
        self.request_id = str(uuid4())
        self.proposing = propose
        self.snapshot = {}
        self._render()
        submit_task(
            self, "Revisando el archivo con el modelo local…", self.client.code_review,
            self.request_id, self.inventory_id, self.path, self.model,
            instruction or "Explica cómo funciona este archivo. Identifica posibles errores y su impacto.", propose,
        )

    def decide(self, approved: bool):
        if not self._can_decide():
            return
        if approved:
            self.tabs.select(1)
            if not messagebox.askyesno(
                "Confirmar la escritura",
                f"¿Aplicar los cambios revisados a {self.path}?\n\n"
                "NUCLEO comprobará la versión del archivo y guardará una copia del original antes de escribir.",
                parent=self.window, default=messagebox.NO,
            ):
                return
        message = "Aplicando el cambio…" if approved else "Descartando la propuesta…"
        submit_task(self, message, self.client.code_decide, self.request_id, self.snapshot["trace_id"], approved)

    def query(self):
        if not self.busy and self.active():
            submit_task(self, "Consultando el estado…", self.client.code_status, self.request_id)

    def _receive(self, reply):
        if isinstance(reply, NucleoError):
            if reply.code == "unknown_request":
                self.snapshot = {}
                self.unconfirmed = False
                self.status_var.set("Estado no confirmado. La sesión ha caducado o se reinició NUCLEO. Revisa la traza.")
                return
            self.unconfirmed = self.active() or isinstance(reply, NucleoUnconfirmed)
            self.status_var.set(("Estado no confirmado. " if self.unconfirmed else "") + str(reply))
            return
        if (reply["request_id"] != self.request_id or reply["inventory_id"] != self.inventory_id
                or reply["path"] != self.path or reply["model"] != self.model
                or (self.snapshot and reply["trace_id"] != self.snapshot["trace_id"])
                or (self.snapshot.get("diff") and reply["diff"] != self.snapshot["diff"])
                or (not self.proposing and reply["state"] in {"PROPOSED", "APPLYING", "APPLIED"})):
            self.unconfirmed = True
            self.status_var.set("Estado no confirmado. La respuesta no corresponde a esta revisión.")
            return
        self.unconfirmed = False
        self.snapshot = reply
        self._render()
        message = reply["reason"]
        if reply["state"] == "PROPOSED" and reply["expires_at"]:
            deadline = datetime.fromisoformat(reply["expires_at"].replace("Z", "+00:00")).astimezone()
            message += f" Vence a las {deadline:%H:%M:%S}."
        self.status_var.set(message)

    def _render(self):
        self.trace_var.set(self.snapshot.get("trace_id", ""))
        self.backup_var.set(self.snapshot.get("backup") or "")
        diff = self.snapshot.get("diff", "")
        for widget in (self.analysis, self.diff):
            widget.configure(state="normal")
            widget.delete("1.0", "end")
        self.analysis.insert("end", self.snapshot.get("analysis", ""))
        for line in diff.splitlines(keepends=True):
            tag = {"+": "add", "-": "remove", "@": "context"}.get(line[0], "")
            self.diff.insert("end", line, tag)
        for widget in (self.analysis, self.diff):
            widget.configure(state="disabled")
        self.tabs.tab(1, state="normal" if diff else "disabled")
        self.tabs.select(1 if diff else 0)
