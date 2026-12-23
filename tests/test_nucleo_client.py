import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from nucleo_client import NucleoClient, NucleoError, NucleoUnconfirmed


URL = "http://127.0.0.1:8010"
MODEL = "qwen2.5-coder:7b"
REQUEST = str(uuid4())
TRACE = "trace-" + str(uuid4())
CAPABILITIES = {
    "version": "inventory.v1", "resource": "NUCLEO", "root": "/test/NUCLEO", "tool": "project_inventory",
    "ttl_seconds": 300,
    "limits": {
        "max_files": 500, "max_scanned": 4096, "max_bytes": 65536, "timeout_ms": 2000, "exclusions": [".git"],
    },
}
PROPOSAL = {
    **CAPABILITIES, "request_id": REQUEST, "trace_id": TRACE, "max_depth": 3,
    "state": "PROPOSED", "policy": "allow", "reason": "Lectura permitida.",
    "expires_at": "2027-01-01T10:00:00Z", "revision": "inventory.v1", "approval_required": True, "result": None,
}
INVENTORY = {
    "files": [{"path": "docs/guía.md", "depth": 2, "size_bytes": 150}], "count": 1,
    "truncated": False, "limit_reason": None, "skipped": 1, "skipped_symlinks": 1, "scanned": 4, "duration_ms": 10,
}
DONE = {**PROPOSAL, "state": "EXECUTED", "result": INVENTORY}


def reply(data, status=200, headers=""):
    """Intercambia solo el socket para probar el transporte HTTP sin servicios."""
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    line = f"HTTP/1.1 {status} Test\r\n{headers}Content-Length: {len(body)}\r\n\r\n"
    sock = Mock()
    sock.makefile.return_value = io.BytesIO(line.encode() + body)
    return sock


def sent(sock):
    return b"".join(call.args[0] for call in sock.sendall.call_args_list)


