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
    nostri = {f.stem for f in CARTELLA.glob("*.py")} - {"app_proprietari"}
    caricati = getattr(sys.modules.get("proprietari"), "caricati", None)
    # Streamlit scarta i moduli anche da solo, in ritardo e non sempre tutti: se ne manca uno si riparte da capo.
    if not caricati or caricati[0] != versione or any(sys.modules.get(n) is not m for n, m in caricati[1].items()):
        for nome in nostri:
            sys.modules.pop(nome, None)
        importlib.invalidate_caches()
        importlib.import_module("proprietari").caricati = versione, {n: sys.modules[n] for n in nostri if n in sys.modules}
    pagina = sys.modules["proprietari"]

pagina.main()
