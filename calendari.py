"""I soggiorni mandati dai proprietari: link personali, controlli e che cosa cambia nel foglio."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import date

from appartamenti import SOLO_PULIZIE
from archivio import ARRIVI, DAL_FILE, Voce, chiave_movimento
from prenotazioni import Prenotazione


def codice(appartamento: str, chiave: str) -> str:
    return hmac.new(chiave.encode(), appartamento.encode(), hashlib.sha256).hexdigest()[:24]


def link(indirizzo: str, appartamento: str, chiave: str) -> str:
    return f"{indirizzo.rstrip('/')}/?a={appartamento}&k={codice(appartamento, chiave)}"


def riconosci_link(appartamento: str, scritto: str, chiave: str) -> str:
    """L'appartamento del link, o niente se il codice non è il suo."""
    if appartamento in SOLO_PULIZIE and hmac.compare_digest(codice(appartamento, chiave), scritto):
        return appartamento
    return ""


def soggiorni(movimenti: list[Voce]) -> list[tuple[Voce | None, Voce | None]]:
    """Mette insieme ogni arrivo con la sua partenza. `movimenti` è di un solo appartamento, in ordine di giorno."""
    coppie, arrivo = [], None
    for v in movimenti:
        if v.annullata:
            continue
        if v.testo("Movimento") == "Arrivo":
            if arrivo:
                coppie.append((arrivo, None))
            arrivo = v
        else:
            coppie.append((arrivo, v))
            arrivo = None
    return coppie + ([(arrivo, None)] if arrivo else [])


def errori(prenotazioni: list[Prenotazione], oggi: date) -> list[str]:
    trovati = []
    for p in prenotazioni:
        quando = f"{p.arrivo:%d/%m} - {p.partenza:%d/%m}"
        if p.partenza <= p.arrivo:
            trovati.append(f"{quando}: la partenza deve essere dopo l'arrivo.")
        elif p.partenza < oggi:
            trovati.append(f"{quando}: è già passata, toglila.")
        if not p.persone:
            trovati.append(f"{quando}: quante persone?")
    in_ordine = sorted(prenotazioni, key=lambda p: (p.arrivo, p.partenza))
    trovati += [f"{a.arrivo:%d/%m} - {a.partenza:%d/%m} e {b.arrivo:%d/%m} - {b.partenza:%d/%m} si sovrappongono."
                for a, b in zip(in_ordine, in_ordine[1:]) if b.arrivo < a.partenza]
    return trovati


@dataclass
class Cambi:
    righe: list[dict] = field(default_factory=list)  # arrivi e partenze nuovi o cambiati
    nuove: list[Prenotazione] = field(default_factory=list)
    cambiate: list[Prenotazione] = field(default_factory=list)
    uguali: list[Prenotazione] = field(default_factory=list)
    tolte: list[Voce] = field(default_factory=list)


def confronta(prenotazioni: list[Prenotazione], movimenti: list[Voce], cancellate: list[Voce], struttura: str,
              oggi: date) -> Cambi:
    """Un appartamento non può avere due soggiorni insieme: uno nuovo prende il posto di quello che copre."""
    cambi, presenti = Cambi(), {chiave_movimento(v.campi): v for v in movimenti}
    tenute = set()
    for p in prenotazioni:
        campi = [{"Data": g, "Movimento": m, "Struttura": struttura, "Appartamento": p.appartamento,
                  "Numero persone": p.persone} for m, g in (("Arrivo", p.arrivo), ("Partenza", p.partenza)) if g >= oggi]
        da_scrivere, nuovo = [], False
        for c in campi:
            tenute.add(chiave_movimento(c))
            voce = presenti.get(chiave_movimento(c))
            nuovo = nuovo or not voce
            if not voce or voce.annullata or voce.testo("Numero persone") != str(p.persone):
                da_scrivere.append(c)
        cambi.righe += da_scrivere
        (cambi.nuove if nuovo else cambi.cambiate if da_scrivere else cambi.uguali).append(p)
    via = {chiave_movimento(v.campi) for v in cancellate}
    for arrivo, partenza in soggiorni(movimenti):
        dal = arrivo.giorno("Data") if arrivo else date.min
        al = partenza.giorno("Data") if partenza else dal
        coperta = any(p.arrivo < al and dal < p.partenza for p in prenotazioni)
        cambi.tolte += [v for v in (arrivo, partenza) if v and chiave_movimento(v.campi) not in tenute
                        and (coperta or chiave_movimento(v.campi) in via)]
    return cambi


def da_salvare(cambi: Cambi, autore: str) -> list[tuple[str, dict]]:
    return [(ARRIVI, c | {"Scritto da": autore, "Octorate": DAL_FILE}) for c in cambi.righe]
