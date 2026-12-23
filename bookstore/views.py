import hashlib
import hmac
import json
import logging
import os
import re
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


def _log_deploy_failure(code, stdout, stderr):
    # Git e Poetry podem incluir credenciais nas duas saídas. Registre só rótulos fixos.
    stages = re.findall(
        rb"^bookstore: (branch|git_pull|poetry|migrate|collectstatic)$",
        stderr or b"",
        re.MULTILINE,
    )
    stage = stages[-1].decode("ascii") if stages else "flock/start"
    output = ((stdout or b"") + b"\n" + (stderr or b"")).lower()
    reason = "timeout" if code in (124, "timeout") else "unknown"
    for pattern, label in (
        (b"permission denied", "permission"),
        (b"no such file or directory", "missing_file"),
        (b"no space left", "disk_full"),
        (b"disk quota exceeded", "disk_quota"),
        (b"resource temporarily unavailable", "resource_limit"),
        (b"no locks available", "lock_unavailable"),
        (b"could not resolve", "dns"),
        (b"failed to connect", "connection"),
        (b"proxy connect aborted", "proxy"),
        (b"returned error: 403", "http_forbidden"),
        (b"terminal prompts disabled", "git_auth"),
        (b"authentication failed", "git_auth"),
        (b"not possible to fast-forward", "git_diverged"),
        (b"database is locked", "sqlite_busy"),
    ):
        if pattern in output:
            reason = label
            break
    logger.error("Deploy falhou: etapa=%s codigo=%s motivo=%s", stage, code, reason)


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

    if not signature.isascii() or not hmac.compare_digest(signature, expected_signature):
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

    env = os.environ.copy()
    env.pop("BOOKSTORE_WEBHOOK_SECRET", None)

    try:
        result = subprocess.run(
            [
                "/usr/bin/flock",
                "-n",
                "-E",
                "75",
                "/home/razag/.bookstore-deploy.lock",
                # Limite o grupo inteiro antes de liberar o lock.
                "/usr/bin/timeout",
                "-k",
                "5s",
                "45s",
                "/bin/bash",
                "/home/razag/bookstore/scripts/deploy.sh",
            ],
            cwd="/home/razag/bookstore",
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=55,
            check=False,
        )

    except subprocess.TimeoutExpired as exc:
        _log_deploy_failure("timeout", exc.stdout, exc.stderr)
        return JsonResponse({"status": "timeout"}, status=504)
    except OSError as exc:
        logger.error("Não foi possível iniciar o deploy: errno=%s", exc.errno)
        return JsonResponse({"status": "error"}, status=500)

    if result.returncode == 75:
        return JsonResponse({"status": "already_running"}, status=409)

    if result.returncode != 0:
        _log_deploy_failure(result.returncode, result.stdout, result.stderr)
        if result.returncode == 124:
            return JsonResponse({"status": "timeout"}, status=504)
        return JsonResponse({"status": "error"}, status=500)

    return JsonResponse({"status": "deployed"}, status=200)
