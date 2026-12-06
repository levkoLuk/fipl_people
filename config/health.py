import os
import re

from django.db import DatabaseError, connection, transaction
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

RELEASE = os.environ.get("FIPLHUB_RELEASE_SHA", "")


@never_cache
@require_GET
def readiness(request):
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            if connection.vendor == "postgresql":
                cursor.execute("SET LOCAL statement_timeout = '2s'")
            cursor.execute("SELECT 1")
            ready = cursor.fetchone() == (1,)
    except DatabaseError:
        ready = False
    if not ready or not re.fullmatch(r"[0-9a-f]{40}", RELEASE):
        return HttpResponse("unavailable", status=503, content_type="text/plain")
    return HttpResponse(RELEASE, content_type="text/plain")
