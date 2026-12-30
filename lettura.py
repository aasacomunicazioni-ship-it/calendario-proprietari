"""Letture di Google senza far aspettare chi usa il sito.

Leggere il foglio richiede qualche secondo. Se i dati in memoria sono recenti si mostrano quelli; se hanno più di
"fresca" secondi si mostrano lo stesso e intanto si rileggono in sottofondo. Solo oltre "massima" si aspetta.
Dopo una scrittura si butta l'oggetto intero, così la lettura dopo è sempre nuova.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextlib import nullcontext


class LetturaRapida:
    def __init__(self, fresca: float, massima: float):
        self._fresca, self._massima = fresca, massima
        self._valore, self._quando = None, None
        self._lucchetto = threading.Lock()  # una lettura per volta, anche con più persone insieme

    def _eta(self) -> float:
        return float("inf") if self._quando is None else time.monotonic() - self._quando

    def leggi(self, prendi: Callable, attesa: Callable = nullcontext):
        """"prendi" gira anche fuori dalla pagina: non deve usare Streamlit. "attesa" è l'avviso da mostrare se si aspetta."""
        if self._eta() > self._massima:
            with attesa(), self._lucchetto:
                if self._eta() > self._massima:  # intanto può averlo letto un altro
                    self._prendi(prendi)
        elif self._eta() > self._fresca:
            self.anticipa(prendi)
        return self._valore

    def metti(self, valore) -> None:
        """Dati nuovi arrivati per un'altra strada, per esempio con la risposta di una scrittura."""
        self._valore, self._quando = valore, time.monotonic()

    @property
    def valore(self):
        return self._valore

    def anticipa(self, prendi: Callable) -> None:
        """Legge in sottofondo, se non c'è già una lettura in corso o una recente."""
        if self._eta() > self._fresca and self._lucchetto.acquire(blocking=False):
            threading.Thread(target=self._sottofondo, args=(prendi,), daemon=True).start()

    def _sottofondo(self, prendi: Callable) -> None:
        try:
            self._prendi(prendi)
        except Exception:
            pass  # restano i dati di prima: se il problema dura, oltre "massima" lo vede chi apre la pagina
        finally:
            self._lucchetto.release()

    def _prendi(self, prendi: Callable) -> None:
        inizio = time.monotonic()  # i dati sono vecchi quanto l'inizio della lettura, non la fine
        self._valore = prendi()
        self._quando = inizio
