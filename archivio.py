"""Lettura e scrittura del foglio Google.

Regola di base: l'app aggiunge righe e cambia singole celle.
"Fatto" sposta una riga in "Archivio", dopo averla copiata lì: nulla va perso.
"""

from __future__ import annotations

import csv
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from appartamenti import ELENCO_DI_PROVA, IN_GESTIONE, CON_LINK

ROMA = ZoneInfo("Europe/Rome")

MANUTENZIONI = "Manutenzioni"
CONSEGNE = "Passaggio consegne"
PROBLEMI = "Problemi e complaint"
ARRIVI = "Arrivi e partenze"
REGISTRO = "Registro chat"
ARCHIVIO = "Archivio"
APPARTAMENTI = "Appartamenti"
RUBRICA = "Rubrica"
COMPETITOR = "Competitor"
COMPETITOR_MESI = "Competitor mesi"
COMPETITOR_PREZZI = "Competitor prezzi"
TARIFFE_MESI = "Tariffe mesi"
TARIFFE_FILE = "Tariffe file"
SETTIMANALE_COMMENTI = "Settimanale commenti"
SETTIMANALE_CONFRONTO = "Settimanale confronto"
SETTIMANALE_PREZZI = "Settimanale prezzi"
# Schede usate solo dalle email automatiche (cartella automazioni/).
INVIATO = "Inviato alle pulizie"
CONTROLLO = "Controllo"
EMAIL_INVIATE = "Email automatiche"
VELOCITA = "Velocità eventi"

COLONNE = {
    MANUTENZIONI: ["Data", "Appartamento", "Cosa fare", "Chi", "Scadenza", "Stato",
                   "Urgenza", "Fornitore", "Registrato il", "Scritto da"],
    CONSEGNE: ["Data", "Appartamento", "Cosa fare", "Chi", "Scadenza", "Stato",
               "Scritto da", "Registrato il"],
    PROBLEMI: ["Data", "Appartamento", "Problema", "Cosa fare", "Chi", "Scadenza", "Stato",
               "Scritto da", "Registrato il"],
    ARRIVI: ["Data", "Movimento", "Struttura", "Appartamento", "Orario", "Numero persone",
             "Divano letto", "Richieste speciali", "Registrato il", "Scritto da", "Octorate"],
    REGISTRO: ["Registrato il", "Scritto da", "Messaggio", "Risposta dell'app", "Smistato"],
    ARCHIVIO: ["Archiviato il", "Sezione", "Data", "Appartamento", "Problema", "Cosa fare", "Chi",
               "Scadenza", "Stato", "Urgenza", "Fornitore", "Scritto da", "Registrato il", "Chiuso da"],
    APPARTAMENTI: ["Appartamento", "Struttura"],
    RUBRICA: ["Categoria", "Nome", "Telefono", "Altro telefono", "Struttura o zona", "Emergenza",
              "Note"],
    COMPETITOR: ["Aggiornato il", "Struttura", "Annuncio", "Nostro", "Indirizzo", "Voto", "Mesi disponibili",
                 "Prezzo minimo a notte", "Prezzo massimo a notte", "Note"],
    COMPETITOR_MESI: ["Aggiornato il", "Struttura", "Mese", "Nostro prezzo", "Annunci prenotabili",
                      "Prezzo minimo", "Prezzo mediano", "Prezzo massimo"],
    COMPETITOR_PREZZI: ["Aggiornato il", "Struttura", "Annuncio", "Mese", "Prezzo lun-ven", "Prezzo sab-sab"],
    TARIFFE_MESI: ["Aggiornato il", "Struttura", "Mese", "Notti", "Notti in più",
                   "Notti anno scorso", "Occupazione", "Tariffa media",
                   "Ricavo per appartamento", "Ricavo"],
    TARIFFE_FILE: ["Aggiornato il", "Struttura", "Nome", "Link"],
    SETTIMANALE_COMMENTI: ["Aggiornato il", "Struttura", "Tipo", "Testo"],
    SETTIMANALE_CONFRONTO: ["Aggiornato il", "Struttura", "Mese", "Nostro prezzo",
                            "Prezzo mediano competitor", "Posizione"],
    SETTIMANALE_PREZZI: ["Aggiornato il", "Struttura", "Dal", "Al", "Prezzo attuale",
                         "Prezzo proposto", "Motivo"],
    INVIATO: ["Inviato il", "Data", "Movimento", "Struttura", "Appartamento", "Orario", "Numero persone",
              "Divano letto", "Richieste speciali", "Octorate"],
    CONTROLLO: ["Ultima lettura", "Dati pronti", "Problemi"],
    EMAIL_INVIATE: ["Inviato il", "Email"],
    VELOCITA: ["Aggiornato il", "Struttura", "Evento", "Dal", "Al", "Notti vendute", "Notti totali", "Notti in più",
               "Giorni dalla misura prima", "Notti a settimana", "Occupazione", "Occupazione in notti normali"],
}
FACOLTATIVE = (APPARTAMENTI, RUBRICA, COMPETITOR, COMPETITOR_MESI, COMPETITOR_PREZZI, TARIFFE_MESI, TARIFFE_FILE,
               SETTIMANALE_COMMENTI, SETTIMANALE_CONFRONTO, SETTIMANALE_PREZZI,
               INVIATO, CONTROLLO, EMAIL_INVIATE, VELOCITA)  # se mancano, il resto dell'app funziona lo stesso

