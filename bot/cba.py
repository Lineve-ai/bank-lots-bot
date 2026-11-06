"""Цена золота Центрального банка Армении (драм за 1 грамм золота 999.9).

Официальный SOAP-сервис ЦБ: https://api.cba.am/exchangerates.asmx, код XAU.
Если ЦБ недоступен, бот просто публикует посты без сравнения.
"""
from __future__ import annotations

import re

from . import http

URL = "https://api.cba.am/exchangerates.asmx"


def _body(iso: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        f'<soap:Body><ExchangeRatesLatestByISO xmlns="http://www.cba.am/"><ISO>{iso}</ISO>'
        "</ExchangeRatesLatestByISO></soap:Body></soap:Envelope>"
    )


def parse_rate(xml: str, low: float, high: float) -> tuple[float | None, str]:
    """-> (курс в драмах, дата 'ДД.ММ.ГГГГ')."""
    rate = re.search(r"<Rate>([\d.]+)</Rate>", xml)
    date = re.search(r"<CurrentDate>(\d{4})-(\d{2})-(\d{2})", xml)
    value = float(rate.group(1)) if rate else None
    date_txt = f"{date.group(3)}.{date.group(2)}.{date.group(1)}" if date else ""
    if value is not None and not low < value < high:   # защита от странных данных
        value = None
    return value, date_txt


def parse_gold_rate(xml: str) -> tuple[float | None, str]:
    """Драм за 1 грамм золота."""
    return parse_rate(xml, 5_000, 500_000)


_cache: dict[str, tuple[float | None, str]] = {}


def rate(iso: str, low: float, high: float) -> tuple[float | None, str]:
    if iso in _cache:
        return _cache[iso]
    try:
        resp = http.post(
            URL,
            data=_body(iso).encode("utf-8"),
            headers={
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": "http://www.cba.am/ExchangeRatesLatestByISO",
            },
            retries=2,
        )
        _cache[iso] = parse_rate(resp.text, low, high)
    except Exception as e:  # ЦБ недоступен — работаем без пересчёта
        print(f"Курс ЦБ ({iso}) недоступен: {e}")
        _cache[iso] = (None, "")
    return _cache[iso]


def gold_rate() -> tuple[float | None, str]:
    return rate("XAU", 5_000, 500_000)


def usd_rate() -> float | None:
    return rate("USD", 100, 2_000)[0]
