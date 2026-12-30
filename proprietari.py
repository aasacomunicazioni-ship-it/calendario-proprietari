"""La pagina per i proprietari: un riquadro dove scrivere o caricare arrivi e partenze, e nient'altro.

Ogni link vale per un solo appartamento. Quello che è chiaro si salva subito e la pagina ripete che cosa ha
capito; se manca qualcosa lo chiede e non salva niente.
"""

from __future__ import annotations

import time
from collections import Counter
from datetime import date
from pathlib import Path
from time import time_ns

import streamlit as st

from archivio import APPARTAMENTI, ARRIVI, ArchivioProva, ErroreArchivio, FoglioCollegato, adesso, copia, elenco_appartamenti
from avvisi import prossimi_movimenti
from bot import ErroreBot, leggi_messaggio, quante_persone
from calendari import completa_uscite, confronta, da_salvare, errori, riconosci_link, soggiorni
from costi import CostiCollegati, CostiProva, ErroreCosti
from frasi import cancella, ha_date, prepara
from foto import ErroreFoto, leggi_righe, prepara_lettore
from lettura import LetturaRapida
from mensile import ErroreFile, Lettura
from prenotazioni import Prenotazione, apri, capisci, leggi_prenotazioni, riconosci
from resoconto import chiede_report, mese_chiesto, report

CARTELLA = Path(__file__).parent
# Cambia ogni volta che i moduli si ricaricano: gli oggetti tenuti in memoria con quelli vecchi non si usano più.
VERSIONE = time_ns()
SECONDI_DI_PASSEGGIATA = 3  # Bonita cammina almeno questo, anche se la lettura è più veloce
SALUTO = "Ciao, sono Bonita! Scrivi qui di che cosa mi devo occupare per il tuo appartamento nel prossimo mese."
LETTURE_AL_GIORNO = 15  # per appartamento: l'uso gratuito del bot è condiviso


def segreto(nome: str):
    try:
        return st.secrets.get(nome)
    except FileNotFoundError:
        return None


COLLEGAMENTO, COLLEGAMENTO_COSTI = segreto("COLLEGAMENTO"), segreto("COLLEGAMENTO_COSTI")
LINK_CHIAVE, GROQ_CHIAVE = segreto("LINK_CHIAVE"), segreto("GROQ_CHIAVE")


@st.cache_resource
def _apri_archivio(versione: int):
    return FoglioCollegato(COLLEGAMENTO, subito=True) if COLLEGAMENTO else ArchivioProva()


def apri_archivio():
    return _apri_archivio(VERSIONE)


@st.cache_resource
def _apri_costi(versione: int):
    return CostiCollegati(COLLEGAMENTO_COSTI) if COLLEGAMENTO_COSTI else CostiProva()


def apri_costi():
    return _apri_costi(VERSIONE)


@st.cache_resource(show_spinner=False)
def lettore_foto():
    return prepara_lettore()


@st.cache_resource
def letture_fatte() -> Counter:
    return Counter()


@st.cache_resource(show_spinner=False)
def _leggi_foglio(versione: int) -> LetturaRapida:
    return LetturaRapida(fresca=30, massima=60)


def leggi_foglio():
    archivio = apri_archivio()
    return copia(_leggi_foglio(VERSIONE).leggi(lambda: archivio.leggi((ARRIVI, APPARTAMENTI))))


def anticipa_foglio() -> None:
    """Il foglio si legge mentre il proprietario scrive: quando preme "Invia" è già pronto."""
    if COLLEGAMENTO:
        archivio = apri_archivio()
        _leggi_foglio(VERSIONE).anticipa(lambda: archivio.leggi((ARRIVI, APPARTAMENTI)))


def appartamento_del_link() -> str:
    if LINK_CHIAVE:
        return riconosci_link(st.query_params.get("a", ""), st.query_params.get("k", ""), LINK_CHIAVE)
    return "" if COLLEGAMENTO else "811"  # senza nessun collegamento è solo una prova


def in_breve(p: Prenotazione) -> str:
    persone = f", {p.persone} {'persona' if p.persone == 1 else 'persone'}" if p.persone else ""
    if not p.arrivo:
        return f"check-out {p.partenza:%d/%m/%Y}{persone}"
    return f"dal {p.arrivo:%d/%m} al {p.partenza:%d/%m/%Y}{persone}"


