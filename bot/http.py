"""Скачивание страниц: вежливо, с повторами и браузерным User-Agent."""
from __future__ import annotations

import time
from urllib.parse import urlparse

import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept-Language": "hy-AM,hy;q=0.9,ru;q=0.8,en;q=0.7",
}

_session = requests.Session()
_session.headers.update(HEADERS)

# Пауза между запросами к одному сайту, чтобы не нагружать банки
POLITE_DELAY = 1.5
# Сайты, которые отвечают «429 Too Many Requests» на обычный темп, — ходим к ним медленнее
SLOW_HOSTS = {"www.grav.am": 4.0, "grav.am": 4.0}


def get(url: str, *, retries: int = 3, **kwargs) -> requests.Response:
    return _request("GET", url, retries=retries, **kwargs)


def post(url: str, *, retries: int = 3, **kwargs) -> requests.Response:
    return _request("POST", url, retries=retries, **kwargs)


def _request(method: str, url: str, *, retries: int, **kwargs) -> requests.Response:
    kwargs.setdefault("timeout", 30)
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            resp = _session.request(method, url, **kwargs)
            resp.raise_for_status()
            if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
                resp.encoding = "utf-8"
            time.sleep(SLOW_HOSTS.get(urlparse(url).hostname or "", POLITE_DELAY))
            return resp
        except requests.RequestException as e:  # noqa: PERF203
            last_error = e
            time.sleep(_backoff(e, attempt))
    raise RuntimeError(f"Не удалось загрузить {url}: {last_error}")


def _backoff(error: Exception, attempt: int) -> float:
    """Сколько ждать перед повтором. На «429 Too Many Requests» — сколько просит сайт
    (Retry-After, не больше минуты) или 20/40/60 с; на прочие ошибки — 3/6/9 с."""
    resp = getattr(error, "response", None)
    if resp is not None and resp.status_code == 429:
        try:
            return min(float(resp.headers.get("Retry-After", "")), 60.0)
        except ValueError:
            return 20.0 * (attempt + 1)
    return 3.0 * (attempt + 1)
