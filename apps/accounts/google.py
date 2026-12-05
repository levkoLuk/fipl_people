"""Google OpenID Connect: одноразовая сессия входа и проверка ID token."""

import base64
import hashlib
import secrets
import time

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.shortcuts import redirect
from django.utils.crypto import constant_time_compare
from jose import jwt
from jose.exceptions import JOSEError
from oauthlib.oauth2 import OAuth2Error
from requests_oauthlib import OAuth2Session

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
KEYS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
LOGIN_SESSION_KEY = "google_login"
LOGIN_TTL = 600
REQUEST_TIMEOUT = 10


def start(request, callback, next_url):
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
    with OAuth2Session(settings.GOOGLE_OAUTH_CLIENT_ID, redirect_uri=callback, scope=("openid", "email")) as client:
        url, state = client.authorization_url(
            AUTHORIZE_URL,
            nonce=nonce,
            code_challenge=challenge.rstrip(b"=").decode("ascii"),
            code_challenge_method="S256",
            hd=settings.ALLOWED_EMAIL_DOMAIN,
        )
    request.session[LOGIN_SESSION_KEY] = {
        "state": state,
        "nonce": nonce,
        "verifier": verifier,
        "callback": callback,
        "next": next_url,
        "started_at": int(time.time()),
    }
    return redirect(url)


def verified_identity(request):
    flow = request.session.get(LOGIN_SESSION_KEY)
    if not flow or not constant_time_compare(flow["state"], request.GET.get("state", "")):
        raise ValidationError("Не удалось подтвердить запрос на вход. Начните вход заново.")
    request.session.pop(LOGIN_SESSION_KEY)
    code = request.GET.get("code")
    if not code or request.GET.get("error") or time.time() - flow["started_at"] > LOGIN_TTL:
        raise ValidationError("Вход отменён или время ожидания истекло. Попробуйте ещё раз.")

    try:
        with OAuth2Session(settings.GOOGLE_OAUTH_CLIENT_ID, redirect_uri=flow["callback"]) as client:
            token = client.fetch_token(
                TOKEN_URL,
                code=code,
                code_verifier=flow["verifier"],
                client_secret=settings.GOOGLE_OAUTH_CLIENT_SECRET,
                include_client_id=True,
                timeout=REQUEST_TIMEOUT,
            )
        claims = _verify_token(token, flow["nonce"])
    except (requests.RequestException, OAuth2Error, JOSEError, ValueError, KeyError, TypeError) as exc:
        raise ValidationError("Не удалось завершить вход через Google. Попробуйте ещё раз.") from exc
    return claims, flow["next"]


def _verify_token(token, nonce):
    response = requests.get(KEYS_URL, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    client_id = settings.GOOGLE_OAUTH_CLIENT_ID
    claims = jwt.decode(
        token["id_token"],
        response.json(),
        algorithms=["RS256"],
        audience=client_id,
        issuer=ISSUERS,
        access_token=token.get("access_token"),
        options={"require_exp": True, "require_iat": True, "require_aud": True, "require_iss": True, "require_sub": True},
    )
    if not constant_time_compare(claims.get("nonce", ""), nonce) or claims.get("azp", client_id) != client_id:
        raise ValidationError("Google не подтвердил запрос на вход. Попробуйте ещё раз.")
    return claims
