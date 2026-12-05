"""Оформление постов и отправка в Telegram-канал."""
from __future__ import annotations

import html
import json
import re
import time

import requests

from .market import compare as market_compare
from .models import CATEGORIES, HASHTAGS, Lot, cut_text, detect_flags
from .ru import headline
from .state import Change

EMOJI = {
    "apartment": "🏢",
    "house": "🏡",
    "land": "🌳",
    "commercial": "🏬",
    "car": "🚗",
    "gold": "💍",
    "other": "📦",
}

REGION_TAGS = {
    "Ереван": "#Ереван",
    "Арагацотн": "#Арагацотн",
    "Арарат": "#Арарат",
    "Армавир": "#Армавир",
    "Гегаркуник": "#Гегаркуник",
    "Котайк": "#Котайк",
    "Лори": "#Лори",
    "Ширак": "#Ширак",
    "Сюник": "#Сюник",
    "Тавуш": "#Тавуш",
    "Вайоц Дзор": "#ВайоцДзор",
}


def money(value: int | None) -> str:
    if not value:
        return "цена по запросу"
    return f"{value:,}".replace(",", " ") + " ֏"


CAPTION_LIMIT = 1024   # столько символов Telegram разрешает в подписи к фото


def plain_len(text: str) -> int:
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)))


def format_post(change: Change) -> str:
    """Пост целиком. Если у лота есть фото, текст ужимается до лимита подписи,
    чтобы пост ушёл с фотографией (сокращается армянский оригинал)."""
    for desc_limit in (400, 250, 120, 0):
        text = _format(change, desc_limit)
        if not change.lot.photo or plain_len(text) <= CAPTION_LIMIT:
            return text
    return text


def _format(change: Change, desc_limit: int) -> str:
    lot = change.lot
    e = html.escape
    extra = lot.extra or {}
    cat = CATEGORIES.get(lot.category, "Другое")
    head = headline(lot)
    lines: list[str] = []
    if change.kind == "price_drop":
        drop = (change.old_price or 0) - (lot.price or 0)
        pct = round(100 * drop / change.old_price) if change.old_price else 0
        lines.append(f"📉 <b>Цена снижена на {pct}%</b>")
    badge = extra.get("badge")
    if badge:
        lines.append(f"<b>{e(badge)}</b>")
    lines.append(f"{EMOJI.get(lot.category, '📦')} <b>{e(cat)}</b> · {e(lot.source_name)}")
    lines.append("")
    if head:
        # русская выжимка сверху, армянский текст банка — в свёрнутой цитате ниже
        lines.append(f"<b>{e(head)}</b>")
    else:
        lines.append(f"<b>{e(lot.title)}</b>")
        if lot.address and lot.address != lot.title:
            lines.append(f"📍 {e(lot.address)}")
        if lot.description and desc_limit:
            lines.append(e(_cut(lot.description, desc_limit)))
    lines.append("")
    gold_mode = extra.get("gold_mode")
    if gold_mode == "bundle":
        lines.append(f"💰 <b>{money(lot.price)}</b> за всю партию")
    elif gold_mode == "items":
        lines.append(f"💰 от <b>{money(lot.price)}</b> за лот")
    elif gold_mode == "single":
        lines.append(f"💰 <b>{money(lot.price)}</b>")
    if gold_mode:
        if extra.get("gold_check"):
            lines.append(e(extra["gold_check"]))
            rate_date = f" на {extra['rate_date']}" if extra.get("rate_date") else ""
            only = "" if gold_mode == "single" else "; считаем только изделия без камней"
            lines.append(f"<i>Цена золота ЦБ{rate_date}: {money(round(extra['rate']))} за 1 г (999){only}</i>")
        if extra.get("stones"):
            lines.append(f"💎 Есть изделия с бриллиантами: {extra['stones']}")
        if extra.get("album"):
            from .sources.fastbank_gold import album_line
            lines.append("")
            lines.append("📸 <b>В альбоме</b> (по порядку фото):")
            lines += [f'<a href="{e(it["url"], quote=True)}">{e(album_line(i, it))}</a>'
                      for i, it in enumerate(extra["album"], 1)]
    elif change.kind == "price_drop" and change.old_price:
        lines.append(f"💰 <s>{money(change.old_price)}</s> → <b>{money(lot.price)}</b>")
    elif lot.start_price and lot.price and lot.start_price > lot.price:
        pct = round(100 * (lot.start_price - lot.price) / lot.start_price)
        lines.append(f"💰 <b>{money(lot.price)}</b> (начальная {money(lot.start_price)}, −{pct}%)")
    elif extra.get("price_text"):
        lines.append(f"💰 <b>{e(extra['price_text'])}</b>")
    else:
        lines.append(f"💰 <b>{money(lot.price)}</b>")
    if extra.get("price_note"):
        lines.append(e(extra["price_note"]))
    match = extra.get("auction_match")
    if match:
        price_txt = f": стартовая цена {money(match.get('price'))}" if match.get("price") else ""
        lines.append(f'🔨 Этот объект уже на аукционе на бирже{price_txt} — <a href="{e(match["url"], quote=True)}">смотреть</a>')
    market = market_compare(lot)
    if market:
        lines.append(e(market))
    flags = detect_flags(" ".join([lot.title, lot.description, extra.get("text", "")]), lot.category)
    if flags:
        lines.append("⚠️ " + e(" · ".join(f[0].upper() + f[1:] for f in flags)))
    auction = auction_ru(extra.get("auction", ""))
    if auction:
        lines.append(f"🔨 {e(auction)}")
    if head:
        original = [lot.title]
        if lot.address and lot.address not in lot.title:
            original.append(lot.address)
        if lot.description and desc_limit and lot.description not in (lot.title, lot.address):
            original.append(_cut(lot.description, desc_limit))
        lines.append("<blockquote expandable>🇦🇲 " + e("\n".join(original)) + "</blockquote>")
    lines.append(f'🔗 <a href="{e(lot.url, quote=True)}">Первоисточник</a>')
    pdf = extra.get("pdf")
    if pdf:
        lines.append(f'📄 <a href="{e(pdf, quote=True)}">Описание (PDF)</a>')
    tags = [HASHTAGS.get(lot.category, "#другое")]
    if lot.region in REGION_TAGS:
        tags.append(REGION_TAGS[lot.region])
    lines.append("")
    lines.append(" ".join(tags))
    lines.append(f"<i>{e(extra.get('footer') or 'Информация с сайта продавца. Проверяйте условия у банка.')}</i>")
    return "\n".join(lines)


