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
        mock_run.return_value.stderr = "Falha simulada"

        with patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["status"], "error")

    @patch("bookstore.views.subprocess.run")
    def test_deploy_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(
            cmd="flock",
            timeout=45,
        )

        with patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["status"], "timeout")

    @patch("bookstore.views.subprocess.run")
    def test_deploy_execution_error(self, mock_run):
        mock_run.side_effect = OSError("Erro simulado")

        with patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}):
            response = self.send_webhook()

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["status"], "error")

    @patch("bookstore.views.subprocess.run")
    def test_invalid_signature_never_runs_deploy(self, mock_run):
        with patch.dict(os.environ, {"BOOKSTORE_DEPLOY_ENABLED": "true"}):
            response = self.send_webhook(signature="sha256=invalid")

        self.assertEqual(response.status_code, 403)
        mock_run.assert_not_called()
