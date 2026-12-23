"""Interfaz de análisis y autorización de código sin red ni servidor gráfico."""

import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from nucleo_client import NucleoClient, NucleoUnconfirmed
from nucleo_code import CodeWindow
from nucleo_tasks import InventoryWindow


PATH = "app/tools/local/echo_tool.py"
MODEL = "qwen2.5-coder:7b"
DIFF = f"--- a/{PATH}\n+++ b/{PATH}\n@@ -1 +1 @@\n-# old\n+# new"


class CodeWindowTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock(spec=NucleoClient)
        self.trace = f"trace-{uuid4()}"
        self.inventory_id = str(uuid4())
        self.enterContext(patch("nucleo_tasks.threading.Thread", side_effect=lambda **kw: Mock(start=kw["target"])))
        self.enterContext(patch.object(CodeWindow, "_build_widgets", self.widgets))
        self.confirm = self.enterContext(patch("nucleo_code.messagebox.askyesno", return_value=True))
        self.enterContext(patch("nucleo_code.code_edit_enabled", return_value=True))
        self.panel = CodeWindow(Mock(), self.client, self.inventory_id, PATH, MODEL, Mock())
        self.client.code_review.side_effect = lambda *_: self.reply("PROPOSED")

    @staticmethod
    def widgets(panel, _parent):
        for name in (
            "window instruction tabs status_var trace_var backup_var analysis diff "
            "analyze_button propose_button apply_button discard_button status_button"
        ).split():
            setattr(panel, name, Mock())
        panel.instruction.get.return_value = "Aclara el comentario."

    def reply(self, state, **changes):
        return {
            "version": "code.v1", "request_id": self.panel.request_id, "inventory_id": self.inventory_id,
            "trace_id": self.trace, "path": PATH, "model": MODEL, "state": state, "analysis": "Análisis",
            "diff": DIFF, "expires_at": "2027-01-01T10:00:00Z", "reason": "Respuesta de prueba",
            "backup": None, **changes,
        }

    def deliver(self):
        self.panel.window.after.call_args.args[1]()

    def test_analysis_cannot_apply_or_propose_in_read_only_session(self):
        self.panel.edit_enabled = False
        self.panel.review(True)
        self.client.code_review.assert_not_called()
        self.panel.instruction.get.return_value = ""
        self.client.code_review.side_effect = lambda *_: self.reply("ANALYZED", diff="")
        self.panel.review(False)
        self.deliver()
        args = self.client.code_review.call_args.args
        self.assertEqual(args[:4], (self.panel.request_id, self.inventory_id, PATH, MODEL))
        self.assertTrue(args[4])
        self.assertFalse(args[5])
        self.panel.analysis.insert.assert_called_with("end", "Análisis")
        self.panel.propose_button.configure.assert_called_with(state="disabled")
        self.panel.decide(True)
        self.client.code_decide.assert_not_called()

    def test_change_needs_instruction_then_diff_and_explicit_confirmation(self):
        panel = self.panel
        for invalid in ("   ", "a" * 1001):
            panel.instruction.get.return_value = invalid
            panel.review(True)
        self.client.code_review.assert_not_called()
        panel.instruction.get.return_value = "Aclara el comentario."
        panel.review(True)
        panel.review(True)
        self.deliver()
        self.client.code_review.assert_called_once_with(
            panel.request_id, self.inventory_id, PATH, MODEL, "Aclara el comentario.", True
        )
        self.assertEqual("".join(c.args[1] for c in panel.diff.insert.call_args_list), DIFF)
        panel.tabs.select.assert_called_with(1)
        panel.apply_button.configure.assert_called_with(state="normal")
        self.confirm.return_value = False
        panel.decide(True)
        self.client.code_decide.assert_not_called()
        self.assertIn(PATH, self.confirm.call_args.args[1])
        self.confirm.return_value = True
        self.client.code_decide.return_value = self.reply("APPLIED", backup="/state/backup.original")
        panel.decide(True)
        panel.decide(True)
        self.deliver()
        panel.decide(True)
        self.client.code_decide.assert_called_once_with(panel.request_id, self.trace, True)
        panel.backup_var.set.assert_called_with("/state/backup.original")
        panel.trace_var.set.assert_called_with(self.trace)
        panel.apply_button.configure.assert_called_with(state="disabled")

    def test_discard_never_confirms_or_reuses_a_proposal(self):
        self.panel.review(True)
        self.deliver()
        self.client.code_decide.return_value = self.reply("REJECTED")
        self.panel.decide(False)
        self.deliver()
        self.panel.decide(True)
        self.client.code_decide.assert_called_once_with(self.panel.request_id, self.trace, False)
        self.confirm.assert_not_called()

    def test_conflict_after_confirmation_requires_a_new_review(self):
        self.panel.review(True)
        self.deliver()
        stale_id = self.panel.request_id
        self.client.code_decide.return_value = self.reply("CONFLICT")
        self.panel.decide(True)
        self.deliver()

        self.panel.apply_button.configure.assert_called_with(state="disabled")
        self.panel.decide(True)
        self.client.code_decide.assert_called_once_with(stale_id, self.trace, True)
        self.panel.review(True)
        self.assertNotEqual(self.panel.request_id, stale_id)
        self.assertEqual(self.client.code_review.call_count, 2)

    def test_failed_or_expired_proposal_is_not_executable(self):
        for state in ("CONFLICT", "DENIED", "ERROR", "EXPIRED"):
            with self.subTest(state=state):
                self.client.code_review.side_effect = lambda *_: self.reply(state)
                self.panel.review(True)
                self.deliver()
                self.panel.decide(True)
                self.assertFalse(self.panel.active())
                self.client.code_decide.assert_not_called()

    def test_ambiguous_decision_only_allows_query_and_checks_identity(self):
        self.panel.review(True)
        self.deliver()
        key = self.panel.request_id
        self.client.code_decide.side_effect = NucleoUnconfirmed("Sin confirmar")
        self.panel.decide(True)
        self.deliver()
        for change in ({"trace_id": "other"}, {"path": "other.py"}, {"diff": "other"}, {"inventory_id": "other"}):
            self.client.code_status.return_value = self.reply("PROPOSED", **change)
            self.panel.show()
            self.deliver()
            self.panel.decide(True)
            self.assertTrue(self.panel.unconfirmed)
            self.client.code_status.assert_called_with(key)
            self.panel.apply_button.configure.assert_called_with(state="disabled")
        self.client.code_status.return_value = self.reply("APPLIED", backup="/state/original")
        self.panel.query()
        self.deliver()
        self.client.code_decide.assert_called_once_with(key, self.trace, True)
        self.assertEqual(self.panel.snapshot["state"], "APPLIED")

    def test_only_selected_file_of_completed_inventory_can_open_code_window(self):
        with patch.object(InventoryWindow, "_build_widgets"), patch.object(InventoryWindow, "connect"):
            parent = InventoryWindow(Mock(), self.client, Mock())
        parent.window = Mock()
        parent.status_var = Mock()
        parent.model_var.get.return_value = MODEL
        parent.code_button = Mock()
        parent.table = Mock()
        parent.table.selection.return_value = ("selected",)
        parent.request_id = self.inventory_id
        with patch("nucleo_code.CodeWindow") as window:
            parent.table.set.return_value = PATH
            parent.open_code()
            window.assert_not_called()
            parent.snapshot = {"state": "EXECUTED"}
            parent.table.set.return_value = "app/other.txt"
            parent.open_code()
            window.assert_not_called()
            parent.table.set.return_value = PATH
            parent.open_code()
            window.assert_called_once_with(
                parent.window, self.client, self.inventory_id, PATH, MODEL, parent._controls,
            )
            parent.code_window.active.return_value = True
            parent.table.set.return_value = "tests/test_file.py"
            parent.open_code()
            parent.code_window.show.assert_called_once()
            window.assert_called_once()
