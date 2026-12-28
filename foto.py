"""Legge arrivi e partenze da uno screenshot del gestionale.

La lettura avviene dentro l'app: l'immagine non viene salvata né mandata ad altri servizi.
Si tengono solo appartamenti, orari e numero di persone; tutto il resto, nomi degli
ospiti compresi, viene ignorato.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date

from PIL import Image, ImageOps

from appartamenti import trova

_MESI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]
_ARRIVI = re.compile(r"\b(?:arriv[oi]|in arrivo|check[\s-]?in)\b", re.IGNORECASE)
_PARTENZE = re.compile(r"\b(?:partenz[ae]|in partenza|check[\s-]?out)\b", re.IGNORECASE)
_ORA = re.compile(r"(?<![\d:.,/])([01]?\d|2[0-3])[:.]([0-5]\d)(?![\d:.,/]|\s*(?:€|euro))", re.IGNORECASE)
_PERSONE = re.compile(r"\b(\d{1,2})\s*(?:ospit[ei]|person[ae]|adult[io]|pax)\b", re.IGNORECASE)
_BAMBINI = re.compile(r"\b(\d{1,2})\s*bambin[oi]\b", re.IGNORECASE)
_DATA = re.compile(rf"(?<!\d)(\d{{1,2}})(?:[/.-](\d{{1,2}})|\s+({'|'.join(_MESI)})[a-z]*)(?:[/.\s-]+(20\d\d))?(?!\d)",
                   re.IGNORECASE)


class ErroreFoto(Exception):
    """Problema da mostrare a chi carica l'immagine."""


@dataclass
class Trovato:
    appartamento: str
    movimento: str = ""  # vuoto se l'immagine non lo dice
    orario: str = ""
    persone: int = 0


@dataclass
class Lettura:
    voci: list[Trovato] = field(default_factory=list)
    giorno: date | None = None


def prepara_lettore():
    """Carica il lettore: pesa, quindi si fa una volta sola e solo quando serve."""
    try:
        from rapidocr import RapidOCR
        return RapidOCR(params={"Global.log_level": "error"})
    except Exception as e:  # senza lettore il resto dell'app funziona lo stesso
        raise ErroreFoto("La lettura degli screenshot non è disponibile in questo momento.") from e


def leggi_righe(contenuto: bytes, lettore) -> list[str]:
    """Le righe di testo dell'immagine, dall'alto in basso."""
    try:
        foto = ImageOps.exif_transpose(Image.open(io.BytesIO(contenuto))).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise ErroreFoto("Non riesco ad aprire questa immagine.") from e
    foto.thumbnail((3000, 3000))
    letto = lettore(foto)
    if letto.txts is None:
        return []
    return _in_righe([(min(x for x, _ in r), min(y for _, y in r), max(x for x, _ in r), max(y for _, y in r), t)
                      for r, t in zip(letto.boxes, letto.txts)])


def _in_righe(parole: list[tuple]) -> list[str]:
    """Mette insieme le parole alla stessa altezza, anche se stanno in colonne diverse."""
    righe: list[list] = []
    for x0, y0, x1, y1, testo in sorted(parole, key=lambda p: (p[1] + p[3]) / 2):
        centro, altezza = (y0 + y1) / 2, y1 - y0
        if righe and abs(centro - righe[-1][0]) < 0.6 * max(altezza, righe[-1][1]):
            righe[-1][2].append((x0, testo))
        else:
            righe.append([centro, altezza, [(x0, testo)]])
    return [" ".join(t for _, t in sorted(r[2])) for r in righe]


def interpreta(righe: list[str], elenco: dict, oggi: date) -> Lettura:
    """Cerca gli appartamenti dell'elenco e, vicino a ognuno, orario e persone."""
    lettura, titolo, viste = Lettura(), "", {}
    date_viste: set[date] = set()
    ultima: Trovato | None = None
    for riga in righe:
        # La cifra 1 viene letta spesso come una lettera: "PTI" è PT1.
        riga = re.sub(r"\b(PT|G)\s?[Il|](?!\w)", r"\g<1>1", riga)
        date_viste |= set(_date(riga, oggi))
        arrivo, partenza = bool(_ARRIVI.search(riga)), bool(_PARTENZE.search(riga))
        tipo = "Arrivo" if arrivo and not partenza else "Partenza" if partenza and not arrivo else ""
        nomi = list(dict.fromkeys(n for *_, n in trova(riga, elenco)))
        if not nomi:
            if tipo:
                titolo, ultima = tipo, None
            elif arrivo and partenza:  # intestazione con entrambe le colonne: non si sa
                titolo, ultima = "", None
            elif ultima:  # i dettagli possono stare nella riga sotto
                _dettagli(ultima, riga)
            continue
        for nome in nomi:
            voce = Trovato(nome, tipo or titolo)
            if len(nomi) == 1:
                _dettagli(voce, riga)
            viste.setdefault((nome, voce.movimento), voce)
        ultima = viste[nomi[0], tipo or titolo] if len(nomi) == 1 else None
    lettura.voci = list(viste.values())
    if len(date_viste) == 1:
        lettura.giorno = date_viste.pop()
    return lettura


def _dettagli(voce: Trovato, riga: str) -> None:
    ore = {f"{int(h):02}:{m}" for h, m in _ORA.findall(riga) if 6 < int(h)}
    if len(ore) == 1 and not voce.orario:  # con due orari non si sa quale vale
        voce.orario = ore.pop()
    if (m := _PERSONE.search(riga)) and not voce.persone:
        voce.persone = int(m[1]) + sum(int(b) for b in _BAMBINI.findall(riga))


def _date(riga: str, oggi: date):
    for g, m, nome, anno in _DATA.findall(riga):
        mese = int(m) if m else _MESI.index(nome[:3].lower()) + 1
        try:
            giorno = date(int(anno or oggi.year), mese, int(g))
            if not anno and (oggi - giorno).days > 60:
                giorno = giorno.replace(year=oggi.year + 1)
        except ValueError:
            continue
        if -1 <= (giorno - oggi).days <= 60:
            yield giorno


def in_parole(voci: list[Trovato], giorno: date) -> str:
    """Il messaggio per il registro, scritto come lo direbbe una persona."""
    parti = []
    for tipo, titolo in (("Partenza", "Partenze"), ("Arrivo", "Arrivi")):
        dette = [v.appartamento + (f" alle {v.orario}" if v.orario else "")
                 + (f" {v.persone} person{'a' if v.persone == 1 else 'e'}" if v.persone else "") for v in voci if v.movimento == tipo]
        if dette:
            parti.append(f"{titolo} {giorno:%d/%m/%Y}: {', '.join(dette)}.")
    return " ".join(parti)
