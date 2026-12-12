"""Один запуск бота: собрать лоты -> найти новые и подешевевшие -> опубликовать.

Запуск:  python -m bot.main
Настройки через переменные окружения:
  TELEGRAM_BOT_TOKEN   токен от @BotFather
  TELEGRAM_CHANNEL     @имя_канала или числовой id
  TELEGRAM_CHANNEL_HY  второй канал — на армянском (необязательно). Каждый пост уходит
                       в оба канала; то, что раньше вышло только по-русски, догоняет
                       армянский канал понемногу (BACKLOG_HY_PER_RUN, по умолчанию 6)
  DRY_RUN=1            ничего не отправлять, только показать посты в логе
  MAX_POSTS_PER_RUN    сколько постов максимум за один запуск (по умолчанию 15)
  FIRST_RUN_POSTS      сколько постов опубликовать при самом первом запуске (по умолчанию 5),
                       остальные лоты просто запоминаются, чтобы не завалить канал
  BACKLOG_PER_RUN      сколько ещё не опубликованных лотов из запаса выкладывать
                       за запуск (по умолчанию 4)
  MAX_NEW_PER_SOURCE   сколько новых лотов одного источника публиковать за запуск
                       (по умолчанию 5); остальные уходят в запас и выйдут позже —
                       чтобы новый раздел сайта не завалил канал одним банком
  SOURCES              список источников через запятую (по умолчанию все)
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from collections import Counter
from pathlib import Path

from . import digest, hy
from .models import CATEGORIES
from .sources import SOURCES
from .state import Change, State
from .telegram import TelegramChannel, album_photos, format_post

STATE_PATH = Path(__file__).resolve().parent.parent / "data" / "state.json"
# Исправления уже опубликованных постов (data/edits.json): список ключей лотов (например "ajurd:27871").
# Бот заново собирает пост по текущим данным, правит его в обоих каналах и очищает список.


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


BACKLOG_ORDER = ["apartment", "house", "car", "commercial", "land", "gold", "other"]


def unposted(lots, state) -> list:
    """Лоты, которые сейчас продаются, бот их знает, но ещё не публиковал."""
    return [l for l in lots if (l.price or (l.extra or {}).get("price_text"))
            and not (l.extra or {}).get("skip_new")
            and state.lots.get(l.key, {}).get("posted") is False]


def not_in_hy(lots, state) -> list:
    """Лоты, которые уже вышли в русском канале, но ещё не в армянском (свежие — первыми)."""
    out = []
    for l in lots:
        info = state.lots.get(l.key, {})
        if info.get("posted") and not info.get("posted_hy") and not (l.extra or {}).get("skip_new"):
            out.append(l)
    out.sort(key=lambda l: state.lots[l.key].get("posted_at") or "", reverse=True)
    return out


def pick_backlog(lots, state, n: int, offset: int, exclude: set, pool=None) -> list:
    """Берём n лотов из запаса по очереди из разных категорий, чтобы посты
    чередовались (квартира, дом, авто, коммерция, земля...). Лоты с фото — первыми."""
    if n <= 0:
        return []
    groups: dict[str, list] = {}
    seen = set(exclude)
    for lot in (unposted(lots, state) if pool is None else pool):
        if lot.key in seen:
            continue
        seen.add(lot.key)
        groups.setdefault(lot.category if lot.category in BACKLOG_ORDER else "other", []).append(lot)
    for items in groups.values():
        if pool is None:
            items.sort(key=lambda l: (not l.photo, l.price or 0))
        else:
            items.sort(key=lambda l: not l.photo)     # порядок пула (свежие первыми) сохраняется
    cats = [c for c in BACKLOG_ORDER if groups.get(c)]
    if not cats:
        return []
    start = offset % len(cats)
    cats = cats[start:] + cats[:start]
    picked = []
    while len(picked) < n and any(groups[c] for c in cats):
        for c in cats:
            if groups[c] and len(picked) < n:
                picked.append(groups[c].pop(0))
    return picked


def run() -> int:
    dry = os.environ.get("DRY_RUN", "").strip() not in ("", "0", "false", "no")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    channel = os.environ.get("TELEGRAM_CHANNEL", "").strip()
    channel_hy = os.environ.get("TELEGRAM_CHANNEL_HY", "").strip()
    if not dry and (not token or not channel):
        print("Нет TELEGRAM_BOT_TOKEN или TELEGRAM_CHANNEL — запускаю в режиме DRY_RUN")
        dry = True

    names = [s.strip() for s in os.environ.get("SOURCES", ",".join(SOURCES)).split(",") if s.strip() in SOURCES]
    state = State(STATE_PATH)
    first_run = state.is_empty

    lots, sources_ok, report = collect(names)
    grav_lots = [l for l in lots if l.source == "grav"]
    twins: set[str] = set()
    if grav_lots:
        from .sources import grav
        # лоты биржи, которые повторяют объявления grav.am: пост с grav.am лучше (фото, описание),
        # а аукцион упоминается в нём строкой. Снижения цены на бирже всё равно публикуем.
        twins = grav.link_with_auctions(grav_lots, lots)
    # skip_new: лот сейчас не стоит публиковать как новый (например, торги кончаются сегодня)
    changes = [c for c in state.diff(lots)
               if not (c.kind == "new" and (c.lot.key in twins or (c.lot.extra or {}).get("skip_new")))]
    # сначала подешевевшие, потом новые
    changes.sort(key=lambda c: 0 if c.kind == "price_drop" else 1)

    limit = env_int("FIRST_RUN_POSTS", 5) if first_run else env_int("MAX_POSTS_PER_RUN", 15)
    per_source = env_int("MAX_NEW_PER_SOURCE", 5)
    to_post, overflow, by_source = [], [], Counter()
    for change in changes:
        if change.kind == "new":
            by_source[change.lot.source] += 1
            if by_source[change.lot.source] > per_source:
                overflow.append(change.lot)
                continue
        to_post.append(change)
    to_post = to_post[:limit]
    if not first_run:
        for lot in overflow:            # в запас: выйдут по BACKLOG_PER_RUN за запуск
            state.remember(lot, posted=False)
    channel_api = None if dry else TelegramChannel(token, channel)
    hy_api = TelegramChannel(token, channel_hy) if channel_hy and not dry else None
    hy_posted = 0

    def post_hy(change: Change, label: str = "") -> None:
        """Тот же лот — в армянский канал. Не получилось — догонит позже из запаса."""
        nonlocal hy_posted
        if not channel_hy:
            return
        text = hy.format_post(change)
        if dry:
            print("-" * 60 + f"\n[армянский канал{label}]\n" + text)
            return
        try:
            msg_id = hy_api.post(text, change.lot.photo, album_photos(change.lot))
        except Exception as e:
            print(f"Армянский канал: не удалось отправить {change.lot.key}: {e}")
            return
        state.mark_hy(change.lot, digest.record_hy(change.lot, msg_id))
        hy_posted += 1

    posted = 0
    for change in to_post:
        text = format_post(change)
        msg_id = None
        if dry:
            print("-" * 60 + "\n" + text)
        else:
            try:
                msg_id = channel_api.post(text, change.lot.photo, album_photos(change.lot))
            except Exception as e:
                print(f"Не удалось отправить {change.lot.key}: {e}")
                continue
        state.remember(change.lot, posted=not dry, info=digest.record(change, msg_id))
        post_hy(change)
        posted += 1

    if first_run:
        # Первый запуск: запоминаем всё остальное без публикации
        for lot in lots:
            if lot.key not in state.lots:
                state.remember(lot, posted=False)

    # Запас: лоты, которые бот видел, но ещё не публиковал. Выкладываем понемногу,
    # чтобы канал жил каждый день. Новые лоты и снижения цен идут первыми (выше).
    backlog_posted = 0
    if not first_run:
        done = {c.lot.key for c in to_post} | twins | {l.key for l in overflow}
        offset = sum(1 for v in state.lots.values() if v.get("posted"))
        for lot in pick_backlog(lots, state, env_int("BACKLOG_PER_RUN", 4), offset, exclude=done):
            change = Change("new", lot)
            text = format_post(change)
            msg_id = None
            if dry:
                print("-" * 60 + "\n[из запаса]\n" + text)
            else:
                try:
                    msg_id = channel_api.post(text, lot.photo, album_photos(lot))
                except Exception as e:
                    print(f"Не удалось отправить {lot.key}: {e}")
                    continue
            state.remember(lot, posted=not dry, info=digest.record(change, msg_id))
            post_hy(change, " · из запаса")
            backlog_posted += 1

    # Армянский канал догоняет то, что раньше вышло только в русском
    if channel_hy and not first_run:
        done_now = {c.lot.key for c in to_post} | twins
        offset_hy = sum(1 for v in state.lots.values() if v.get("posted_hy"))
        catch_up = pick_backlog(lots, state, env_int("BACKLOG_HY_PER_RUN", 6), offset_hy,
                                exclude=done_now, pool=not_in_hy(lots, state))
        for lot in catch_up:
            post_hy(Change("new", lot), " · догоняем")
    hy_left = len(not_in_hy(lots, state)) if channel_hy else 0
    backlog_left = len(unposted(lots, state))
    state.mark_seen(lots, sources_ok)

    # Подборка «Лучшее за неделю»: в воскресенье после 11:00. В тестовом режиме —
    # только показываем, как она выглядела бы сейчас.
    digest_line = ""
    now = digest.now_yerevan()
    if dry or digest.is_due(state.meta, now):
        text = digest.build(state.lots, now, channel)
        if dry:
            digest_line = "Подборка недели (пример, в канал не ушла):\n" + (text or "пока мало данных — нужна неделя публикаций")
            print("-" * 60 + "\n" + digest_line)
        elif text:
            try:
                channel_api.post(text)
                digest_line = "🏆 Опубликована подборка «Лучшее за неделю»"
            except Exception as e:
                digest_line = f"Не удалось отправить подборку недели: {e}"
        else:
            digest_line = "Подборка недели пропущена: за неделю мало интересного"
        if not dry:
            state.meta["digest_week"] = now.strftime("%G-W%V")
    if channel_hy and (dry or digest.is_due(state.meta, now, "hy")):
        text = digest.build(state.lots, now, channel_hy, "hy")
        if dry:
            print("-" * 60 + "\n[армянский канал · подборка недели]\n" + (text or "пока мало данных"))
        elif text:
            try:
                hy_api.post(text)
                digest_line += "\n🏆 Подборка недели опубликована и в армянском канале"
            except Exception as e:
                digest_line += f"\nНе удалось отправить армянскую подборку недели: {e}"
        if not dry:
            state.meta["digest_week_hy"] = now.strftime("%G-W%V")

    # «Итоги торгов недели: квартиры» (ajurd.am): по субботам после 11:00, в оба канала
    from . import sold_week
    from .sources import ajurd_results
    results = ajurd_results.load()
    done, tracking = results["done"], results["tracking"]
    for lang, api, ch, enabled in (("ru", channel_api, channel, True), ("hy", hy_api if channel_hy else None, channel_hy, bool(channel_hy))):
        if not enabled or not (dry or sold_week.is_due(state.meta, now, lang)):
            continue
        posts = (("квартиры", sold_week.build(done, state.lots, now, ch or "", lang)),
                 ("машины", sold_week.build_cars(done, tracking, state.lots, now, ch or "", lang)))
        for what, text in posts:
            if dry:
                print("-" * 60 + f"\n[итоги торгов недели: {what} · {lang}, пример]\n" + (text or "пусто — пост не выйдет"))
                continue
            if text:
                try:
                    msg = api.post(text)
                    state.meta[f"results_msg_{'flats' if what == 'квартиры' else 'cars'}_{lang}"] = msg
                    digest_line += f"\n🔨 Итоги торгов недели: {what} опубликованы ({lang})"
                except Exception as e:
                    digest_line += f"\nНе удалось отправить итоги торгов недели: {what} ({lang}): {e}"
            else:
                digest_line += f"\nИтоги торгов недели: {what} ({lang}) пропущены — за неделю нечего показать"
        if not dry:
            sold_week.mark_done(state.meta, now, lang)

    edits_path = STATE_PATH.parent / "edits.json"
    try:
        wanted = json.loads(edits_path.read_text(encoding="utf-8")) if edits_path.exists() else []
    except ValueError:
        wanted = []
    if wanted:
        by_key = {l.key: l for l in lots}
        left = []
        for key in wanted:
            lot, info = by_key.get(key), state.lots.get(key) or {}
            if not lot:
                left.append(key)            # источник сейчас не ответил — попробуем в следующий раз
                continue
            change = Change("new", lot)
            for lang, api, msg, text in (("ru", channel_api, info.get("msg"), format_post(change)),
                                         ("hy", hy_api, info.get("msg_hy"), hy.format_post(change) if channel_hy else "")):
                if not msg or not text:
                    continue
                if dry:
                    print("-" * 60 + f"\n[исправление поста {key} · {lang}]\n" + text)
                    continue
                try:
                    api.edit(msg, text)
                    digest_line += f"\n✏️ Исправлен пост {key} ({lang})"
                except Exception as e:
                    digest_line += f"\nНе удалось исправить пост {key} ({lang}): {e}"
        if not dry:
            edits_path.write_text(json.dumps(left, ensure_ascii=False), encoding="utf-8")
    if not dry:
        state.save()

    new = sum(1 for c in changes if c.kind == "new")
    drops = sum(1 for c in changes if c.kind == "price_drop")
    summary = "\n".join(
        report
        + [
            "",
            f"Всего лотов: {len(lots)} · новых: {new} · подешевели: {drops} · опубликовано: {posted}"
            + (f" · из запаса: {backlog_posted} · в запасе осталось: {backlog_left}" if not first_run else "")
            + (" (тестовый режим, в канал ничего не ушло)" if dry else "")
            + (" · первый запуск: остальные лоты запомнены без публикации" if first_run else ""),
        ]
        + ([f"🇦🇲 Армянский канал: опубликовано {hy_posted}, ещё не догнали: {hy_left}"] if channel_hy and not dry else [])
        + (["", digest_line] if digest_line else [])
    )
    print("\n" + summary)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        Path(step_summary).write_text(summary.replace("\n", "  \n"), encoding="utf-8")
    # Ошибка запуска, только если не сработал ни один источник
    return 0 if sources_ok else 1


if __name__ == "__main__":
    sys.exit(run())
