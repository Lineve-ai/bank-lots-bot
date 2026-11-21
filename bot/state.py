"""Память бота: какие лоты уже видели и по какой цене.

Хранится в data/state.json. GitHub Actions после каждого запуска сохраняет
этот файл обратно в репозиторий, поэтому бот не публикует лоты повторно.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .models import Lot


@dataclass
class Change:
    kind: str              # "new" | "price_drop"
    lot: Lot
    old_price: int | None = None


class State:
    def __init__(self, path: Path):
        self.path = path
        self.lots: dict[str, dict] = {}
        self.meta: dict = {}          # служебное: например, когда выходила подборка недели
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.lots = data.get("lots", {})
            self.meta = data.get("meta", {})

    @property
    def is_empty(self) -> bool:
        return not self.lots

    def diff(self, lots: list[Lot]) -> list[Change]:
        changes: list[Change] = []
        for lot in lots:
            known = self.lots.get(lot.key)
            if known is None:
                changes.append(Change("new", lot))
            elif (lot.price and known.get("price") and lot.price < known["price"]
                  and not (lot.extra or {}).get("no_price_tracking")):
                changes.append(Change("price_drop", lot, old_price=known["price"]))
        return changes

    def remember(self, lot: Lot, *, posted: bool, info: dict | None = None) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        known = self.lots.get(lot.key)
        if known is None:
            self.lots[lot.key] = {
                "title": lot.title[:120],
                "price": lot.price,
                "first_seen": now,
                "last_seen": now,
                "posted": posted,
                "active": True,
            }
        else:
            known.update(price=lot.price, last_seen=now, active=True)
            known["posted"] = known.get("posted") or posted
        if posted and info:
            self.lots[lot.key].update(info)

    def mark_hy(self, lot: Lot, info: dict) -> None:
        """Лот опубликован и в армянском канале."""
        known = self.lots.get(lot.key)
        if known is not None:
            known["posted_hy"] = True
            known.update(info)

    def mark_seen(self, lots: list[Lot], sources_ok: set[str]) -> None:
        """Лоты из успешно прочитанных источников, которых больше нет, помечаем снятыми."""
        seen = {lot.key for lot in lots}
        for key, info in self.lots.items():
            if key.split(":", 1)[0] in sources_ok and key not in seen:
                info["active"] = False

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "meta": self.meta, "lots": self.lots}
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
