"""Реестр источников. Чтобы добавить банк — создайте модуль с функцией fetch()
и допишите его сюда."""
from . import ajurd, amiobank, araratbank, ardshinbank, borsa, fastbank_gold, grav, inecobank

SOURCES = {
    "araratbank": araratbank.fetch,
    "inecobank": inecobank.fetch,
    "amiobank": amiobank.fetch,
    "ardshinbank": ardshinbank.fetch,
    "borsa": borsa.fetch,
    "grav": grav.fetch,
    "fastbank_gold": fastbank_gold.fetch,
    "ajurd": ajurd.fetch,
}
