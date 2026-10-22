"""Скачивание страниц: вежливо, с повторами и браузерным User-Agent."""
from __future__ import annotations

import time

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
            time.sleep(POLITE_DELAY)
            return resp
        except requests.RequestException as e:  # noqa: PERF203
            last_error = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Не удалось загрузить {url}: {last_error}")