def auction_ru(note: str) -> str:
    """«Աճուրդը՝ 22.10.2026թ.-ից» -> «Аукцион с 22.10.2026», «…-ին» -> «Аукцион 19.10.2026»."""
    m = re.search(r"Աճուրդ\w*\s*[՝:]?\s*(\d{1,2}\.\d{1,2}\.\d{4})\s*թ?\.?\s*-?\s*(ից|ին)?", note or "")
    if not m:
        return note
    return ("Аукцион с " if m.group(2) == "ից" else "Аукцион ") + m.group(1)


def album_photos(lot: Lot) -> list[str] | None:
    """Ссылки на фото альбома лота (если он есть)."""
    album = (lot.extra or {}).get("album")
    return [it["photo"] for it in album if it.get("photo")] if album else None


def _cut(text: str, limit: int) -> str:
    return cut_text(text, limit)


class TelegramChannel:
    API = "https://api.telegram.org/bot{token}/{method}"

    def __init__(self, token: str, channel: str, pause: float = 3.5):
        self.token = token
        self.channel = channel
        self.pause = pause  # Telegram ограничивает частоту постов в канал

    def _call(self, method: str, payload: dict) -> dict:
        for attempt in range(4):
            resp = requests.post(self.API.format(token=self.token, method=method), data=payload, timeout=30)
            data = resp.json()
            if data.get("ok"):
                return data
            retry = (data.get("parameters") or {}).get("retry_after")
            if retry:
                time.sleep(int(retry) + 1)
                continue
            raise RuntimeError(f"Telegram {method}: {data.get('description')}")
        raise RuntimeError(f"Telegram {method}: слишком много повторов")

    def edit(self, message_id: int, text: str) -> None:
        """Правит опубликованный пост: сначала как подпись к фото, если не вышло — как текст."""
        base = {"chat_id": self.channel, "message_id": message_id, "parse_mode": "HTML"}
        try:
            self._call("editMessageCaption", {**base, "caption": text})
        except RuntimeError as exc:
            if "not modified" in str(exc):
                return
            self._call("editMessageText", {**base, "text": text, "disable_web_page_preview": "true"})
        time.sleep(self.pause)

    def post(self, text: str, photo: str = "", album: list[str] | None = None) -> int | None:
        """Публикует пост и возвращает номер сообщения в канале (для ссылок из подборки).
        album — ссылки на фото (2–10): уходят альбомом, текст — подписью к нему
        (или отдельным сообщением следом, если длиннее лимита подписи)."""
        if album and len(album) >= 2:
            fits = plain_len(text) <= CAPTION_LIMIT
            media = [{"type": "photo", "media": url} for url in album[:10]]
            if fits:
                media[0].update(caption=text, parse_mode="HTML")
            try:
                data = self._call("sendMediaGroup", {"chat_id": self.channel, "media": json.dumps(media)})
                time.sleep(self.pause)
                if fits:
                    return ((data.get("result") or [{}])[0]).get("message_id")
            except RuntimeError as exc:
                print(f"Альбом не отправился ({exc}) — отправим обычным постом")
        if photo and plain_len(text) <= CAPTION_LIMIT:
            try:
                data = self._call("sendPhoto", {"chat_id": self.channel, "photo": photo, "caption": text, "parse_mode": "HTML"})
                time.sleep(self.pause)
                return (data.get("result") or {}).get("message_id")
            except RuntimeError:
                pass  # фото не загрузилось — отправим текстом
        data = self._call(
            "sendMessage",
            {"chat_id": self.channel, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"},
        )
        time.sleep(self.pause)
        return (data.get("result") or {}).get("message_id")
