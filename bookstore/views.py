import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import subprocess

from django.http import (
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseForbidden,
    JsonResponse,
)
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def update_server(request):
    secret = os.getenv("BOOKSTORE_WEBHOOK_SECRET")

    if not secret:
        return HttpResponse("Webhook não configurado.", status=503)

    signature = request.headers.get("X-Hub-Signature-256", "")

    expected_signature = (
        "sha256="
        + hmac.new(
            secret.encode("utf-8"),
            request.body,
            hashlib.sha256,
        ).hexdigest()
    )

    if not hmac.compare_digest(signature, expected_signature):
        return HttpResponseForbidden("Assinatura inválida.")

    if request.headers.get("X-GitHub-Event") != "push":
        return JsonResponse({"status": "ignored"}, status=202)

    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return HttpResponseBadRequest("JSON inválido.")

    if not isinstance(payload, dict):
        return HttpResponseBadRequest("Payload inválido.")

    repository = payload.get("repository", {})

    if not isinstance(repository, dict):
        return HttpResponseBadRequest("Repositório inválido.")

    if (
        payload.get("ref") != "refs/heads/main"
        or repository.get("full_name") != "razag1/bookstore"
        or payload.get("deleted")
    ):
        return JsonResponse({"status": "ignored"}, status=202)

    if os.getenv("BOOKSTORE_DEPLOY_ENABLED") != "true":
        return JsonResponse(
            {
                "status": "authenticated",
                "message": "Webhook validado. Deploy ainda não ativado.",
            },
            status=202,
        )

    lock_file = Path.home() / ".bookstore-deploy.lock"

    try:
        result = subprocess.run(
            [
                "flock",
                "-n",
                "-E",
                "75",
                str(lock_file),
                "bash",
                "/home/razag/bookstore/scripts/deploy.sh",
            ],
            cwd="/home/razag/bookstore",
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
        )

    except subprocess.TimeoutExpired:
        logger.error("Deploy excedeu o tempo limite.")
        return JsonResponse({"status": "timeout"}, status=504)
    except OSError:
        logger.exception("Não foi possível iniciar o deploy.")
        return JsonResponse({"status": "error"}, status=500)

    if result.returncode == 75:
        return JsonResponse({"status": "already_running"}, status=409)

    if result.returncode != 0:
        logger.error(
            "Deploy falhou com código %s: %s", result.returncode, result.stderr[-1000:]
        )
        return JsonResponse({"status": "error"}, status=500)

    return JsonResponse({"status": "deployed"}, status=200)