DA_SVOLGERE = (MANUTENZIONI, CONSEGNE, PROBLEMI)
DA_SVUOTARE = (MANUTENZIONI, CONSEGNE, PROBLEMI, ARRIVI, REGISTRO, ARCHIVIO)  # solo quello che scrive l'app

PERSONE = []
ASSEGNATARI = PERSONE + ["Da assegnare"]
STATI = ["Aperto", "In corso", "In attesa", "Chiuso"]
URGENZE = ["Alta", "Media", "Bassa"]
MOVIMENTI = ["Partenza", "Arrivo"]
ORARI_STANDARD = {"Partenza": time(11), "Arrivo": time(15)}  # se nessuno dice l'orario

SCELTE = {"Chi": ASSEGNATARI, "Stato": STATI, "Urgenza": URGENZE,
          "Movimento": MOVIMENTI, "Divano letto": ["Sì", "No"], "Scritto da": [*PERSONE, *(f"Proprietario {a}" for a in CON_LINK), "File in gestione"],
          "Chiuso da": PERSONE}
COLONNE_DATA = {"Data", "Scadenza", "Dal", "Al"}
COLONNE_ORA = {"Orario"}
ANNULLATO, DAL_FILE = "Annullato", "Dal file"  # valori della colonna "Octorate"

_ORIGINE = datetime(1899, 12, 30)  # giorno zero dei fogli Google


class ErroreArchivio(Exception):
    """Problema da mostrare a chi usa l'app."""


def adesso() -> datetime:
    return datetime.now(ROMA).replace(tzinfo=None, microsecond=0)


def in_numero(valore: date | datetime | time) -> float:
    """Data o ora nel formato numerico dei fogli Google."""
    if isinstance(valore, time):
        return (valore.hour * 60 + valore.minute) / 1440
    if not isinstance(valore, datetime):
        valore = datetime(valore.year, valore.month, valore.day)
    delta = valore - _ORIGINE
    return delta.days + delta.seconds / 86400


