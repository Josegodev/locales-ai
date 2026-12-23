"""Comportamiento del panel sin servidor de pantalla ni llamadas de red."""

import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from desktop_app import NucleoDesktopApp
from nucleo_client import NucleoClient, NucleoError, NucleoUnconfirmed
from nucleo_tasks import InventoryWindow


class InventoryWindowTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(spec=NucleoClient)
        self.capabilities = {
            "version": "inventory.v1", "resource": "NUCLEO", "root": "/test/NUCLEO",
            "tool": "project_inventory", "ttl_seconds": 300,
            "limits": {"max_files": 500, "max_scanned": 4096, "max_bytes": 65536,
                       "timeout_ms": 2000, "exclusions": [".git"]},
        }
        self.client.capabilities.return_value = self.capabilities
        self.trace_id = f"trace-{uuid4()}"
        self.client.prepare.side_effect = lambda *_: self.snapshot("PROPOSED")
        # Cada respuesta se entrega cuando la prueba avanza el turno de Tk.
        self.enterContext(patch("nucleo_tasks.threading.Thread", side_effect=lambda **kw: Mock(start=kw["target"])))
        self.enterContext(patch.object(InventoryWindow, "_build_widgets", self.widgets))
        self.panel = InventoryWindow(None, self.client)
        self.deliver()

    @staticmethod
    def widgets(panel, _parent):
        for name in (
            "window root_var trace_var status_var resource_combo depth_combo table details tabs "
            "refresh_button prepare_button approve_button discard_button status_button"
        ).split():
            setattr(panel, name, Mock())
        panel.resource_combo.get.return_value = ""
        panel.depth_combo.get.return_value = "3"
        panel.table.get_children.return_value = ()

    def snapshot(self, state, **changes):
        return {
            **self.capabilities,
            "request_id": self.panel.request_id,
            "trace_id": self.trace_id,
            "state": state,
            "max_depth": 3,
            "revision": "inventory.v1",
            "approval_required": True,
            "policy": "allow",
            "reason": "Autorizada",
            "expires_at": "2026-12-20T14:00:00Z",
            "result": None,
            **changes,
        }

    def deliver(self):
        self.panel.window.after.call_args.args[1]()

    def select(self):
        self.panel.resource_combo.get.return_value = "NUCLEO"
        self.panel._selection_changed()

    def propose(self):
        self.select()
        self.panel.prepare()
        self.deliver()

    def test_explicit_selection_and_single_approval_with_trace_and_partial_result(self):
        panel = self.panel
        panel.prepare()
        self.client.prepare.assert_not_called()
        self.select()
        panel.prepare()
        panel.prepare()
        self.deliver()
        self.client.prepare.assert_called_once_with(panel.request_id, "NUCLEO", 3)
        self.client.decide.assert_not_called()
        panel.approve_button.configure.assert_called_with(state="normal")
        panel.trace_var.set.assert_called_with(self.trace_id)
        self.client.decide.return_value = self.snapshot("EXECUTED", result={
            "count": 1, "truncated": True, "limit_reason": "timeout_ms", "duration_ms": 2000,
            "skipped": 0, "skipped_symlinks": 1, "scanned": 2,
            "files": [{"path": "README.md", "depth": 1, "size_bytes": 100}],
        })
        panel.decide(True)
        panel.decide(True)
        panel.decide(False)
        self.deliver()
        self.client.decide.assert_called_once_with(panel.request_id, self.trace_id, True)
        self.assertIn("Resultado parcial", panel.status_var.set.call_args.args[0])
        panel.table.insert.assert_called_once_with("", "end", values=("README.md", 1, 100))
        panel.trace_var.set.assert_called_with(self.trace_id)
        panel.approve_button.configure.assert_called_with(state="disabled")

    def test_uncertain_decision_only_allows_status_query_even_after_reopening(self):
        self.propose()
        self.client.decide.side_effect = NucleoUnconfirmed("Sin conexión")
        self.panel.decide(True)
        self.deliver()
        self.assertIn("Estado no confirmado", self.panel.status_var.set.call_args.args[0])
        self.panel.decide(True)
        self.panel.prepare()
        self.client.decide.assert_called_once()
        self.client.prepare.assert_called_once()
        self.client.status.return_value = self.snapshot("APPROVED")
        self.panel.show()
        self.deliver()
        self.client.status.assert_called_once_with(self.panel.request_id)
        self.panel.approve_button.configure.assert_called_with(state="disabled")
        self.panel.status_button.configure.assert_called_with(state="normal")

    def test_late_callback_cannot_replace_the_active_proposal(self):
        self.propose()
        old_callback = self.panel.window.after.call_args.args[1]
        self.client.decide.return_value = self.snapshot("REJECTED")
        self.panel.decide(False)
        self.deliver()
        self.client.decide.assert_called_once_with(self.panel.request_id, self.trace_id, False)
        self.trace_id = f"trace-{uuid4()}"
        self.panel.prepare()
        old_callback()
        self.assertTrue(self.panel.busy)
        self.deliver()
        self.assertEqual(self.panel.snapshot["trace_id"], self.trace_id)

    def test_changed_scope_or_trace_is_not_rendered_as_the_active_result(self):
        self.propose()
        for changes in ({"root": "/otra"}, {"max_depth": 4}, {"trace_id": f"trace-{uuid4()}"}):
            with self.subTest(changes=changes):
                self.client.status.return_value = self.snapshot("PROPOSED", **changes)
                self.panel.query()
                self.deliver()
                self.panel.approve_button.configure.assert_called_with(state="disabled")
                self.panel.trace_var.set.assert_called_with(self.trace_id)
                self.panel.decide(True)
                self.client.decide.assert_not_called()

    def test_scope_change_during_preparation_requires_fresh_capabilities(self):
        self.select()
        self.client.prepare.side_effect = lambda *_: self.snapshot("PROPOSED", root="/otra")
        self.panel.prepare()
        self.deliver()
        self.panel.decide(True)
        self.panel.prepare()
        self.client.prepare.assert_called_once()
        self.client.decide.assert_not_called()
        self.assertIsNone(self.panel.request_id)
        self.panel.approve_button.configure.assert_called_with(state="disabled")
        self.panel.prepare_button.configure.assert_called_with(state="disabled")
        self.panel.refresh_button.configure.assert_called_with(state="normal")
        self.panel.connect()
        self.deliver()
        self.assertEqual(self.client.capabilities.call_count, 2)

    def test_scope_change_after_uncertain_approval_keeps_the_status_query(self):
        self.propose()
        request_id = self.panel.request_id
        self.client.decide.side_effect = NucleoUnconfirmed("Sin confirmar")
        self.panel.decide(True)
        self.deliver()
        self.client.status.return_value = self.snapshot("APPROVED", root="/otra")
        self.panel.query()
        self.deliver()
        self.panel.connect()
        self.client.capabilities.assert_called_once()
        self.assertEqual(self.panel.request_id, request_id)
        self.panel.approve_button.configure.assert_called_with(state="disabled")
        self.panel.status_button.configure.assert_called_with(state="normal")

    def test_missing_reference_after_restart_cannot_be_approved(self):
        self.propose()
        self.client.status.side_effect = NucleoError("Propuesta desconocida", "unknown_request")
        self.panel.query()
        self.deliver()
        self.panel.decide(True)
        self.client.decide.assert_not_called()
        self.panel.prepare_button.configure.assert_called_with(state="normal")
        self.assertIn("Estado no confirmado", self.panel.status_var.set.call_args.args[0])
        self.panel.trace_var.set.assert_called_with("")
        self.panel.approve_button.configure.assert_called_with(state="disabled")
        self.assertIsNone(self.panel.request_id)

    def test_expired_proposal_and_denied_permission_prevent_approval(self):
        self.propose()
        for state, policy, reason in (("EXPIRED", "allow", "Vencida"), ("DENIED", "deny", "Permiso insuficiente")):
            with self.subTest(state=state):
                self.client.status.return_value = self.snapshot(state, policy=policy, reason=reason)
                self.panel.query()
                self.deliver()
                self.assertIn(reason, self.panel.status_var.set.call_args.args[0])
                self.panel.decide(True)
                self.client.decide.assert_not_called()
                self.propose()

    def test_unavailable_service_blocks_preparation(self):
        self.client.capabilities.side_effect = NucleoError("Servicio no disponible")
        self.panel.connect()
        self.deliver()
        self.panel.prepare()
        self.client.prepare.assert_not_called()
        self.panel.status_var.set.assert_called_with("Servicio no disponible")
        self.panel.refresh_button.configure.assert_called_with(state="normal")

    def test_key_correction_only_rechecks_capabilities(self):
        self.client.capabilities.side_effect = NucleoError("Clave rechazada", "invalid_key")
        self.panel.connect()
        self.deliver()
        self.panel.refresh_button.configure.assert_any_call(
            text="Introducir clave", command=self.panel._change_key,
        )
        self.panel.prepare_button.configure.assert_called_with(state="disabled")
        new_client = self.client.with_api_key.return_value
        new_client.capabilities.return_value = self.capabilities
        with patch("nucleo_tasks.simpledialog.askstring", side_effect=[None, "  test-token  "]) as prompt:
            self.panel._change_key()
            self.client.with_api_key.assert_not_called()
            self.panel._change_key()
            self.assertEqual(prompt.call_args.kwargs["show"], "*")
        self.deliver()
        self.client.with_api_key.assert_called_once_with("test-token")
        new_client.capabilities.assert_called_once()
        new_client.prepare.assert_not_called()
        new_client.decide.assert_not_called()
        self.assertIsNone(self.panel.request_id)
        self.assertEqual(self.panel.capabilities, self.capabilities)
        self.assertNotIn("test-token", str(self.panel.status_var.set.call_args_list))

    def test_rejected_key_during_approval_keeps_original_trace_and_session(self):
        self.propose()
        key = self.panel.request_id
        self.client.decide.side_effect = NucleoError("Clave rechazada", "invalid_key")
        self.panel.decide(True)
        self.deliver()
        with patch("nucleo_tasks.simpledialog.askstring") as prompt:
            self.panel._change_key()
            prompt.assert_not_called()
        self.assertTrue(self.panel.unconfirmed)
        self.assertEqual(self.panel.snapshot["trace_id"], self.trace_id)
        self.assertEqual(self.panel.request_id, key)
        self.client.decide.assert_called_once()
        self.panel.approve_button.configure.assert_called_with(state="disabled")


class DesktopTaskSwitchTests(unittest.TestCase):
    def test_disabled_desktop_does_not_create_the_button_or_client(self):
        with (
            patch.dict("os.environ", {"NUCLEO_TASKS_ENABLED": "0"}),
            patch("desktop_app.tk"),
            patch("desktop_app.ttk"),
            patch("desktop_app.scrolledtext"),
            patch.object(NucleoDesktopApp, "refresh_models") as models,
            patch.object(NucleoClient, "from_env") as client,
        ):
            app = NucleoDesktopApp(Mock(), "http://127.0.0.1:8000", "http://127.0.0.1:8001")
        self.assertFalse(hasattr(app, "tasks_button"))
        client.assert_not_called()
        models.assert_called_once()
