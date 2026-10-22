"""Один запуск бота: собрать лоты -> найти новые и подешевевшие -> опубликовать.

Запуск:  python -m bot.main
Настройки через переменные окружения:
  TELEGRAM_BOT_TOKEN   токен от @BotFather
  TELEGRAM_CHANNEL     @имя_канала или числовой id
  DRY_RUN=1            ничего не отправлять, только показать посты в логе
  MAX_POSTS_PER_RUN    сколько постов максимум за один запуск (по умолчанию 15)
  FIRST_RUN_POSTS      сколько постов опубликовать при самом первом запуске (по умолчанию 5),
                       остальные лоты просто запоминаются, чтобы не завалить канал
  SOURCES              список источников через запятую (по умолчанию все)
"""
from __future__ import annotations

import os
import sys
import traceback
from collections import Counter
from pathlib import Path

from .models import CATEGORIES
from .sources import SOURCES
from .state import State
from .telegram import TelegramChannel, format_post

STATE_PATH = Path(__file__).resolve().parent.parent / "data" / "state.json"


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def collect(names: list[str]):
    lots, ok, report = [], set(), []
    for name in names:
        try:
            got = SOURCES[name]()
            lots.extend(got)
            ok.add(name)
            by_cat = Counter(CATEGORIES.get(l.category, l.category) for l in got)
            report.append(f"✅ {name}: {len(got)} лотов ({', '.join(f'{k} {v}' for k, v in by_cat.most_common())})")
        except Exception as e:  # один сломанный сайт не должен останавливать остальные
            report.append(f"❌ {name}: {e}")
            traceback.print_exc()
    return lots, ok, report


def run() -> int:
    dry = os.environ.get("DRY_RUN", "").strip() not in ("", "0", "false", "no")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    channel = os.environ.get("TELEGRAM_CHANNEL", "").strip()
    if not dry and (not token or not channel):
        print("Нет TELEGRAM_BOT_TOKEN или TELEGRAM_CHANNEL — запускаю в режиме DRY_RUN")
        dry = True

    names = [s.strip() for s in os.environ.get("SOURCES", ",".join(SOURCES)).split(",") if s.strip() in SOURCES]
    state = State(STATE_PATH)
    first_run = state.is_empty

    lots, sources_ok, report = collect(names)
    changes = state.diff(lots)
    # сначала подешевевшие, потом новые
    changes.sort(key=lambda c: 0 if c.kind == "price_drop" else 1)

    limit = env_int("FIRST_RUN_POSTS", 5) if first_run else env_int("MAX_POSTS_PER_RUN", 15)
    to_post = changes[:limit]
    channel_api = None if dry else TelegramChannel(token, channel)

    posted = 0
    for change in to_post:
        text = format_post(change)
        if dry:
            print("-" * 60 + "\n" + text)
        else:
            try:
                channel_api.post(text, change.lot.photo)
            except Exception as e:
                print(f"Не удалось отправить {change.lot.key}: {e}")
                continue
        state.remember(change.lot, posted=not dry)
        posted += 1

    if first_run:
        # Первый запуск: запоминаем всё остальное без публикации
        for lot in lots:
            if lot.key not in state.lots:
                state.remember(lot, posted=False)
    state.mark_seen(lots, sources_ok)
    if not dry:
        state.save()

    new = sum(1 for c in changes if c.kind == "new")
    drops = sum(1 for c in changes if c.kind == "price_drop")
    summary = "\n".join(
        report
        + [
            "",
            f"Всего лотов: {len(lots)} · новых: {new} · подешевели: {drops} · опубликовано: {posted}"
            + (" (тестовый режим, в канал ничего не ушло)" if dry else "")
            + (" · первый запуск: остальные лоты запомнены без публикации" if first_run else ""),
        ]
    )
    print("\n" + summary)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        Path(step_summary).write_text(summary.replace("\n", "  \n"), encoding="utf-8")
    # Ошибка запуска, только если не сработал ни один источник
    return 0 if sources_ok else 1


if __name__ == "__main__":
    sys.exit(run())
