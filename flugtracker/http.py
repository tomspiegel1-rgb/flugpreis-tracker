"""Kleiner HTTP-Client (nur Standardbibliothek) mit Wiederholversuchen."""
from __future__ import annotations

import json
import logging
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

USER_AGENT = "flugpreis-tracker/1.0"


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


SYSTEM_CA = "/etc/ssl/cert.pem"


def ssl_context() -> ssl.SSLContext:
    """Normale Zertifikatsprüfung. Dem Python von python.org fehlt auf dem Mac oft die
    Liste der Zertifikatsstellen – dann die von macOS verwenden."""
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and ssl.get_default_verify_paths().cafile is None and os.path.exists(SYSTEM_CA):
        ctx.load_verify_locations(SYSTEM_CA)
    return ctx


def _redact(url: str) -> str:
    """Schlüssel nie ins Log schreiben."""
    url = re.sub(r"/bot[^/]+/", "/bot***/", url)
    parts = urllib.parse.urlsplit(url)
    q = [
        (k, "***" if k.lower() in ("api_key", "token", "key") else v)
        for k, v in urllib.parse.parse_qsl(parts.query)
    ]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q)))


def request_json(
    url: str,
    params: dict | None = None,
    headers: dict | None = None,
    method: str = "GET",
    data: dict | None = None,
    timeout: float = 60,
    retries: int = 3,
    backoff: float = 3.0,
    sleep=time.sleep,
) -> dict:
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        url = f"{url}?{urllib.parse.urlencode(clean)}"
    body = None
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    if data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"

    last: ApiError | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_context()) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:300]
            retryable = e.code in (429, 500, 502, 503, 504)
            last = ApiError(f"HTTP {e.code}: {text}", status=e.code, retryable=retryable)
            if not retryable:
                raise last
            wait = 60 if e.code == 429 else backoff * attempt
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = ApiError(f"Netzwerkfehler: {e}", retryable=True)
            wait = backoff * attempt
        except json.JSONDecodeError as e:
            last = ApiError(f"Ungültiges JSON: {e}", retryable=True)
            wait = backoff * attempt
        log.warning("Versuch %d/%d fehlgeschlagen (%s) für %s", attempt, retries, last, _redact(url))
        if attempt < retries:
            sleep(wait)
    assert last is not None
    raise last
