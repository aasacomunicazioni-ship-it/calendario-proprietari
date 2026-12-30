"""Il report che un proprietario può chiedere a Bonita: "mi fai un report di gennaio?". Regole fisse, niente bot."""

from __future__ import annotations

import re
from datetime import date

from archivio import Voce
from calendari import soggiorni
from frasi import leggi_frasi

MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre"]
_RICHIESTA = re.compile(r"\b(?:report|riepilog\w*|riassunt\w*|resocont\w*|elenc\w*|lista|mostra(?:mi)?|fammi vedere|"
                        r"(?:che )?cosa (?:ho|hai|c'è|abbiamo)|quali|quant[ei] (?:prenotazion|puliz|arriv|partenz|check)\w*)\b")

_DOMANDA = re.compile(r"\?|\b(?:report|riepilog|riassunt|resocont|mostra|fammi|quali|quant)")


def chiede_report(testo: str, oggi: date) -> bool:
    """Se nel messaggio ci sono soggiorni è un calendario da salvare, anche se comincia con "ti mando l'elenco"."""
    scritto = testo.lower().replace("’", "'")
    if not _RICHIESTA.search(scritto):
        return False
    trovati = leggi_frasi(testo, oggi)[0]
    if trovati and not any(s.arrivo for s in trovati):  # "quali check-out ho dal 5 gennaio?" è una domanda
        return bool(_DOMANDA.search(scritto))
    return not trovati


def mese_chiesto(testo: str, oggi: date) -> date | None:
    """Il primo giorno del mese nominato: senza anno, uno dei tre mesi appena passati o il prossimo."""
    testo = testo.lower()
    if re.search(r"\b(?:prossimo mese|mese prossimo)\b", testo):
        return date(oggi.year + oggi.month // 12, oggi.month % 12 + 1, 1)
    if re.search(r"\b(?:questo mese|mese corrente)\b", testo):
        return oggi.replace(day=1)
    if not (m := re.search(rf"\b({'|'.join(MESI)})\b(?:\s+(?:del\s+)?(20\d\d))?", testo)):
        return None
    mese = MESI.index(m[1]) + 1
    if m[2]:
        return date(int(m[2]), mese, 1)
    distanza = (mese - oggi.month + 3) % 12 - 3  # da tre mesi fa a otto mesi avanti
    return date(oggi.year + (oggi.month - 1 + distanza) // 12, mese, 1)


def _conta(quanti: int, uno: str, tanti: str) -> str:
    return f"{quanti} {uno if quanti == 1 else tanti}"


def report(movimenti: list[Voce], mese: date | None, oggi: date) -> str:
    """`movimenti` è di un solo appartamento. Senza mese mostra quello che c'è da oggi in poi."""
    def dentro(voce: Voce | None) -> bool:
        giorno = voce and voce.giorno("Data")
        return bool(giorno) and ((giorno.year, giorno.month) == (mese.year, mese.month) if mese else giorno >= oggi)

    coppie = [c for c in soggiorni(movimenti) if dentro(c[0]) or dentro(c[1])]
    quando = f"{MESI[mese.month - 1]} {mese.year}" if mese else "i prossimi giorni"
    if not coppie:
        return f"Per {quando} non ho ancora niente in calendario."
    righe = []
    for arrivo, partenza in coppie:
        persone = (partenza or arrivo).testo("Numero persone")
        date_ = [f"check-out {partenza.giorno('Data'):%d/%m/%Y}"] if not arrivo else [f"{parola} {v.giorno('Data'):%d/%m/%Y}" for parola, v in (("dal", arrivo), ("al", partenza)) if v]
        righe.append(f"- {' '.join(date_)}" + (f", {_conta(int(persone), 'persona', 'persone')}"
                                               if persone.isdigit() else ""))
    pulizie = sum(dentro(partenza) for _, partenza in coppie)
    return (f"**Ecco il report per {quando}**\n" + "\n".join(righe) +
            f"\n\nIn tutto: {_conta(len(coppie), 'prenotazione', 'prenotazioni')} e "
            f"{_conta(pulizie, 'pulizia', 'pulizie')} dopo la partenza.")