def leggi_data(valore) -> datetime | None:
    if isinstance(valore, (int, float)) and not isinstance(valore, bool):
        return _ORIGINE + timedelta(seconds=round(valore * 86400))
    for formato in ("%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(valore).strip(), formato)
        except ValueError:
            continue
    return None


def leggi_ora(valore) -> time | None:
    if isinstance(valore, time):
        return valore
    if isinstance(valore, (int, float)) and not isinstance(valore, bool):
        minuti = round((valore % 1) * 1440) % 1440
        return time(minuti // 60, minuti % 60)
    try:
        return datetime.strptime(str(valore).strip(), "%H:%M").time()
    except ValueError:
        return None


def prepara_valore(colonna: str, valore):
    """Converte un valore per il foglio. Solleva ErroreArchivio se non è ammesso."""
    if valore is None or valore == "":
        return ""
    if colonna in COLONNE_DATA:
        giorno = valore if isinstance(valore, date) else leggi_data(valore)
        if giorno is None:
            raise ErroreArchivio(f"Data non valida in «{colonna}»: {valore}")
        return int(in_numero(giorno))
    if colonna in COLONNE_ORA:
        ora = valore if isinstance(valore, time) else leggi_ora(valore)
        if ora is None:
            raise ErroreArchivio(f"Ora non valida in «{colonna}»: {valore}")
        return in_numero(ora)
    if colonna in SCELTE and valore not in SCELTE[colonna]:
        raise ErroreArchivio(f"Valore non previsto in «{colonna}»: {valore}")
    return valore


@dataclass(frozen=True)
class Voce:
    scheda: str
    riga: int  # numero di riga nel foglio
    campi: dict

    def testo(self, colonna: str) -> str:
        valore = self.campi.get(colonna, "")
        if valore == "":
            return ""
        if colonna in COLONNE_ORA:
            ora = leggi_ora(valore)
            return ora.strftime("%H:%M") if ora else str(valore)
        if colonna in COLONNE_DATA or colonna.endswith("ato il"):
            quando = leggi_data(valore)
            formato = "%d/%m/%Y %H:%M" if colonna.endswith("ato il") else "%d/%m/%Y"
            return quando.strftime(formato) if quando else str(valore)
        if isinstance(valore, float) and valore.is_integer():
            valore = int(valore)
        return str(valore)

    def giorno(self, colonna: str) -> date | None:
        quando = leggi_data(self.campi.get(colonna, ""))
        return quando.date() if quando else None

    @property
    def aperta(self) -> bool:
        return (self.scheda in DA_SVOLGERE
                and self.testo("Stato").strip().lower() != "chiuso"
                and bool(self.testo("Cosa fare") or self.testo("Problema")))

    @property
    def annullata(self) -> bool:
        """L'arrivo o la partenza non vale più: la riga resta, ma le pulizie non la ricevono."""
        return self.testo("Octorate").strip().lower() == ANNULLATO.lower()

    @property
    def esempio(self) -> bool:
        return self.testo("Appartamento").strip().upper() == "ESEMPIO"


def elenco_appartamenti(dati: dict[str, list[Voce]]) -> dict[str, str]:
    """Nome e struttura di ogni appartamento, nell'ordine del foglio."""
    return {v.testo("Appartamento").strip(): v.testo("Struttura").strip()
            for v in dati.get(APPARTAMENTI, []) if v.testo("Appartamento").strip()}


def chiave_movimento(campi: dict) -> tuple:
    """Un arrivo o una partenza si riconosce da giorno, appartamento e movimento."""
    giorno = campi.get("Data", "")
    if not isinstance(giorno, date):
        letto = leggi_data(giorno)
        giorno = letto.date() if letto else None
    return giorno, str(campi.get("Appartamento", "")).strip(), str(campi.get("Movimento", "")).strip()


def copia(dati: dict[str, list[Voce]]) -> dict[str, list[Voce]]:
    """Una copia da poter cambiare: molto più veloce di deepcopy, perché le celle sono solo testi e numeri."""
    return {nome: [Voce(v.scheda, v.riga, dict(v.campi)) for v in voci] for nome, voci in dati.items()}


class Archivio:
    """Logica comune. Le sottoclassi dicono solo come leggere e scrivere."""

    di_prova = False

    def _leggi_schede(self, solo: tuple[str, ...] = ()) -> dict[str, list[list]]:
        """Tutte le schede, o almeno quelle in `solo`."""
        raise NotImplementedError

    def prendi_rilette(self) -> dict[str, list[Voce]]:
        """Le schede com'erano subito dopo l'ultima scrittura fatta da qui, se Google le ha già rimandate."""
        return {}

    def _salva(self, righe: list[dict], modifiche: list[dict], sposta: dict | None = None) -> None:
        """Aggiunge righe, cambia celle e sposta una riga in un'altra scheda: o tutto o niente."""
        raise NotImplementedError

    def svuota(self, attese: dict[str, int]) -> None:
        """Toglie le righe da tutte le sezioni. Si ferma se non sono più quante ne vedeva chi ha confermato."""
        raise NotImplementedError

    def leggi(self, solo: Iterable[str] = ()) -> dict[str, list[Voce]]:
        """Le righe di ogni scheda. Con `solo` legge soltanto quelle: su Google ogni scheda in più è attesa."""
        solo = tuple(solo)
        return self._interpreta(self._leggi_schede(solo) if solo else self._leggi_schede(), solo)

    @staticmethod
    def _interpreta(schede: dict[str, list[list]], solo: tuple[str, ...] = ()) -> dict[str, list[Voce]]:
        risultato = {}
        for nome, colonne in COLONNE.items():
            if solo and nome not in solo:
                continue
            if nome not in schede:
                if nome in FACOLTATIVE:
                    risultato[nome] = []
                    continue
                raise ErroreArchivio(f"Nel foglio manca la scheda «{nome}».")
            righe = schede[nome] or [[]]
            titoli = [str(c).strip() for c in righe[0]]
            mancanti = [c for c in colonne if c not in titoli]
            if mancanti:
                raise ErroreArchivio(
                    f"Nella scheda «{nome}» mancano le colonne: {', '.join(mancanti)}.")
            risultato[nome] = [
                Voce(nome, numero, dict(zip(titoli, list(riga) + [""] * len(titoli))))
                for numero, riga in enumerate(righe[1:], start=2)
                if any(c != "" for c in riga)
            ]
        return risultato

    def aggiungi(self, scheda: str, campi: dict, quando: datetime | None = None) -> None:
        self.salva([(scheda, campi)], quando)

    def salva(self, righe: list[tuple[str, dict]],
              quando: datetime | None = None,
              messaggio: Voce | None = None,
              annulla: Iterable[Voce] = ()) -> list[tuple[str, dict, bool]]:
        """Salva le righe, tutte o nessuna, con giorno e ora in cui sono state lasciate.

        Un arrivo o una partenza già presente non viene ripetuto: si cambiano solo i dettagli
        detti adesso. Restituisce ogni riga com'è diventata e se è nuova.
        `messaggio` è la riga del registro da cui vengono: nello stesso momento risulta smistata.
        """
        quando = quando or adesso()
        presenti = {}
        if any(scheda == ARRIVI for scheda, _ in righe):
            presenti = {chiave_movimento(v.campi): v for v in self.leggi((ARRIVI,))[ARRIVI]}
        nuove, risultato = [], []
        modifiche = [self._modifica(v, {"Octorate": ANNULLATO}) for v in annulla]
        if messaggio:
            modifiche.append(self._modifica(messaggio, {
                "Smistato": "Sì, dall'app", "Risposta dell'app": "Confermato"}))
        for scheda, campi in righe:
            campi = {c: v for c, v in campi.items() if v not in (None, "")}
            voce = presenti.get(chiave_movimento(campi)) if scheda == ARRIVI else None
            if voce:
                cambi = {c: campi[c] for c in ("Orario", "Numero persone", "Divano letto",
                                               "Richieste speciali", "Octorate") if c in campi}
                if voce.annullata and voce.testo("Appartamento") in IN_GESTIONE:
                    cambi["Octorate"] = DAL_FILE  # ridetto a voce dopo un annullamento: torna valido
                prima = voce.testo("Richieste speciali")
                if prima and "Richieste speciali" in cambi:
                    nuova = cambi["Richieste speciali"]
                    cambi["Richieste speciali"] = prima if nuova.lower() in prima.lower() \
                        else f"{prima}; {nuova}"
                if cambi:
                    modifiche.append(self._modifica(voce, cambi))
                risultato.append((scheda, voce.campi | cambi, False))
                continue
            if scheda == ARRIVI:
                campi.setdefault("Orario", ORARI_STANDARD[campi["Movimento"]])
            valori = {c: prepara_valore(c, v) for c, v in campi.items()}
            valori["Registrato il"] = in_numero(quando)
            if "Data" in COLONNE[scheda]:
                valori.setdefault("Data", int(in_numero(quando)))
            nuove.append({"scheda": scheda, "campi": valori})
            risultato.append((scheda, valori, True))
        self._salva(nuove, modifiche)
        return risultato

    @staticmethod
    def _modifica(voce: Voce, campi: dict) -> dict:
        """Le celle cambiano solo se la riga del foglio è ancora quella che si vedeva."""
        atteso = {c: voce.campi[c] for c in ("Data", "Registrato il", "Appartamento", "Movimento",
                                             "Cosa fare", "Problema", "Messaggio", "Smistato") if c in voce.campi}
        return {"scheda": voce.scheda, "riga": voce.riga, "atteso": atteso,
                "campi": {c: prepara_valore(c, v) for c, v in campi.items()}}

    def aggiorna(self, voce: Voce, colonna: str, valore) -> None:
        self.modifica(voce, {colonna: valore})

    def modifica(self, voce: Voce, campi: dict) -> None:
        self._salva([], [self._modifica(voce, campi)])

    def chiudi(self, voce: Voce, chi: str, quando: datetime | None = None) -> None:
        """Sposta una cosa fatta in "Archivio", con chi l'ha chiusa e quando."""
        self._sposta(voce, ARCHIVIO, {"Sezione": voce.scheda, "Stato": "Chiuso", "Chiuso da": chi,
                                      "Archiviato il": in_numero(quando or adesso())})

    def riapri(self, voce: Voce) -> None:
        """Rimette nella sua sezione una cosa chiusa per sbaglio."""
        if voce.testo("Sezione") not in DA_SVOLGERE:
            raise ErroreArchivio("Non so in quale sezione rimettere questa riga.")
        self._sposta(voce, voce.testo("Sezione"), {"Stato": "Aperto"})

    def _sposta(self, voce: Voce, dove: str, campi: dict) -> None:
        copia = {}
        for c, v in voce.campi.items():
            if c in COLONNE[dove] and v != "":
                data = leggi_data(v) if c.endswith("ato il") else None
                copia[c] = in_numero(data) if data else v if c in SCELTE else prepara_valore(c, v)
        perse = [c for c, v in voce.campi.items() if v != "" and c in COLONNE[voce.scheda]
                 and c not in COLONNE[dove] and voce.scheda != ARCHIVIO]
        if perse:
            raise ErroreArchivio(f"In «{dove}» manca la colonna {perse[0]}.")
        self._salva([], [], self._modifica(voce, {}) | {"dove": dove, "campi": copia | campi})


class FoglioCollegato(Archivio):
    """Il foglio Google vero, raggiunto con lo script collegamento_foglio.gs."""

    def __init__(self, indirizzo: str, subito: bool = False):
        """`subito`: le letture non aspettano chi sta scrivendo, e non lo fanno aspettare. Lo usano i siti."""
        self._indirizzo, self._subito = indirizzo.strip(), subito
        self._mio = threading.local()  # l'archivio è di tutti, ma ognuno rilegge quello che ha scritto lui

    def _chiama(self, **richiesta) -> dict:
        try:
            risposta = requests.post(self._indirizzo, json=richiesta, timeout=40)
            dati = risposta.json()
        except requests.Timeout as e:
            raise ErroreArchivio("Il foglio Google non ha risposto in tempo. Prima di riprovare "
                                 "controlla se la riga c'è già.") from e
        except requests.RequestException as e:  # comprende le risposte che non sono JSON
            raise ErroreArchivio("Non riesco a raggiungere il foglio Google. Controlla che lo "
                                 "script sia pubblicato con accesso «Chiunque».") from e
        if not dati.get("ok"):
            raise ErroreArchivio(dati.get("errore", "Il foglio Google ha dato un errore."))
        return dati

    def _leggi_schede(self, solo=()):
        return self._chiama(azione="leggi", schede=list(solo), subito=self._subito)["schede"]

    def _scrivi(self, **richiesta) -> None:
        """Con la risposta tornano le sezioni aggiornate: così il sito non deve rileggere il foglio."""
        self._mio.schede = None
        self._mio.schede = self._chiama(**richiesta, rileggi=list(DA_SVUOTARE) if self._subito else []).get("schede")

    def prendi_rilette(self):
        schede, self._mio.schede = getattr(self._mio, "schede", None), None
        try:
            return self._interpreta(schede, tuple(DA_SVUOTARE)) if schede else {}
        except ErroreArchivio:
            return {}  # è già salvato: si rilegge tutto come prima

    def _salva(self, righe, modifiche, sposta=None):
        self._scrivi(azione="salva", righe=righe, modifiche=modifiche, sposta=sposta)

    def svuota(self, attese):
        self._scrivi(azione="svuota", attese=attese)


class ArchivioProva(Archivio):
    """Dati inventati, tenuti in memoria: servono per provare l'app senza collegamenti."""

    di_prova = True

    def __init__(self, righe: dict[str, list[list]] | None = None):
        self._schede = {n: [list(c)] for n, c in COLONNE.items()}
        for nome, elenco in (righe or {}).items():
            self._schede[nome].extend(list(r) for r in elenco)

    def _leggi_schede(self, solo=()):
        return {n: [list(r) for r in righe] for n, righe in self._schede.items()}

    def _salva(self, righe, modifiche, sposta=None):
        celle = []
        for m in [*modifiche, *([sposta] if sposta else [])]:
            titoli, riga = self._schede[m["scheda"]][0], self._schede[m["scheda"]][m["riga"] - 1]
            if any(riga[titoli.index(c)] != v for c, v in m["atteso"].items()):
                raise ErroreArchivio(
                    "Il foglio è cambiato nel frattempo. Aggiorna la pagina e riprova.")
            if m is not sposta:
                celle += [(riga, titoli.index(c), v) for c, v in m["campi"].items()]
        for riga, posto, valore in celle:
            riga[posto] = valore
        if sposta:
            righe = [*righe, {"scheda": sposta["dove"], "campi": sposta["campi"]}]
            del self._schede[sposta["scheda"]][sposta["riga"] - 1]
        for r in righe:
            scheda = self._schede[r["scheda"]]
            scheda.append([r["campi"].get(c, "") for c in scheda[0]])

    def svuota(self, attese):
        if any(len(self._schede[s]) - 1 != n for s, n in attese.items()):
            raise ErroreArchivio("Il foglio è cambiato nel frattempo. Aggiorna la pagina e riprova.")
        for scheda in attese:
            del self._schede[scheda][1:]
