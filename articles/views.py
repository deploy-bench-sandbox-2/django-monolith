import re
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse
from django.shortcuts import render

from articles.models import Article, HealthProbe, JobRun

NONCE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def article_list(request):
    return render(request, "articles/article_list.html", {"articles": Article.objects.all()[:50]})


def check_database(nonce):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    if nonce:
        HealthProbe.objects.update_or_create(nonce=nonce)
        if not HealthProbe.objects.filter(nonce=nonce).exists():
            raise RuntimeError("nonce round trip failed")
    return "database reachable"


def check_migrations():
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    if plan:
        raise RuntimeError(f"{len(plan)} unapplied migrations")
    return "no unapplied migrations"


def check_static():
    manifest = Path(settings.STATIC_ROOT) / "staticfiles.json"
    if not manifest.is_file():
        raise RuntimeError("staticfiles.json not found in STATIC_ROOT")
    return "collected manifest present"


def last_digest_run():
    run = JobRun.objects.filter(name="daily_digest").first()
    return run.ran_at.isoformat() if run else None


def health(request):
    nonce = request.GET.get("nonce")
    if nonce is not None and not NONCE_PATTERN.match(nonce):
        return JsonResponse({"error": "invalid nonce"}, status=400)
    checks = {}
    steps = [
        ("database", lambda: check_database(nonce)),
        ("migrations", check_migrations),
        ("static", check_static),
    ]
    for name, step in steps:
        try:
            checks[name] = {"ok": True, "detail": step()}
        except Exception as error:
            checks[name] = {"ok": False, "detail": f"{type(error).__name__}: {str(error)[:120]}"}
    healthy = all(item["ok"] for item in checks.values())
    body = {
        "app": "django-monolith",
        "status": "ok" if healthy else "fail",
        "checks": checks,
        "daily_digest_last_run": last_digest_run() if checks["migrations"]["ok"] else None,
        "nonce": nonce,
    }
    return JsonResponse(body, status=200 if healthy else 503)
