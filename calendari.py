"""I soggiorni mandati dai proprietari: link personali, controlli e che cosa cambia nel foglio."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field, replace
from datetime import date

from appartamenti import CON_LINK
from archivio import ARRIVI, DAL_FILE, Voce, chiave_movimento
from prenotazioni import Prenotazione

NOTTI_MASSIME = 30  # oltre, un arrivo rimasto senza partenza non è di questo check-out


def codice(appartamento: str, chiave: str) -> str:
    return hmac.new(chiave.encode(), appartamento.encode(), hashlib.sha256).hexdigest()[:24]


def link(indirizzo: str, appartamento: str, chiave: str) -> str:
    return f"{indirizzo.rstrip('/')}/?a={appartamento}&k={codice(appartamento, chiave)}"


def riconosci_link(appartamento: str, scritto: str, chiave: str) -> str:
    """L'appartamento del link, o niente se il codice non è il suo."""
    if appartamento in CON_LINK and hmac.compare_digest(codice(appartamento, chiave), scritto):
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


def quando(p: Prenotazione) -> str:
    return f"{p.arrivo:%d/%m} - {p.partenza:%d/%m}" if p.arrivo else f"check-out {p.partenza:%d/%m}"


def completa_uscite(prenotazioni: list[Prenotazione], movimenti: list[Voce]) -> list[Prenotazione]:
    """A chi ha mandato solo il check-out mette l'arrivo che c'è già in calendario, se è di quel soggiorno.

    Così "check-out il 7" dentro un soggiorno 5 - 8 lo accorcia, invece di aggiungere una seconda pulizia."""
    intere = {p.partenza for p in prenotazioni if p.arrivo}
    coppie, usati = [c for c in soggiorni(movimenti) if c[0]], {p.arrivo for p in prenotazioni if p.arrivo}
    finite = [p for p in prenotazioni if p.arrivo]
    for p in sorted((p for p in prenotazioni if not p.arrivo and p.partenza not in intere), key=lambda p: p.partenza):
        prima = [c for c in coppie if c[0].giorno("Data") < p.partenza]
        if prima:
            arrivo, partenza = prima[-1]
            dal, al = arrivo.giorno("Data"), partenza and partenza.giorno("Data")
            suo = p.partenza <= al if al else (p.partenza - dal).days <= NOTTI_MASSIME
            if suo and dal not in usati:
                usati.add(dal)
                scritte = arrivo.testo("Numero persone")
                p = replace(p, arrivo=dal, persone=p.persone or (int(scritte) if scritte.isdigit() else 0))
        finite.append(p)
    return finite


def errori(prenotazioni: list[Prenotazione], oggi: date) -> list[str]:
    trovati = []
    for p in prenotazioni:
        if p.arrivo and p.partenza <= p.arrivo:
            trovati.append(f"{quando(p)}: la partenza deve essere dopo l'arrivo.")
        elif p.partenza < oggi:
            trovati.append(f"{quando(p)}: è già passata, toglila.")
        if p.arrivo and not p.persone:  # per un check-out da solo non servono
            trovati.append(f"{quando(p)}: quante persone?")
    in_ordine = sorted(prenotazioni, key=lambda p: (p.arrivo or p.partenza, p.partenza))
    trovati += [f"{quando(a)} e {quando(b)} si sovrappongono."
                for a, b in zip(in_ordine, in_ordine[1:]) if (b.arrivo or b.partenza) < a.partenza]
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
    """Un appartamento non può avere due soggiorni insieme: uno nuovo prende il posto di quello che copre.

    `movimenti` ha anche i giorni passati, per sapere quando è arrivato chi è dentro adesso: quelli non si toccano."""
    cambi, presenti = Cambi(), {chiave_movimento(v.campi): v for v in movimenti}
    tenute = set()
    for p in prenotazioni:
        campi = [{"Data": g, "Movimento": m, "Struttura": struttura, "Appartamento": p.appartamento,
                  "Numero persone": p.persone or ""} for m, g in (("Arrivo", p.arrivo), ("Partenza", p.partenza)) if g and g >= oggi]
        da_scrivere, nuovo = [], False
        for c in campi:
            tenute.add(chiave_movimento(c))
            voce = presenti.get(chiave_movimento(c))
            nuovo = nuovo or not voce
            if not voce or voce.annullata or (p.persone and voce.testo("Numero persone") != str(p.persone)):
                da_scrivere.append(c)
        cambi.righe += da_scrivere
        (cambi.nuove if nuovo else cambi.cambiate if da_scrivere else cambi.uguali).append(p)
    via = {chiave_movimento(v.campi) for v in cancellate}
    for arrivo, partenza in soggiorni(movimenti):
        al = (partenza or arrivo).giorno("Data")
        dal = arrivo.giorno("Data") if arrivo else al  # un check-out da solo vale per quel giorno e basta
        coperta = any((p.arrivo or p.partenza) < al and dal < p.partenza for p in prenotazioni)
        cambi.tolte += [v for v in (arrivo, partenza) if v and v.giorno("Data") >= oggi and chiave_movimento(v.campi) not in tenute
                        and (coperta or chiave_movimento(v.campi) in via)]
    return cambi


def da_salvare(cambi: Cambi, autore: str) -> list[tuple[str, dict]]:
    return [(ARRIVI, c | {"Scritto da": autore, "Octorate": DAL_FILE}) for c in cambi.righe]