def leggi_excel(contenuto: bytes, appartamento: str, oggi) -> tuple[list[Prenotazione], list[str]]:
    lettura, richiesta = Lettura(), capisci(appartamento, {appartamento: ""})
    for nome, righe in apri(contenuto):
        foglio = riconosci(nome, righe, {appartamento: ""})
        if foglio and (foglio.chiaro or foglio.solo_uscite):
            leggi_prenotazioni(foglio, foglio.colonne, appartamento, richiesta, {appartamento: ""}, oggi, lettura, {},
                               solo_uscita=True)
    trovate = [p for p in lettura.prenotazioni if p.partenza >= oggi]
    if not trovate and not lettura.problemi:
        raise ErroreFile("Non trovo prenotazioni future in questo file. Servono una colonna per l'arrivo, una per la "
                         "partenza e una per il numero di persone, oppure solo quella dei check-out.")
    return trovate, lettura.problemi


def leggi(testo: str, file, appartamento: str, oggi, uscita: date | None = None) -> tuple[list[Prenotazione], list[str]]:
    """Le prenotazioni mandate e che cosa non è chiaro."""
    if uscita:
        scelta = Prenotazione(appartamento, None, uscita, 0 if file else quante_persone(testo))
        if not file and not ha_date(prepara(testo, oggi)):
            if cancella(testo):
                scelta.altro["cancellata"] = True
            return [scelta], []
        trovate, dubbi = leggi(testo, file, appartamento, oggi)
        return trovate + [scelta], dubbi
    contenuto = file.getvalue() if file else b""
    if file and file.name.lower().rsplit(".", 1)[-1] in ("xlsx", "xls", "csv"):
        return leggi_excel(contenuto, appartamento, oggi)
    fatte = letture_fatte()
    if fatte[appartamento, oggi] >= LETTURE_AL_GIORNO:
        raise ErroreBot("Per oggi hai mandato troppi messaggi. Riprova domani o avvisa AASA.")
    fatte[appartamento, oggi] += 1
    if file:
        testo = f"{testo}\n" + "\n".join(leggi_righe(contenuto, lettore_foto()))
    trovate, dubbi = leggi_messaggio(testo, appartamento, GROQ_CHIAVE, oggi)
    return trovate, ["Qualcosa non era chiaro: se qui manca una prenotazione, scrivila di nuovo."] if dubbi else []


def completa(testo: str, trovate: list[Prenotazione]) -> list[Prenotazione]:
    """Aggiunge quelle rimaste in sospeso, per esempio perché mancava il numero di persone."""
    sospese = st.session_state.get("sospese", [])
    senza = [p for p in sospese if p.arrivo and not p.persone]
    if not trovate and len(senza) == 1:
        senza[0].persone = quante_persone(testo)
    return [p for p in sospese if p not in trovate and not any(
        (p.arrivo or p.partenza) < n.partenza and (n.arrivo or n.partenza) < p.partenza for n in trovate)] + trovate


def salva(prenotazioni: list[Prenotazione], appartamento: str, oggi) -> list[str]:
    """Salva e dice, riga per riga, che cosa è cambiato."""
    dati = leggi_foglio()
    movimenti = [v for v in prossimi_movimenti(dati, date.min) if v.testo("Appartamento") == appartamento]
    valide = completa_uscite([p for p in prenotazioni if not p.altro.get("cancellata")], movimenti)
    via, righe = [], [in_breve(p) for p in valide]
    for p in (p for p in prenotazioni if p.altro.get("cancellata")):
        trovata = [v for coppia in soggiorni(movimenti) if coppia[1] and coppia[1].giorno("Data") == p.partenza
                   and (not coppia[0] or p.arrivo in (None, coppia[0].giorno("Data"))) for v in coppia if v]
        if not p.arrivo and len(trovata) == 2:  # il soggiorno intero, e la risposta lo dice
            p.arrivo = trovata[0].giorno("Data")
        via += trovata
        righe.append(f"cancellata: {in_breve(p)}" if trovata else f"da cancellare, ma non la trovo: {in_breve(p)}")
    cambi = confronta(valide, movimenti, via, elenco_appartamenti(dati).get(appartamento, ""), oggi)
    # Prima i costi: rifarlo non crea doppioni, quindi se il foglio non risponde basta riprovare.
    intere = [p for p in valide if p.arrivo]
    via_dai_costi = [(appartamento, v.giorno("Data")) for v in cambi.tolte if v.testo("Movimento") == "Partenza"]
    if intere or via_dai_costi:
        apri_costi().salva(intere, via_dai_costi)
    if sole := [p for p in valide if not p.arrivo]:
        try:
            apri_costi().salva(sole)
        except ErroreCosti as e:
            # Lo script su Google è ancora quello che vuole l'arrivo: la pulizia si salva lo stesso, e prima
            # dell'email gestione.py avvisa che nel file in gestione manca.
            if "Data non valida" not in str(e):
                raise
    if cambi.righe or cambi.tolte:
        apri_archivio().salva(da_salvare(cambi, f"Proprietario {appartamento}"), annulla=cambi.tolte)
        _leggi_foglio.clear()
    return righe


