"""Punto di partenza della pagina per i proprietari. È un'app separata, con lo stesso codice.

Come app.py, ricarica i moduli tutti insieme dopo un aggiornamento.
"""

import importlib
import sys
import threading
from pathlib import Path

CARTELLA = Path(__file__).parent

with vars(sys).setdefault("_proprietari_lucchetto", threading.RLock()):
    versione = max(f.stat().st_mtime_ns for f in CARTELLA.glob("*.py"))
    if getattr(sys.modules.get("proprietari"), "versione_caricata", None) != versione:
        for nome in {f.stem for f in CARTELLA.glob("*.py")} - {"app_proprietari"}:
            sys.modules.pop(nome, None)
        importlib.invalidate_caches()
        importlib.import_module("proprietari").versione_caricata = versione
    pagina = sys.modules["proprietari"]

pagina.main()
