"""Legge i file Excel con le prenotazioni mandati dai proprietari, ognuno con colonne diverse.

Si leggono solo date, persone, appartamento, orario e stato. Le altre colonne, nomi degli ospiti
compresi, non vengono né lette né mostrate.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from appartamenti import IN_GESTIONE, correggi, trova
from mensile import RIGHE_MASSIME, ErroreFile, Lettura, giorno_scritto, ora_scritta
from privacy import nascondi_contatti

_DATA = r"(?:data |giorno )?(?:di |del |dell')?"
# Il titolo intero della colonna, in minuscolo e senza segni. L'ordine conta: il primo che va bene vince.
_TITOLI = {
    "arrivo": rf"{_DATA}(?:check ?in|in|arriv[oi]|ingresso|entrata|inizio|dal|arrival|start)(?: date| data)?",
    "partenza": rf"{_DATA}(?:check ?out|out|partenz[ae]|uscita|fine|al|departure|end)(?: date| data)?",
    "persone": r"(?:n|nr|num|numero|tot|totale)? ?(?:di |delle |degli )?(?:pax|person[ae]|ospiti|guests?|people)",
    "adulti": r"(?:n|nr|num|numero)? ?(?:di )?(?:adult[io]|adults)",
    "bambini": r"(?:n|nr|num|numero)? ?(?:di )?(?:bambin[io]|children|baby|bimbi)",
    "appartamento": r"(?:n|nr|num|numero|nome)? ?(?:app|appartament[oi]|apt|interno|alloggio|camera|unita|"
                    r"tipo di unita|room|unit)(?: [\d ]+)?",
    "orario": r"(?:ora|orario)(?: di)?(?: arrivo| check ?in)?",
    "notti": r"(?:n|nr|num|numero|durata)? ?(?:di )?(?:nott[ei]|nights?)(?: nott[ei])?",
    "stato": r"stato(?: prenotazione)?|status",
}
# Servono solo al file dei costi, per gli appartamenti di cui si seguono anche le prenotazioni.
_TITOLI |= {
    "prezzo": r"prezzo(?: prenotazione| totale)?|importo(?: totale)?|totale prenotazione",
    "portale": r"portale|canale|channel|ota", "manutenzioni": r"manutenzion[ei]",
    "Airbnb": r"air ?bnb", "Booking": r"booking(?: com)?", "Diretto": r"dirett[oa]",
}
DA_CHIEDERE = {"arrivo": "Giorno di arrivo", "partenza": "Giorno di partenza", "persone": "Numero di persone"}


@dataclass
class Foglio:
    nome: str
    righe: list  # sotto i titoli
    prima: int  # numero della prima di queste righe nel file
    titoli: dict[int, str]  # colonna e come chiamarla
    colonne: dict[str, int]  # quelle riconosciute
    appartamento: str = ""  # se lo dice il nome della scheda

    @property
    def chiaro(self) -> bool:
        return "arrivo" in self.colonne and ("partenza" in self.colonne or "notti" in self.colonne)

    @property
    def solo_uscite(self) -> bool:
        """C'è la colonna della partenza e nessun'altra con delle date: un arrivo dal titolo strano non va perso."""
        uscita = self.colonne.get("partenza")
        return uscita is not None and "arrivo" not in self.colonne and not any(
            _e_data(c) for r in self.righe for n, c in enumerate(r) if n != uscita)

    @property
    def impronta(self) -> tuple:
        return tuple(self.titoli.items())


@dataclass
class Prenotazione:
    """Un soggiorno, senza nomi. `altro` ha le voci del file dei costi: portale, prezzo, adulti..."""
    appartamento: str
    arrivo: date | None  # None: il proprietario ha mandato solo il check-out
    partenza: date
    persone: int = 0
    altro: dict = field(default_factory=dict)


@dataclass
class Richiesta:
    """Quello che dice la frase scritta accanto al file."""
    appartamenti: list[str]
    movimenti: tuple[str, ...]


def apri(contenuto: bytes) -> list[tuple[str, list]]:
    """Nome e righe di ogni scheda visibile. Va bene .xlsx, .xls e .csv."""
    try:
        if contenuto[:2] == b"PK":
            from openpyxl import load_workbook
            libro = load_workbook(io.BytesIO(contenuto), read_only=True, data_only=True)
            fogli = []
            for f in libro.worksheets:
                if f.sheet_state == "visible":
                    f.reset_dimensions()  # alcuni programmi scrivono dimensioni sbagliate
                    fogli.append((f.title, [list(r) for r in f.iter_rows(max_row=RIGHE_MASSIME + 1, max_col=40,
                                                                         values_only=True)]))
            return fogli
        if contenuto[:4] == b"\xd0\xcf\x11\xe0":
            import xlrd
            libro = xlrd.open_workbook(file_contents=contenuto)
            return [(f.name, [[_cella_xls(c, libro.datemode) for c in f.row(n)[:40]]
                              for n in range(min(f.nrows, RIGHE_MASSIME + 1))])
                    for f in libro.sheets() if f.visibility == 0]
        if b"\0" not in contenuto:
            try:
                testo = contenuto.decode("utf-8-sig")
            except UnicodeDecodeError:
                testo = contenuto.decode("cp1252")
            inizio = testo[:2000]
            separatore = max(";,\t", key=inizio.count)
            if separatore in inizio:
                righe = csv.reader(io.StringIO(testo), delimiter=separatore)
                return [("", [[c or None for c in r[:40]] for _, r in zip(range(RIGHE_MASSIME + 1), righe)])]
    except Exception as e:  # ogni libreria ha i suoi errori per un file rovinato
        raise ErroreFile("Non riesco ad aprire questo file. Prova a salvarlo di nuovo da Excel, in .xlsx.") from e
    raise ErroreFile("Questo non sembra un file Excel. Vanno bene .xlsx, .xls e .csv.")


def _cella_xls(cella, base: int):
    import xlrd
    if cella.ctype == xlrd.XL_CELL_DATE:
        try:
            return xlrd.xldate.xldate_as_datetime(cella.value, base)
        except (ValueError, OverflowError):
            return None
    return cella.value if cella.value != "" else None


def _semplice(titolo) -> str:
    testo = re.sub(r"[àá]", "a", str(titolo).lower()).replace("°", " ").replace("º", " ")
    return " ".join(re.sub(r"[^\w']+", " ", testo).split())


def _ruoli(riga: list) -> dict[str, int]:
    trovati = {}
    for posto, titolo in enumerate(riga):
        if isinstance(titolo, str):
            ruolo = next((r for r, m in _TITOLI.items() if re.fullmatch(m, _semplice(titolo))), None)
            if ruolo:
                trovati.setdefault(ruolo, posto)
    return trovati


def _e_data(valore) -> bool:
    if isinstance(valore, date):
        return True
    try:
        return isinstance(valore, str) and bool(giorno_scritto(valore, date.today()))
    except ValueError:
        return False


def _lettera(posto: int) -> str:
    return chr(65 + posto) if posto < 26 else "A" + chr(39 + posto)


def riconosci(nome: str, righe: list, elenco) -> Foglio | None:
    """Trova titoli e colonne di una scheda. Senza nessuna data non è un elenco di prenotazioni."""
    if not any(_e_data(c) for r in righe for c in r):
        return None
    posto_titoli, colonne = -1, {}
    for n, riga in enumerate(righe[:15]):
        ruoli = _ruoli(riga)
        if len(ruoli) > len(colonne) and not any(_e_data(c) for c in riga):
            posto_titoli, colonne = n, ruoli
    if posto_titoli < 0:  # titoli mai visti: la riga di sole parole sopra la prima data
        prima_data = next(n for n, r in enumerate(righe) if any(_e_data(c) for c in r))
        parole = [c for c in righe[prima_data - 1] if c not in (None, "")] if prima_data else []
        if len(parole) > 1 and all(isinstance(c, str) for c in parole):
            posto_titoli = prima_data - 1
    sotto = righe[posto_titoli + 1:]
    if "persone" in colonne:  # sotto "Ospiti" ci possono essere i nomi
        valori = [r[colonne["persone"]] for r in sotto if len(r) > colonne["persone"]]
        valori = [v for v in valori if v not in (None, "")]
        if sum(_persone(v) is not None for v in valori) * 2 < len(valori):
            del colonne["persone"]
    titoli = {}
    for p in range(max((len(r) for r in righe), default=0)):
        if any(p < len(r) and r[p] not in (None, "") for r in sotto):
            scritto = righe[posto_titoli][p] if posto_titoli >= 0 and p < len(righe[posto_titoli]) else None
            titoli[p] = f"Colonna {_lettera(p)}" + (f": {nascondi_contatti(str(scritto))[:40]}" if scritto else "")
    nomi = {a for _, _, a in trova(nome, elenco)}
    return Foglio(nome, sotto, posto_titoli + 2, titoli, colonne, nomi.pop() if len(nomi) == 1 else "")


def capisci(frase: str, elenco) -> Richiesta:
    """Da "aggiorna arrivi e partenze, appartamento 811" prende appartamenti e movimenti."""
    # La dettatura scrive "8 e 11" per 811.
    frase = re.sub(r"\b(\d) e (\d\d)\b", lambda m: m[1] + m[2] if m[1] + m[2] in elenco else m[0], frase)
    appartamenti = list(dict.fromkeys(a for _, _, a in trova(correggi(frase, elenco), elenco)))
    arrivi = re.search(r"\b(?:arriv|check[\s-]?in)", frase, re.IGNORECASE)
    partenze = re.search(r"\b(?:partenz|check[\s-]?out)", frase, re.IGNORECASE)
    movimenti = ("Arrivo",) if arrivi and not partenze else ("Partenza",) if partenze and not arrivi else \
        ("Arrivo", "Partenza")
    return Richiesta(appartamenti, movimenti)


def leggi_prenotazioni(foglio: Foglio, colonne: dict[str, int], appartamento: str, richiesta: Richiesta,
                       elenco: dict, oggi: date, lettura: Lettura, viste: dict, solo_uscita: bool = False) -> None:
    """Aggiunge a `lettura` un arrivo e una partenza per ogni prenotazione della scheda.

    Con `solo_uscita` va bene anche una riga che ha solo il giorno di partenza."""
    dove = f"{foglio.nome}, riga" if foglio.nome else "Riga"
    if len(foglio.righe) + foglio.prima - 1 > RIGHE_MASSIME:
        lettura.problemi.append(f"Il file è troppo lungo: leggo solo le prime {RIGHE_MASSIME} righe.")
    for numero, riga in enumerate(foglio.righe, start=foglio.prima):
        valori = {r: riga[p] if p < len(riga) else None for r, p in colonne.items()}
        valori = {r: v.strip() if isinstance(v, str) else v for r, v in valori.items()}
        if all(valori.get(r) in (None, "") for r in ("arrivo", "partenza")):
            continue  # righe vuote e totali
        try:
            nome = _appartamento(valori.get("appartamento"), appartamento) if "appartamento" in colonne \
                else appartamento
            if richiesta.appartamenti and nome not in richiesta.appartamenti:
                continue
            giorni = _giorni(valori, colonne, oggi, solo_uscita)
        except ValueError as e:
            lettura.problemi.append(f"{dove} {numero}: {e}.")
            continue
        lettura.appartamenti.add(nome)
        lettura.mesi |= {(g.year, g.month) for g in giorni.values()}
        if re.search(r"cancel|annull|no[\s_-]?show", str(valori.get("stato") or ""), re.IGNORECASE):
            lettura.cancellate += 1
            continue
        persone = _persone(valori.get("persone"))
        if persone is None and (adulti := _persone(valori.get("adulti"))):
            persone = adulti + (_persone(valori.get("bambini")) or 0)
        if not persone and max(giorni.values()) >= oggi:
            lettura.senza_persone += 1
        if len(giorni) == 2 and len(richiesta.movimenti) == 2:
            lettura.prenotazioni.append(Prenotazione(nome, giorni["Arrivo"], giorni["Partenza"], persone or 0,
                                                     _per_i_costi(valori)))
        elif solo_uscita and list(giorni) == ["Partenza"]:
            lettura.prenotazioni.append(Prenotazione(nome, None, giorni["Partenza"], persone or 0, _per_i_costi(valori)))
        for movimento, giorno in giorni.items():
            if movimento not in richiesta.movimenti:
                continue
            if giorno < oggi:
                lettura.passate += 1
                continue
            campi = {"Data": giorno, "Movimento": movimento, "Struttura": elenco.get(nome, ""), "Appartamento": nome}
            if persone:
                campi["Numero persone"] = persone
            if movimento == "Arrivo" and valori.get("orario") not in (None, ""):
                try:
                    campi["Orario"] = ora_scritta(valori["orario"])
                except ValueError:
                    pass  # resta l'orario standard
            chiave = nome, movimento, giorno
            if chiave not in viste:
                viste[chiave] = campi, giorni
                lettura.righe.append(campi)
            elif viste[chiave] != (campi, giorni):
                quale = "un altro arrivo" if movimento == "Arrivo" else "un'altra partenza"
                lettura.problemi.append(f"{dove} {numero}: c'è già {quale} di {nome} il {giorno:%d/%m/%Y}, "
                                        "con dettagli diversi.")


def _appartamento(valore, della_scheda: str) -> str:
    nome = str(int(valore) if isinstance(valore, float) and valore.is_integer() else valore or "").strip()
    if not nome:
        if della_scheda:
            return della_scheda
        raise ValueError("manca l'appartamento")
    trovati = {a for _, _, a in trova(nome, IN_GESTIONE)}
    if not trovati and re.fullmatch(r"\d\d", nome):  # "21" per 821
        trovati = {a for a in IN_GESTIONE if a.endswith(nome)}
    if len(trovati) != 1:
        raise ValueError("l'appartamento non è tra quelli in gestione")
    return trovati.pop()


def _giorni(valori: dict, colonne: dict, oggi: date, solo_uscita: bool = False) -> dict[str, date]:
    giorni = {}
    for ruolo, movimento in (("arrivo", "Arrivo"), ("partenza", "Partenza")):
        if ruolo in colonne:
            if valori[ruolo] in (None, ""):
                if solo_uscita and ruolo == "arrivo" and valori.get("partenza") not in (None, ""):
                    continue
                raise ValueError(f"manca il giorno di {ruolo}")
            try:
                giorni[movimento] = giorno_scritto(valori[ruolo], oggi)
            except ValueError:  # il valore non si mostra: potrebbe essere la colonna sbagliata
                raise ValueError(f"non capisco il giorno di {ruolo}") from None
    if "partenza" not in colonne and "notti" in colonne:
        notti = _persone(valori["notti"])
        if not notti:
            raise ValueError("non capisco il numero di notti")
        giorni["Partenza"] = giorni["Arrivo"] + timedelta(days=notti)
    if len(giorni) == 2 and giorni["Partenza"] <= giorni["Arrivo"]:
        raise ValueError(f"la partenza ({giorni['Partenza']:%d/%m/%Y}) non è dopo l'arrivo "
                         f"({giorni['Arrivo']:%d/%m/%Y})")
    return giorni


def _per_i_costi(valori: dict) -> dict:
    altro = {"adulti": _persone(valori.get("adulti")), "prezzo": _importo(valori.get("prezzo")),
             "manutenzioni": _importo(valori.get("manutenzioni"))}
    segnati = [p for p in ("Airbnb", "Booking", "Diretto") if valori.get(p) not in (None, "", 0)]
    scritto = str(valori.get("portale") or "").lower().replace(" ", "")
    detti = [p for p in ("Airbnb", "Booking", "Diretto") if p.lower() in scritto]
    if len(portale := detti or segnati) == 1:
        altro["portale"] = portale[0]
    return {c: v for c, v in altro.items() if v}


def _importo(valore) -> float | None:
    if isinstance(valore, str):
        testo = re.sub(r"[€\s]|eur(?:o)?", "", valore.lower())
        if "," in testo:
            testo = testo.replace(".", "").replace(",", ".")
        valore = float(testo) if re.fullmatch(r"\d+(?:\.\d+)?", testo) else None
    return float(valore) if isinstance(valore, (int, float)) and valore > 0 else None


def _persone(valore) -> int | None:
    """Capisce 2, "2 pax", "2+1", "2 adulti, 1 bambino"."""
    if isinstance(valore, (int, float)) and not isinstance(valore, bool):
        return int(valore) if 0 <= valore < 100 and valore == int(valore) else None
    testo = str(valore or "").lower().strip()
    parola = r"(?:\s*(?:pax|person[ae]|ospit[ei]|guests?|adult[ios]*|bambin[oi]|child(?:ren)?|baby|nott[ei]|nights?))?"
    if not re.fullmatch(rf"\d{{1,2}}(?:\.0)?{parola}(?:\s*(?:\+|,|e|-)\s*\d{{1,2}}{parola})*", testo):
        return None
    return sum(int(n) for n in re.findall(r"\d{1,2}(?!\d)", testo.replace(".0", "")))