def ricevi(testo: str, file, appartamento: str, oggi, uscita: date | None = None) -> tuple[bool, str]:
    """Se è andata bene e la risposta da mostrare."""
    try:
        if not file and not uscita and chiede_report(testo, oggi):
            movimenti = [v for v in prossimi_movimenti(leggi_foglio(), date.min)
                         if v.testo("Appartamento") == appartamento]
            return True, report(movimenti, mese_chiesto(testo, oggi), oggi)
        trovate, dubbi = leggi(testo, file, appartamento, oggi, uscita)
        tutte = completa(testo, trovate)
        if not tutte:
            return False, "Non ho trovato le date. " + (" ".join(dubbi) if dubbi else
                                                        "Scrivi arrivo, partenza e numero di persone, o "
                                                        "solo il check-out.")
        valide = [p for p in tutte if not p.altro.get("cancellata")]
        if mancanze := errori(valide, oggi):
            st.session_state.sospese = tutte
            return False, "Non ho ancora salvato. Scrivimi solo questo:\n" + "\n".join(f"- {m}" for m in mancanze)
        righe = salva(tutte, appartamento, oggi)
    except (ErroreBot, ErroreFoto, ErroreFile) as e:
        return False, str(e)
    except (ErroreCosti, ErroreArchivio):
        return False, "In questo momento il calendario non risponde. Riprova tra qualche minuto."
    st.session_state.pop("sospese", None)
    return True, "**Ricevuto, grazie!**\n" + "\n".join(f"- {r}" for r in righe) + "\n\n" + "\n\n".join(
        [*dubbi[:5], "Se c'è un errore, scrivi di nuovo le date giuste."])


def bonita(posto, fumetto: str, cammina: bool = False) -> None:
    disegno = "bonita-cammina" if cammina else "bonita"
    posto.markdown(f"<div class='bonita'><div class='fumetto'>{fumetto}</div><img class='{disegno}' alt='Bonita' "
                   f"src='app/static/{disegno}.svg'></div>", unsafe_allow_html=True)


def main() -> None:
    st.set_page_config(page_title="Calendario pulizie", page_icon="🗓️", layout="centered")
    st.html(CARTELLA / "stile.css")
    appartamento, oggi = appartamento_del_link(), adesso().date()
    if not appartamento:
        st.markdown("<div class='testata'><div class='nome'>Calendario pulizie</div></div>", unsafe_allow_html=True)
        st.error("Questo link non è valido. Chiedi ad AASA il link del tuo appartamento.")
        return
    anticipa_foglio()
    prova = "" if COLLEGAMENTO else "<div class='giorno'><span class='prova'>Versione di prova</span></div>"
    st.markdown(f"<div class='testata'><div class='nome'>Appartamento {appartamento}</div>{prova}</div>",
                unsafe_allow_html=True)
    cane = st.empty()
    bonita(cane, SALUTO)
    esito = st.empty()
    if risposta := st.session_state.get("risposta"):
        bene, messaggio = risposta
        (esito.success if bene else esito.warning)(messaggio, icon="✅" if bene else "✋")
    mandati, riquadro = st.session_state.get("mandati", 0), st.empty()
    with riquadro.container(border=True, key="file-prenotazioni"):
        testo = st.text_area("Messaggio", key=f"testo-{mandati}", height=200, max_chars=4000,
                             label_visibility="collapsed", placeholder="Scrivi qui arrivi, partenze e numero di "
                             "persone, o eventuali modifiche e cancellazioni.\n\nPer esempio: dal 5 all'8 gennaio, "
                             "2 persone.\nOppure solo: check-out 8 gennaio.\n\nPuoi anche chiedermi: fammi il report di gennaio.")
        file = st.file_uploader("oppure carica una foto o un file Excel", key=f"file-{mandati}",
                                type=["png", "jpg", "jpeg", "webp", "xlsx", "xls", "csv"],
                                help="Se nella foto ci sono nomi o numeri di telefono, ritagliala prima.")
        uscita = st.date_input("Hai solo il check-out? Scegli il giorno", value=None, min_value=oggi,
                               format="DD/MM/YYYY", key=f"uscita-{mandati}")
        invia = st.button("Invia", type="primary", width="stretch")
    if invia and (testo.strip() or file or uscita):
        esito.empty()
        riquadro.empty()  # così sul telefono resta in vista solo Bonita che cammina
        bonita(cane, "Ci penso io, un momento...", cammina=True)
        inizio = time.monotonic()
        st.session_state.risposta = ricevi(testo, file, appartamento, oggi, uscita)
        time.sleep(max(0, SECONDI_DI_PASSEGGIATA - (time.monotonic() - inizio)))
        st.session_state.mandati = mandati + 1
        st.rerun()
