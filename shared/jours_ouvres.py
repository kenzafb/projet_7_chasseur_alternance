"""
shared/jours_ouvres.py
======================
Jours ouvrés en France métropolitaine (D238) : du lundi au vendredi, hors
jours fériés (1er janvier, lundi de Pâques, 1er mai, 8 mai, Ascension,
lundi de Pentecôte, 14 juillet, 15 août, 1er novembre, 11 novembre,
25 décembre). Sert au délai des relances.
"""

from datetime import date, timedelta
from functools import lru_cache


def paques(annee: int) -> date:
    """Dimanche de Pâques (algorithme de Meeus, calendrier grégorien)."""
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mois = (h + l - 7 * m + 114) // 31
    jour = (h + l - 7 * m + 114) % 31 + 1
    return date(annee, mois, jour)


@lru_cache(maxsize=32)
def feries(annee: int) -> frozenset[date]:
    p = paques(annee)
    return frozenset({date(annee, 1, 1), p + timedelta(days=1), date(annee, 5, 1), date(annee, 5, 8),
                      p + timedelta(days=39), p + timedelta(days=50), date(annee, 7, 14), date(annee, 8, 15),
                      date(annee, 11, 1), date(annee, 11, 11), date(annee, 12, 25)})


def ouvre(jour: date) -> bool:
    return jour.weekday() < 5 and jour not in feries(jour.year)


def ecoules(depuis: date, jusqua: date) -> int:
    """Jours ouvrés écoulés après `depuis`, jusqu'à `jusqua` compris."""
    n, jour = 0, depuis + timedelta(days=1)
    while jour <= jusqua:
        n += ouvre(jour)
        jour += timedelta(days=1)
    return n
