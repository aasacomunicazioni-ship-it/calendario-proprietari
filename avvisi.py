"""Che cosa mostrare: cose non svolte, prossimi movimenti, ultimo report competitor."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from archivio import ARCHIVIO, ARRIVI, DA_SVOLGERE, REGISTRO, Voce, leggi_data


_MESI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]


@dataclass(frozen=True)
class Avviso:
    scadute: list[Voce]
    oggi: list[Voce]
    altre: list[Voce]

    @property
    def voci(self) -> list[Voce]:
        return [*self.scadute, *self.oggi, *self.altre]

    @property
    def totale(self) -> int:
        return len(self.voci)


def scritte_il(dati: dict[str, list[Voce]], giorno: date) -> list[Voce]:
    """Tutto quello che è stato lasciato in un giorno, anche se poi è stato chiuso, dal più recente."""
    voci = [v for scheda in (ARRIVI, *DA_SVOLGERE, ARCHIVIO) for v in dati[scheda]
            if not v.esempio and v.giorno("Registrato il") == giorno]
    return sorted(voci, key=lambda v: leggi_data(v.campi["Registrato il"]), reverse=True)


def aperte(dati: dict[str, list[Voce]], scheda: str) -> list[Voce]:
    voci = [v for v in dati[scheda] if v.aperta and not v.esempio]
    return sorted(voci, key=lambda v: (v.giorno("Scadenza") or date.max,
                                       v.giorno("Data") or date.max))


def prepara_avviso(dati: dict[str, list[Voce]], oggi: date) -> Avviso:
    scadute, di_oggi, altre = [], [], []
    for voce in (v for scheda in DA_SVOLGERE for v in aperte(dati, scheda)):
        scadenza = voce.giorno("Scadenza")
        if scadenza and scadenza < oggi:
            scadute.append(voce)
        elif scadenza == oggi:
            di_oggi.append(voce)
        else:
            altre.append(voce)
    return Avviso(scadute, di_oggi, altre)


def giorni_per_chiudere(archivio: list[Voce]) -> float | None:
    """In media, quanti giorni passano da quando una cosa è lasciata a quando è chiusa."""
    durate = []
    for v in archivio:
        lasciata, chiusa = (leggi_data(v.campi.get(c, "")) for c in ("Registrato il", "Archiviato il"))
        if lasciata and chiusa and chiusa >= lasciata:
            durate.append((chiusa - lasciata).total_seconds() / 86400)
    return sum(durate) / len(durate) if durate else None


def prossimi_movimenti(dati: dict[str, list[Voce]], oggi: date) -> list[Voce]:
    """Arrivi e partenze da oggi in poi, in ordine di giorno."""
    voci = [v for v in dati[ARRIVI] if not v.esempio and (v.giorno("Data") or date.min) >= oggi]
    return sorted(voci, key=lambda v: (v.giorno("Data"), v.testo("Movimento") != "Partenza",
                                       v.testo("Orario")))


@dataclass(frozen=True)
class Giornata:
    partenze: list[Voce]
    arrivi: list[Voce]
    da_fare: list[Voce]   # scadono oggi o sono in ritardo
    scritte: list[Voce]   # lasciate oggi e non già elencate sopra
    altre: list[Voce]
    da_confermare: int


def riguarda_oggi(dati: dict[str, list[Voce]], oggi: date) -> Giornata:
    """Tutto quello che nel foglio riguarda oggi, ogni riga una volta sola."""
    movimenti = [v for v in prossimi_movimenti(dati, oggi) if v.giorno("Data") == oggi and not v.annullata]
    avviso = prepara_avviso(dati, oggi)
    da_fare = [*avviso.scadute, *avviso.oggi]
    scritte = [v for v in scritte_il(dati, oggi) if v not in movimenti and v not in da_fare]
    return Giornata([v for v in movimenti if v.testo("Movimento") == "Partenza"],
                    [v for v in movimenti if v.testo("Movimento") != "Partenza"], da_fare, scritte,
                    [v for v in avviso.altre if v not in scritte],
                    sum(not v.testo("Smistato") and not v.esempio for v in dati[REGISTRO]))


def versioni(righe: list[Voce], struttura: str | None = None) -> dict[datetime, list[Voce]]:
    """Le righe divise per aggiornamento, dal più recente al più vecchio."""
    momenti: dict = {}
    for v in righe:
        quando = leggi_data(v.campi.get("Aggiornato il", ""))
        if quando and struttura in (None, v.testo("Struttura")):
            momenti.setdefault(quando, []).append(v)
    return dict(sorted(momenti.items(), reverse=True))


def ultimo_aggiornamento(righe: list[Voce]) -> tuple[list[Voce], list[Voce]]:
    """Le righe della ricerca più recente e quelle della ricerca precedente."""
    recenti = [*versioni(righe).values(), [], []]
    return recenti[0], recenti[1]


def ultimi_mesi(righe: list[Voce]) -> list[Voce]:
    """La riga più recente di ogni mese: una ricerca può aggiornare solo alcuni mesi."""
    per_mese: dict = {}
    for v in sorted(righe, key=lambda v: leggi_data(v.campi.get("Aggiornato il", "")) or datetime.min):
        per_mese[v.testo("Mese").lower()] = v
    return sorted(per_mese.values(), key=lambda v: _ordine_mese(v.testo("Mese")))


def prezzi_per_annuncio(righe: list[Voce]) -> dict[str, dict[str, Voce]]:
    """Per ogni annuncio, i mesi in ordine con la ricerca più recente di ciascuno."""
    annunci: dict[str, list[Voce]] = {}
    for v in righe:
        annunci.setdefault(v.testo("Annuncio"), []).append(v)
    return {nome: {v.testo("Mese").lower(): v for v in ultimi_mesi(sue)} for nome, sue in annunci.items()}


def _ordine_mese(mese: str) -> tuple:
    nome, _, anno = mese.lower().partition(" ")
    return anno, _MESI.index(nome[:3]) if nome[:3] in _MESI else len(_MESI)


def e_nostro(voce: Voce) -> bool:
    return voce.testo("Nostro").strip().lower() in ("sì", "si")


def prezzo(voce: Voce, colonna: str) -> float | None:
    """Un prezzo del foglio, che può arrivare come numero o come testo "1.250,50 €"."""
    valore = voce.campi.get(colonna, "")
    if isinstance(valore, (int, float)):
        return float(valore)
    testo = str(valore).replace("€", "").strip()
    if "," in testo or testo.count(".") == 1 and len(testo.rsplit(".")[1]) == 3:
        testo = testo.replace(".", "").replace(",", ".")
    try:
        return float(testo)
    except ValueError:
        return None
