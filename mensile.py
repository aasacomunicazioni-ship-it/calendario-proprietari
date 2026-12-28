"""Legge il file Excel con arrivi e partenze degli appartamenti in gestione.

Dal file si prendono solo le colonne del modello: le altre, nomi degli ospiti compresi, non vengono lette.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from appartamenti import IN_GESTIONE
from archivio import ARRIVI, DAL_FILE, Voce, chiave_movimento
from privacy import nascondi_contatti

COLONNE_FILE = {"Data": 14, "Arrivo o partenza": 19, "Appartamento": 15, "Orario": 10, "Persone": 10,
                "Divano letto": 14, "Richieste": 44}
OBBLIGATORIE = ("Data", "Arrivo o partenza", "Appartamento")
RIGHE_MODELLO, RIGHE_MASSIME = 400, 2000
_MESI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]


class ErroreFile(Exception):
    """Problema da mostrare a chi carica il file."""


@dataclass
class Lettura:
    righe: list[dict] = field(default_factory=list)
    problemi: list[str] = field(default_factory=list)  # "Riga 12: ..."
    passate: int = 0  # righe di giorni già passati
    mesi: set[tuple[int, int]] = field(default_factory=set)
    appartamenti: set[str] = field(default_factory=set)  # vuoto: tutti quelli in gestione
    cancellate: int = 0  # prenotazioni che il file dà per cancellate
    senza_persone: int = 0
    prenotazioni: list = field(default_factory=list)  # quelle intere, per il file dei costi


@dataclass
class Confronto:
    nuove: list[dict] = field(default_factory=list)
    cambiate: list[tuple[dict, str]] = field(default_factory=list)  # riga e che cosa cambia
    uguali: int = 0
    sparite: list[Voce] = field(default_factory=list)


def modello() -> bytes:
    """Il file vuoto da compilare, con i menu a tendina."""
    libro = Workbook()
    foglio = libro.active
    foglio.title = ARRIVI
    for n, (titolo, larghezza) in enumerate(COLONNE_FILE.items(), start=1):
        cella = foglio.cell(1, n, titolo)
        cella.font, cella.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F4D43")
        foglio.column_dimensions[get_column_letter(n)].width = larghezza
    foglio.freeze_panes = "A2"
    formati = {"Data": "dd/mm/yyyy", "Appartamento": "@", "Orario": "hh:mm"}
    for n, titolo in enumerate(COLONNE_FILE, start=1):
        for riga in range(2, RIGHE_MODELLO + 2):
            foglio.cell(riga, n).number_format = formati.get(titolo, "General")
    for titolo, scelte in (("Arrivo o partenza", ("Arrivo", "Partenza")), ("Appartamento", IN_GESTIONE),
                           ("Divano letto", ("Sì", "No"))):
        menu = DataValidation(type="list", formula1=f'"{",".join(scelte)}"', allow_blank=True, showErrorMessage=False)
        lettera = get_column_letter(list(COLONNE_FILE).index(titolo) + 1)
        menu.add(f"{lettera}2:{lettera}{RIGHE_MODELLO + 1}")
        foglio.add_data_validation(menu)

    aiuto = libro.create_sheet("Come si compila")
    aiuto.column_dimensions["A"].width = 100
    for testo in ("Scrivi nella scheda «Arrivi e partenze», una riga per ogni arrivo e una per ogni partenza.",
                  "Servono sempre: data, arrivo o partenza, appartamento. Il resto si può lasciare vuoto.",
                  "Senza orario vale: 11 per le partenze, 15 per gli arrivi.",
                  "Divano letto: Sì se va aperto.",
                  "Esempio: 05/01/2027, Arrivo, 806, 16:00, 3, Sì, serve la culla.",
                  "Non scrivere nomi, telefoni o email degli ospiti.",
                  "Se durante il mese cambia qualcosa, correggi questo stesso file e ricaricalo intero."):
        aiuto.append([testo])
        aiuto.cell(aiuto.max_row, 1).alignment = Alignment(wrap_text=True)
    uscita = io.BytesIO()
    libro.save(uscita)
    return uscita.getvalue()


def leggi_modello(fogli: list, elenco: dict, oggi: date) -> Lettura | None:
    """Legge il nostro modello compilato. Se il file è fatto in un altro modo non restituisce niente."""
    for _, righe in fogli:
        for n, riga in enumerate(righe[:10]):
            titoli = {_titolo(c): posto for posto, c in reversed(list(enumerate(riga))) if c is not None}
            if all(c.lower() in titoli for c in OBBLIGATORIE):
                posti = {c: titoli[c.lower()] for c in COLONNE_FILE if c.lower() in titoli}
                return _leggi_righe(righe[n + 1:], n + 2, posti, elenco, oggi, len(righe) > RIGHE_MASSIME)
    return None


def _titolo(valore) -> str:
    testo = " ".join(str(valore).lower().split())
    return {"movimento": "arrivo o partenza", "numero persone": "persone", "richieste speciali": "richieste",
            "ora": "orario"}.get(testo, testo)


def _leggi_righe(righe: list, prima: int, posti: dict, elenco: dict, oggi: date, troppe: bool) -> Lettura:
    lettura, viste = Lettura(), {}
    if troppe:
        lettura.problemi.append(f"Il file è troppo lungo: leggo solo le prime {RIGHE_MASSIME} righe.")
    for numero, riga in enumerate(righe, start=prima):
        valori = {c: riga[p] if p < len(riga) else None for c, p in posti.items()}
        valori = {c: v.strip() if isinstance(v, str) else v for c, v in valori.items()}
        if all(v in (None, "") for v in valori.values()):
            continue
        try:
            campi = _campi(valori, elenco, oggi)
        except ValueError as e:
            lettura.problemi.append(f"Riga {numero}: {e}.")
            continue
        lettura.mesi.add((campi["Data"].year, campi["Data"].month))
        if campi["Data"] < oggi:
            lettura.passate += 1
            continue
        chiave = chiave_movimento(campi)
        if chiave not in viste:
            viste[chiave] = numero, campi
            lettura.righe.append(campi)
        elif viste[chiave][1] != campi:
            lettura.problemi.append(f"Riga {numero}: è la stessa della riga {viste[chiave][0]}, ma con dettagli diversi.")
    return lettura


def _campi(valori: dict, elenco: dict, oggi: date) -> dict:
    movimento = str(valori["Arrivo o partenza"] or "").lower()
    if re.match(r"arriv|check[\s-]?in\b", movimento):
        tipo = "Arrivo"
    elif re.match(r"parten|part[ei]\b|check[\s-]?out\b", movimento):
        tipo = "Partenza"
    else:
        raise ValueError("scrivi «Arrivo» o «Partenza»")
    nome = valori["Appartamento"]
    nome = str(int(nome) if isinstance(nome, float) and nome.is_integer() else nome or "").strip()
    if not nome:
        raise ValueError("manca l'appartamento")
    if nome not in IN_GESTIONE:
        raise ValueError(f"«{nome}» non è tra gli appartamenti in gestione")
    campi = {"Data": giorno_scritto(valori["Data"], oggi), "Movimento": tipo, "Struttura": elenco.get(nome, ""),
             "Appartamento": nome}
    if (orario := valori.get("Orario")) not in (None, ""):
        campi["Orario"] = ora_scritta(orario)
    if (persone := valori.get("Persone")) not in (None, ""):
        numero = re.fullmatch(r"(\d{1,2})(?:\.0)?(?:\s*(?:person[ae]|ospit[ei]|pax))?", str(persone).lower())
        if not numero or not int(numero[1]):
            raise ValueError(f"non capisco il numero di persone «{persone}»")
        campi["Numero persone"] = int(numero[1])
    if (divano := valori.get("Divano letto")) not in (None, ""):
        detto = str(divano).lower()
        if detto not in ("sì", "si", "si'", "x", "no"):
            raise ValueError("in «Divano letto» scrivi Sì o No")
        campi["Divano letto"] = "No" if detto == "no" else "Sì"
    if (richieste := valori.get("Richieste")) not in (None, ""):
        campi["Richieste speciali"] = nascondi_contatti(str(richieste))
    return campi


def giorno_scritto(valore, oggi: date) -> date:
    if isinstance(valore, datetime):
        return valore.date()
    if isinstance(valore, date):
        return valore
    if valore in (None, ""):
        raise ValueError("manca la data")
    testo = re.sub(r"^(?:lun|mar|mer|gio|ven|sab|dom)[a-zì]*[.,]?\s+(?=\d)|[\sT]+\d{1,2}:\d{2}(?::\d{2})?.*$", "",
                   str(valore).strip(), flags=re.IGNORECASE).lower()
    if iso := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", testo):
        testo = f"{iso[3]}/{iso[2]}/{iso[1]}"
    m = re.fullmatch(r"(\d{1,2})(?:[/.\-](\d{1,2})|\s+([a-z]{3})[a-z]*)(?:[/.\-\s]+(\d{4}|\d{2}))?", testo)
    try:
        mese = int(m[2]) if m[2] else _MESI.index(m[3]) + 1
        if m[4]:
            return date(int(m[4]) + (2000 if len(m[4]) == 2 else 0), mese, int(m[1]))
        giorno = date(oggi.year, mese, int(m[1]))  # senza anno vale la data più vicina
        return giorno if (oggi - giorno).days < 180 else giorno.replace(year=oggi.year + 1)
    except (TypeError, ValueError):
        raise ValueError(f"non capisco la data «{valore}»") from None


def ora_scritta(valore) -> time:
    if isinstance(valore, datetime):
        return valore.time().replace(second=0, microsecond=0)
    if isinstance(valore, time):
        return valore.replace(second=0, microsecond=0)
    if isinstance(valore, float) and 0 < valore < 1:
        minuti = round(valore * 1440)
        return time(minuti // 60 % 24, minuti % 60)
    if m := re.fullmatch(r"(?:alle\s+)?(\d{1,2})(?:[:.](\d{2}))?(?::00)?", str(valore).lower()):
        if int(m[1]) < 24 and int(m[2] or 0) < 60:
            return time(int(m[1]), int(m[2] or 0))
    raise ValueError(f"non capisco l'orario «{valore}»")


def confronta(lettura: Lettura, movimenti: list[Voce]) -> Confronto:
    """Che cosa cambia rispetto a quello che c'è già. `movimenti` parte da oggi."""
    esito, presenti = Confronto(), {
        chiave_movimento(v.campi): v for v in movimenti
        if not lettura.appartamenti or v.testo("Appartamento") in lettura.appartamenti}
    for campi in lettura.righe:
        voce = presenti.pop(chiave_movimento(campi), None)
        if not voce:
            esito.nuove.append(campi)
            continue
        nuova, cambi = Voce(ARRIVI, 0, campi), []
        if voce.annullata:
            cambi.append("era annullato, torna valido")
        for colonna, nome in (("Orario", "orario"), ("Numero persone", "persone"), ("Divano letto", "divano letto"),
                              ("Richieste speciali", "richieste")):
            prima, dopo = voce.testo(colonna), nuova.testo(colonna)
            gia_detta = colonna == "Richieste speciali" and dopo.lower() in prima.lower()
            if dopo and dopo != prima and not gia_detta:
                cambi.append(f"{nome}: {prima or 'non detto'} → {dopo}")
        if cambi:
            esito.cambiate.append((campi, ", ".join(cambi)))
        else:
            esito.uguali += 1
            if voce.testo("Octorate") != DAL_FILE:  # era stata aggiunta a voce: da ora la segue il file
                esito.cambiate.append((campi, "già inserito a voce"))
                esito.uguali -= 1
    if not lettura.problemi:  # una riga non capita potrebbe essere proprio quella che sembra mancare
        esito.sparite = [v for v in presenti.values() if v.testo("Octorate") == DAL_FILE
                         and (v.giorno("Data").year, v.giorno("Data").month) in lettura.mesi]
    return esito


def da_salvare(confronto: Confronto, autore: str) -> list[tuple[str, dict]]:
    return [(ARRIVI, campi | {"Scritto da": autore, "Octorate": DAL_FILE})
            for campi in (*confronto.nuove, *(c for c, _ in confronto.cambiate))]
