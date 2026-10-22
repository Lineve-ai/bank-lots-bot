"""Реестр источников. Чтобы добавить банк — создайте модуль с функцией fetch()
и допишите его сюда."""
from . import amiobank, araratbank, ardshinbank, borsa, inecobank

SOURCES = {
    "araratbank": araratbank.fetch,
    "inecobank": inecobank.fetch,
    "amiobank": amiobank.fetch,
    "ardshinbank": ardshinbank.fetch,
    "borsa": borsa.fetch,
}
