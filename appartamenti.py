"""Riconosce i nomi degli appartamenti, anche dettati in modo impreciso.

L'elenco vero sta nella scheda "Appartamenti" del foglio: si aggiorna lì.
"""

from __future__ import annotations

import re

NUMERI = {"uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7,
          "otto": 8, "nove": 9, "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13,
          "quattordici": 14, "quindici": 15, "sedici": 16, "diciassette": 17, "diciotto": 18,
          "diciannove": 19, "venti": 20, "ventuno": 21, "ventidue": 22, "ventitré": 23}

AURELIA, TAVERNA, GIULIA = "Aurelia Antica", "Palazzo Taverna Apartments", "Suite Giulia"

# Come può essere detta a voce ogni struttura. Velabro Luxury Loft e The Dome hanno un solo appartamento.
STRUTTURE = {AURELIA: r"(?:via\s+)?aurelia\s+antica(?:\s+suites?)?",
             TAVERNA: r"(?:palazzo\s+)?taverna(?:\s+apartments?)?|(?:via\s+(?:di\s+)?)?monte\s+giordano",
             GIULIA: r"(?:via|suite)\s+giulia"}

# Di questi si fanno solo le pulizie: arrivi e partenze arrivano dal file del mese.
IN_GESTIONE = ("806", "811", "821", "823", "112", "350", "338", "349", "462", "343")
# Di questi si riceve solo il calendario; degli altri in gestione si seguono anche le prenotazioni.
SOLO_PULIZIE = ("811", "338", "349", "350", "462")

# Appartamento e struttura: usato solo dalla versione di prova.
ELENCO_DI_PROVA = {}


def _modello(nome: str) -> str:
    """Accetta "PT 3", "p.t. 3", "pi ti tre": lettere lette per nome e cifre dette a parole."""
    if nome.isalpha() or nome.isdigit():
        return re.escape(nome)
    pezzi = []
    for c in (c for c in nome if c.isalnum()):
        parole = [p for p, n in NUMERI.items() if str(n) == c]
        pezzi.append(f"(?:{'|'.join([c, *parole])})" if parole else f"{re.escape(c)}i?")
    return r"[\s.\-]*".join(pezzi)


def trova(testo: str, elenco) -> list[tuple[int, int, str]]:
    """Inizio, fine e nome di ogni appartamento citato, nell'ordine in cui compare."""
    trovati = []
    for nome in elenco:
        # Non scambia per appartamenti prezzi e orari come "350 euro" o "350,00".
        modello = rf"(?<![\w,]){_modello(nome)}(?!\w|[.,:]\d|\s*(?:€|euro\b))"
        trovati += [(m.start(), m.end(), nome) for m in re.finditer(modello, testo, re.IGNORECASE)]
    return sorted(trovati)


_DECINE = ["", "", "venti", "trenta", "quaranta", "cinquanta", "sessanta", "settanta", "ottanta", "novanta"]
_UNITA = ["zero", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove"]
_DIECI = ["dieci", "undici", "dodici", "tredici", "quattordici", "quindici", "sedici", "diciassette",
          "diciotto", "diciannove"]

# Nomi che la dettatura italiana sente male. Valgono solo se l'appartamento è nell'elenco.
_SENTITI_MALE = {
    "DOME": r"(?:(?:the|de|di)\s+)?(?:dom|domm|domme|duomo|do\s?me|d[oô]me)(?!\w|\s*\d)|dedom[e]?",
    "VELABRO": r"vel+a\s?b+r[oaie]|velabros|ve\s?labro",
}


def _due_cifre(n: int) -> list[str]:
    if n < 10:
        return [_UNITA[n]]
    if n < 20:
        return [_DIECI[n - 10]]
    decina, unita = _DECINE[n // 10], n % 10
    if not unita:
        return [decina]
    attaccata = decina[:-1] if unita in (1, 8) else decina
    return [rf"{attaccata}\s?{_UNITA[unita]}", rf"{decina}\s?{_UNITA[unita]}"]


def _numero_a_voce(nome: str) -> str:
    """Tutti i modi di dire 505: "cinquecento cinque", "cinque zero cinque", "5 0 5", "500 5"."""
    centinaia, resto = int(nome[0]), int(nome[1:])
    cento = r"cento" if centinaia == 1 else rf"{_UNITA[centinaia]}\s?cento"
    code = _due_cifre(resto) if resto else []
    modi = [rf"{cento}(?:\s?e)?\s?(?:{'|'.join(code)})" if code else cento,
            r"\s".join(_UNITA[int(c)] for c in nome), r"\s".join(nome)]
    if resto >= 10:
        modi += [rf"{_UNITA[centinaia]}\s(?:{'|'.join(code)})"]
    if resto:
        modi += [rf"{centinaia}00\s{resto}"]
    return "|".join(modi)


def correggi(testo: str, elenco) -> str:
    """Riscrive i nomi degli appartamenti detti a parole o capiti male: "pi ti uno" diventa PT1."""
    # "pax" (persone) viene quasi sempre capito "fax".
    testo = re.sub(rf"\b(\d{{1,2}}|{'|'.join(NUMERI)})\s+fax\b", r"\1 pax", testo, flags=re.IGNORECASE)
    for nome in elenco:
        if re.fullmatch(r"[1-9]\d\d", nome):
            modello = _numero_a_voce(nome)
        elif m := re.fullmatch(r"(PT|G)(\d)", nome):
            lettere = r"(?:p\.?\s?t\.?|pi+\s?t+i+)" if m[1] == "PT" else r"(?:g\.?|gi)"
            modello = rf"{lettere}[\s\-]*(?:{m[2]}|{_UNITA[int(m[2])]})"
        elif nome in _SENTITI_MALE:
            modello = _SENTITI_MALE[nome]
        else:
            continue
        # Dopo "alle" o "le" può essere un orario, prima di "euro" un prezzo.
        testo = re.sub(rf"(?<![\w,.:])(?<!\balle )(?<!\bdalle )(?<!\bore )(?<!\ble )(?:{modello})(?!\w|[.,:]\d|\s*(?:€|euro\b))",
                       nome, testo, flags=re.IGNORECASE)
    return testo
