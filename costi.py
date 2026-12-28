"""Scrive i check-out nel file "Appartamenti in gestione", dove si calcola il costo delle pulizie."""

from __future__ import annotations

from datetime import date

import requests

from prenotazioni import Prenotazione


class ErroreCosti(Exception):
    """Problema da mostrare a chi salva."""


class CostiCollegati:
    """Il file vero, raggiunto con lo script collegamento_costi.gs."""

    def __init__(self, indirizzo: str):
        self._indirizzo = indirizzo.strip()

    def salva(self, prenotazioni: list[Prenotazione], tolte: list[tuple[str, date]] = ()) -> dict:
        """Una riga per check-out: aggiunge quelle nuove, aggiorna quelle che ci sono già.

        `tolte` sono i check-out cancellati, con l'appartamento. Restituisce quante righe sono cambiate.
        """
        righe = [{"scheda": p.appartamento, "uscita": str(p.partenza), "entrata": str(p.arrivo),
                  "persone": p.persone or "", **p.altro} for p in prenotazioni]
        try:
            risposta = requests.post(self._indirizzo, timeout=40, json={
                "azione": "salva", "righe": righe,
                "togli": [{"scheda": a, "uscita": str(g)} for a, g in tolte]})
            dati = risposta.json()
        except (requests.RequestException, ValueError) as e:
            raise ErroreCosti("Il file dei costi non risponde. Riprova tra poco: non si creano doppioni.") from e
        if not dati.get("ok"):
            raise ErroreCosti(dati.get("errore") or "Il file dei costi ha dato un errore.")
        return dati


class CostiProva:
    """Fa finta di scrivere, finché il file vero non è collegato."""

    def __init__(self):
        self.righe: dict[tuple[str, date], Prenotazione] = {}

    def salva(self, prenotazioni: list[Prenotazione], tolte: list[tuple[str, date]] = ()) -> dict:
        for chiave in tolte:
            self.righe.pop(chiave, None)
        nuove = {(p.appartamento, p.partenza): p for p in prenotazioni}
        conta = {"ok": True, "nuove": len(nuove.keys() - self.righe.keys()),
                 "aggiornate": sum(self.righe.get(c, p) != p for c, p in nuove.items()), "tolte": len(tolte)}
        self.righe |= nuove
        return conta
