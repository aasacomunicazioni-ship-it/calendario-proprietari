"""Nasconde email e telefoni prima che un testo venga salvato."""

from __future__ import annotations

import re

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_NUMERO_LUNGO = re.compile(r"\+?\d{9,}")
_NUMERO_A_GRUPPI = re.compile(r"(?<!\d)(?:\+\d|0|3\d\d)\d*(?:[ -]\d+)+")


def _valuta_gruppi(trovato: re.Match) -> str:
    numero = trovato.group()
    gruppi = re.findall(r"\d+", numero)
    # "338 349 350" sono appartamenti, non un telefono: i cellulari hanno 10 cifre.
    appartamenti = not numero.startswith("+") and all(len(g) == 3 for g in gruppi)
    telefono = 9 <= sum(map(len, gruppi)) <= 13 and not appartamenti
    return "[telefono]" if telefono else numero


def nascondi_contatti(testo: str) -> str:
    testo = _NUMERO_LUNGO.sub("[telefono]", _EMAIL.sub("[email]", testo))
    return _NUMERO_A_GRUPPI.sub(_valuta_gruppi, testo)