class NucleoClientTests(unittest.TestCase):
    def setUp(self):
        self.client = NucleoClient(URL, "test-key")
        self.connect = self.enterContext(patch("http.client.socket.create_connection"))

    def test_feature_must_be_explicitly_enabled(self):
        with patch.dict("os.environ", {"NUCLEO_TIMEOUT_SECONDS": "invalid"}, clear=True):
            self.assertIsNone(NucleoClient.from_env())
        with patch.dict("os.environ", {"NUCLEO_TASKS_ENABLED": "1"}, clear=True):
            with self.assertRaisesRegex(NucleoError, "NUCLEO_API_KEY"):
                NucleoClient.from_env()
        self.connect.assert_not_called()

    def test_code_requires_launcher_and_cannot_reuse_inventory_credentials_alone(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(NucleoError):
                self.client.code_status(REQUEST)
        self.connect.assert_not_called()

    def test_code_preview_and_lost_confirmation_only_send_reference_and_one_query(self):
        inventory_id = str(uuid4())
        path = "app/tools/local/echo_tool.py"
        preview = {
            "version": "code.v1", "request_id": REQUEST, "inventory_id": inventory_id,
            "model": MODEL, "path": path, "trace_id": TRACE, "state": "PROPOSED",
            "reason": "Revisa los cambios.", "analysis": "Ajustar el valor",
            "diff": f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-x = 1\n+x = 2",
            "expires_at": "2027-01-01T10:00:00Z", "backup": None,
        }
        done = {**preview, "state": "APPLIED", "backup": "/test/example.original"}
        first, lost, status = reply(preview), Mock(), reply(done)
        lost.makefile.side_effect = TimeoutError()
        self.connect.side_effect = [first, lost, status]
        with patch.dict(os.environ, {"NUCLEO_CODE_SESSION": "a" * 64}):
            self.assertEqual(self.client.code_review(REQUEST, inventory_id, path, MODEL, "cambia", True), preview)
            self.assertEqual(self.client.code_decide(REQUEST, TRACE, True), done)
        self.assertIn(b"X-Nucleo-Code: ", sent(first))
        self.assertTrue(sent(first).startswith(b"POST /agent/v1/code "))
        self.assertTrue(sent(lost).startswith(f"POST /agent/v1/code/{REQUEST} ".encode()))
        self.assertEqual(json.loads(sent(lost).split(b"\r\n\r\n")[1]), {"trace_id": TRACE, "approved": True})
        self.assertTrue(sent(status).startswith(f"GET /agent/v1/code/{REQUEST} ".encode()))
        self.assertEqual(self.connect.call_count, 3)

    def test_code_rejects_an_unrelated_diff_or_missing_backup(self):
        data = {
            "version": "code.v1", "request_id": REQUEST, "inventory_id": str(uuid4()), "model": MODEL,
            "path": "app/file.py", "trace_id": TRACE, "state": "PROPOSED", "analysis": "analysis",
            "reason": "test", "expires_at": "2027-01-01T10:00:00Z", "backup": None,
            "diff": "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new",
        }
        self.connect.side_effect = [
            reply(data), reply({**data, "state": "APPLIED", "diff": data["diff"].replace("x.py", "app/file.py")})
        ]
        with patch.dict(os.environ, {"NUCLEO_CODE_SESSION": "b" * 64}):
            for _ in range(2):
                with self.assertRaises(NucleoError):
                    self.client.code_status(REQUEST)

    def test_rejects_nonlocal_destinations_and_invalid_arguments_before_connecting(self):
        for base_url in ("http://localhost:8010", URL + "@example.org", URL + "/agent", "https://127.0.0.1:8010"):
            with self.assertRaises(NucleoError):
                NucleoClient(base_url, "test")
        with self.assertRaises(NucleoError):
            self.client.prepare(REQUEST, "/tmp", 2)
        with self.assertRaises(NucleoError):
            self.client.prepare(REQUEST, "NUCLEO", True)
        with self.assertRaises(NucleoError):
            self.client.status("../other")
        with self.assertRaises(NucleoError):
            self.client.decide(REQUEST, TRACE, 1)
        self.connect.assert_not_called()

    def test_direct_connection_ignores_proxy_and_refuses_redirect(self):
        self.connect.return_value = reply({}, 307, "Location: https://example.org\r\n")
        with patch.dict("os.environ", {
            "NUCLEO_TASKS_ENABLED": "1", "NUCLEO_API_KEY": "test-key", "NUCLEO_TIMEOUT_SECONDS": "3",
            "HTTP_PROXY": "http://example.org:8080", "ALL_PROXY": "http://example.org:8081",
        }, clear=True):
            with self.assertRaises(NucleoError):
                NucleoClient.from_env().capabilities()
        self.connect.assert_called_once()
        self.assertEqual(self.connect.call_args.args[:2], (("127.0.0.1", 8010), 3))

    def test_prepared_action_and_confirmation_share_session_without_resubmitting_payload(self):
        available, proposal, result = reply(CAPABILITIES), reply(PROPOSAL), reply(DONE)
        self.connect.side_effect = [available, proposal, result]
        self.assertEqual(self.client.capabilities(), CAPABILITIES)
        self.assertEqual(self.client.prepare(REQUEST, "NUCLEO", 3), PROPOSAL)
        self.assertEqual(self.client.decide(REQUEST, TRACE, True), DONE)
        for sock in (available, proposal, result):
            self.assertIn(b"Authorization: Bearer test-key", sent(sock))
        sessions = {sent(s).split(b"X-Nucleo-Session: ")[1].splitlines()[0] for s in (available, proposal, result)}
        self.assertEqual(len(sessions), 1)
        self.assertIn(f"X-Idempotency-Key: {REQUEST}".encode(), sent(proposal))
        self.assertEqual(json.loads(sent(proposal).split(b"\r\n\r\n")[1]), {"resource": "NUCLEO", "max_depth": 3})
        self.assertEqual(json.loads(sent(result).split(b"\r\n\r\n")[1]), {"trace_id": TRACE, "approved": True})

    def test_correcting_a_rejected_key_starts_a_fresh_local_session(self):
        rejected, accepted = reply({}, 401), reply(CAPABILITIES)
        self.connect.side_effect = [rejected, accepted]
        client = NucleoClient("http://127.0.0.1:8099", "old-test-key", timeout=3)
        with self.assertRaises(NucleoError) as error:
            client.capabilities()
        self.assertEqual(error.exception.code, "invalid_key")
        with patch.dict("os.environ", {"NUCLEO_API_KEY": "original"}):
            corrected = client.with_api_key("new-test-key")
            self.assertEqual(corrected.capabilities(), CAPABILITIES)
            self.assertEqual(os.environ["NUCLEO_API_KEY"], "original")
        self.assertEqual(self.connect.call_args.args[:2], (("127.0.0.1", 8099), 3))
        self.assertIn(b"Authorization: Bearer new-test-key", sent(accepted))
        self.assertNotIn(b"old-test-key", sent(accepted))
        sessions = {sent(s).split(b"X-Nucleo-Session: ")[1].splitlines()[0] for s in (rejected, accepted)}
        self.assertEqual(len(sessions), 2)

    def test_timeout_after_confirmation_queries_same_request_once(self):
        decision, status = Mock(), reply(DONE)
        decision.makefile.side_effect = TimeoutError()
        self.connect.side_effect = [decision, status]
        self.assertEqual(self.client.decide(REQUEST, TRACE, True), DONE)
        self.assertTrue(sent(decision).startswith(f"POST /agent/v1/inventory/{REQUEST} ".encode()))
        self.assertTrue(sent(status).startswith(f"GET /agent/v1/inventory/{REQUEST} ".encode()))

    def test_prepare_timeout_recovers_proposal_without_creating_another_request(self):
        state = reply(PROPOSAL)
        self.connect.side_effect = [TimeoutError(), state]
        self.assertEqual(self.client.prepare(REQUEST, "NUCLEO", 3), PROPOSAL)
        self.assertTrue(sent(state).startswith(f"GET /agent/v1/inventory/{REQUEST} ".encode()))

    def test_preserves_partial_result_and_reason(self):
        partial = {**INVENTORY, "truncated": True, "limit_reason": "timeout_ms"}
        self.connect.return_value = reply({**DONE, "result": partial})
        self.assertEqual(self.client.status(REQUEST)["result"], partial)

    def test_unconfirmed_write_never_reposted_or_reconciled_with_another_action(self):
        disconnected = Mock()
        disconnected.makefile.side_effect = ConnectionRefusedError()
        for status in (
            disconnected, reply(PROPOSAL), reply({**DONE, "trace_id": "trace-" + str(uuid4())}),
            reply({**DONE, "request_id": str(uuid4())}), reply({"detail": {"code": "unknown_request"}}, 404),
        ):
            self.connect.side_effect = [reply({}, 500), status]
            with self.assertRaises(NucleoUnconfirmed):
                self.client.decide(REQUEST, TRACE, True)
            self.assertTrue(sent(status).startswith(b"GET "))

    def test_invalid_confirmation_response_reconciles_using_status(self):
        self.connect.side_effect = [reply(b"invalid"), reply(DONE)]
        self.assertEqual(self.client.decide(REQUEST, TRACE, True), DONE)

    def test_explicit_rejections_are_not_retried_and_do_not_leak_server_text(self):
        for status, code in (
            (401, "invalid_key"), (403, "denied"), (404, "unknown_request"), (409, "conflict"), (422, "invalid_request"),
        ):
            self.connect.return_value = reply({"detail": {"code": code, "message": "secret-in-error"}}, status)
            with self.assertRaises(NucleoError) as caught:
                self.client.decide(REQUEST, TRACE, False)
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn("secret-in-error", str(caught.exception))
        self.assertEqual(self.connect.call_count, 5)

    def test_rejects_incompatible_inconsistent_or_oversized_results(self):
        for data in (
            {**DONE, "version": "unknown"}, {**DONE, "result": None}, {**DONE, "state": "DENIED"},
            {**DONE, "policy": "deny"}, {**DONE, "result": {**INVENTORY, "count": 2}},
            {**DONE, "result": {**INVENTORY, "truncated": True}},
            {**DONE, "result": {**INVENTORY, "files": [{"path": "../secret", "depth": 2, "size_bytes": 1}]}},
            {**DONE, "request_id": str(uuid4())}, {**DONE, "reason": "x" * (128 * 1024)},
        ):
            self.connect.return_value = reply(data)
            with self.assertRaises(NucleoError) as caught:
                self.client.status(REQUEST)
            self.assertEqual(caught.exception.code, "invalid_response")
