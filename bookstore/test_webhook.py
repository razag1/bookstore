import hashlib
import hmac
import json
import os
import subprocess

from unittest.mock import patch
from django.test import SimpleTestCase


class WebhookTests(SimpleTestCase):

    def setUp(self):
        self.secret = "segredo-ficticio-para-testes"

        self.environment = patch.dict(
            os.environ,
            {
                "BOOKSTORE_WEBHOOK_SECRET": self.secret,
                "BOOKSTORE_DEPLOY_ENABLED": "false",
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

        self.payload = {
            "ref": "refs/heads/main",
            "deleted": False,
            "repository": {
                "full_name": "razag1/bookstore",
            },
        }

    def send_webhook(self, payload=None, event="push", signature=None):
        body = json.dumps(self.payload if payload is None else payload).encode("utf-8")

        if signature is None:
            signature = (
                "sha256="
                + hmac.new(
                    self.secret.encode("utf-8"),
                    body,
                    hashlib.sha256,
                ).hexdigest()
            )

        return self.client.post(
            "/update_server/",
            data=body,
            content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256=signature,
            HTTP_X_GITHUB_EVENT=event,
        )

    def test_valid_webhook(self):
        response = self.send_webhook()

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["status"], "authenticated")

    def test_invalid_signature(self):
        response = self.send_webhook(signature="sha256=invalid")

        self.assertEqual(response.status_code, 403)

    def test_missing_secret(self):
        with patch.dict(os.environ, {"BOOKSTORE_WEBHOOK_SECRET": ""}):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 503)

    def test_wrong_branch(self):
        payload = self.payload.copy()
        payload["ref"] = "refs/heads/develop"

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["status"], "ignored")

    def test_wrong_repository(self):
        payload = {
            **self.payload,
            "repository": {"full_name": "outro/repositorio"},
        }

        response = self.send_webhook(payload=payload)

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["status"], "ignored")

    def test_wrong_event(self):
        response = self.send_webhook(event="ping")

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["status"], "ignored")

    def test_invalid_json(self):
        body = b"{invalid-json"
        signature = (
            "sha256="
            + hmac.new(
                self.secret.encode("utf-8"),
                body,
                hashlib.sha256,
            ).hexdigest()
        )

        response = self.client.post(
            "/update_server/",
            data=body,
            content_type="application/json",
            HTTP_X_HUB_SIGNATURE_256=signature,
            HTTP_X_GITHUB_EVENT="push",
        )

        self.assertEqual(response.status_code, 400)

    def test_get_not_allowed(self):
        response = self.client.get("/update_server/")

        self.assertEqual(response.status_code, 405)

    @patch("bookstore.views.subprocess.run")
    def test_deploy_success(self, mock_run):
        mock_run.return_value.returncode = 0

        with patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "deployed")
        mock_run.assert_called_once()
        self.assertNotIn("BOOKSTORE_WEBHOOK_SECRET", mock_run.call_args.kwargs["env"])
        self.assertEqual(mock_run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    @patch("bookstore.views.subprocess.run")
    def test_deploy_already_running(self, mock_run):
        mock_run.return_value.returncode = 75

        with patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["status"], "already_running")

    @patch("bookstore.views.subprocess.run")
    def test_deploy_failure(self, mock_run):
        mock_run.return_value.returncode = 1
        mock_run.return_value.stdout = b"Disk quota exceeded: private-output\xff"
        mock_run.return_value.stderr = (
            b"bookstore: git_pull\nbookstore: poetry\n" + self.secret.encode()
        )

        with (
            patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}),
            self.assertLogs("bookstore.views", level="ERROR") as logs,
        ):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"status": "error"})
        self.assertEqual(
            logs.records[0].getMessage(),
            "Deploy falhou: etapa=poetry codigo=1 motivo=disk_quota",
        )

    @patch("bookstore.views.subprocess.run")
    def test_flock_file_error_is_not_contention(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            [], 66, b"", b"flock: cannot open lock file: Permission denied"
        )
        with (
            patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}),
            self.assertLogs("bookstore.views", level="ERROR") as logs,
        ):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 500)
        self.assertIn("etapa=flock/start codigo=66 motivo=permission", logs.output[0])

    @patch("bookstore.views.subprocess.run")
    def test_script_timeout(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess(
            [], 124, b"", b"bookstore: migrate\n"
        )
        with (
            patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}),
            self.assertLogs("bookstore.views", level="ERROR") as logs,
        ):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 504)
        self.assertIn("etapa=migrate codigo=124", logs.output[0])

    @patch("bookstore.views.subprocess.run")
    def test_deploy_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(
            cmd="flock",
            timeout=55,
        )

        with (
            patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}),
            self.assertLogs("bookstore.views", level="ERROR"),
        ):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["status"], "timeout")

    @patch("bookstore.views.subprocess.run")
    def test_deploy_execution_error(self, mock_run):
        mock_run.side_effect = OSError(11, self.secret)

        with (
            patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}),
            self.assertLogs("bookstore.views", level="ERROR") as logs,
        ):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["status"], "error")
        self.assertIn("errno=11", logs.output[0])
        self.assertNotIn(self.secret, logs.output[0])

    @patch("bookstore.views.subprocess.run")
    def test_invalid_signature_never_runs_deploy(self, mock_run):
        for signature in ("sha256=invalid", "sha256=inválida"):
            with patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}):
                response = self.send_webhook(signature=signature)
            self.assertEqual(response.status_code, 403)
        mock_run.assert_not_called()
