from django.conf import settings
from django.contrib.auth import get_user_model
from django.http.request import split_domain_port
from rest_framework.authentication import BaseAuthentication


DEMO_USERNAME = "studio-local-demo"
LOOPBACK_PEERS = {"127.0.0.1", "::1"}
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]"}


class LocalDemoAuthentication(BaseAuthentication):
    def authenticate(self, request):
        if not settings.DEMO_MODE or request.META.get("REMOTE_ADDR") not in LOOPBACK_PEERS:
            return None

        # Next rewrites the backend-facing Host and supplies the original here.
        request.get_host()
        forwarded_host = request.headers.get("X-Forwarded-Host")
        if forwarded_host is not None and split_domain_port(forwarded_host)[0] not in LOOPBACK_HOSTS:
            return None

        origin = request.headers.get("Origin")
        loopback_origin = {"http://localhost:8000", "http://127.0.0.1:8000"}
        if origin and origin not in settings.DEVELOPMENT_ORIGINS | loopback_origin:
            return None
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            return None

        user, _ = get_user_model().objects.get_or_create(username=DEMO_USERNAME)
        return user, None
