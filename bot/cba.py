"""Цена золота Центрального банка Армении (драм за 1 грамм золота 999.9).

Официальный SOAP-сервис ЦБ: https://api.cba.am/exchangerates.asmx, код XAU.
Если ЦБ недоступен, бот просто публикует посты без сравнения.
"""
from __future__ import annotations

import re

from . import http

URL = "https://api.cba.am/exchangerates.asmx"
BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
    '<soap:Body><ExchangeRatesLatestByISO xmlns="http://www.cba.am/"><ISO>XAU</ISO>'
    "</ExchangeRatesLatestByISO></soap:Body></soap:Envelope>"
)


def parse_gold_rate(xml: str) -> tuple[float | None, str]:
    """-> (драм за грамм, дата 'ДД.ММ.ГГГГ')."""
    rate = re.search(r"<Rate>([\d.]+)</Rate>", xml)
    date = re.search(r"<CurrentDate>(\d{4})-(\d{2})-(\d{2})", xml)
    value = float(rate.group(1)) if rate else None
    date_txt = f"{date.group(3)}.{date.group(2)}.{date.group(1)}" if date else ""
    if value is not None and not 5_000 < value < 500_000:   # защита от странных данных
        value = None
    return value, date_txt


def gold_rate() -> tuple[float | None, str]:
    try:
        resp = http.post(
            URL,
            data=BODY.encode("utf-8"),
            headers={
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": "http://www.cba.am/ExchangeRatesLatestByISO",
            },
            retries=2,
        )
        return parse_gold_rate(resp.text)
    except Exception as e:  # ЦБ недоступен — работаем без сравнения
        print(f"Цена золота ЦБ недоступна: {e}")
        return None, ""
