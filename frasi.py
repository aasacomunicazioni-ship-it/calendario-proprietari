"""Capisce arrivi e partenze scritti in tanti modi, con regole fisse: serve quando il bot non c'è."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from appartamenti import NUMERI

MESI = "gen feb mar apr mag giu lug ago set ott nov dic".split()
_MESE = ("(?:gen(?:naio)?|feb(?:braio)?|mar(?:zo)?|apr(?:ile)?|mag(?:gio)?|giu(?:gno)?|lug(?:lio)?|ago(?:sto)?|"
         "set(?:t(?:embre)?)?|ott(?:obre)?|nov(?:embre)?|dic(?:embre)?)\\b\\.?")
_PAROLE = {**NUMERI, "un": 1, "trenta": 30, "trentuno": 31,
           **{f"venti{n}": 20 + v for n, v in (("quattro", 4), ("cinque", 5), ("sei", 6), ("sette", 7), ("nove", 9))},
           "ventotto": 28}
_N = rf"(?<![\w/.,:])(\d{{1,2}}|{'|'.join(sorted(_PAROLE, key=len, reverse=True))})(?![\w/:]|[.,]\d)"
# "fax", "pacs" e simili: è così che la dettatura del telefono scrive "pax".
_PERSONE = r"(?:pax|fax|pacs|packs|pass|person[ae]|perone|pers\b|ospit[ei]|post[oi]|guests?|people)"
_DATA = re.compile(
    rf"(?<![\d/.])(?:(?P<g1>\d{{1,2}})\s*(?P<s>[/.-])\s*(?P<m1>\d{{1,2}})(?:\s*(?P=s)\s*(?P<a1>\d{{4}}|\d{{2}}))?(?![\d/])"
    rf"|(?P<g2>\d{{1,2}})\s*(?:di\s+)?(?P<m2>{_MESE})(?:\s*(?:del\s+)?(?P<a2>20\d\d))?"
    rf"|(?P<g3>\d{{1,2}})\s+(?P<m3>\d{{1,2}})\s+(?P<a3>20\d\d))(?!\d)")
_FRA = r"\s*(?:-|–|—|→|>|/|\be\b|\ba\b|\bal\b|\bfino\s+al?\b|\bsino\s+al?\b)\s*(?:il\s+)?"
_USCITA = re.compile(r"\bcheck[\s-]?out|\bpart(?:enz|e\b|ono\b|iamo\b|irann|irà)|\buscit|\besc(?:e|ono)\b|\bout\b|\bfino\s+al?\b")
_INGRESSO = re.compile(r"\barriv|\bentr|\bingress|\bcheck[\s-]?in\b|\bdal\b|\bnott")
_CANCELLATA = re.compile(r"\b(?:cancell|annull|disdett|disdic|elimin|togli)")


@dataclass
class Soggiorno:
    arrivo: date | None  # None: c'è solo il check-out
    partenza: date
    persone: int = 0
    cancellata: bool = False


def _numero(testo: str) -> int:
    return int(testo) if testo.isdigit() else _PAROLE[testo]


def prepara(testo: str, oggi: date) -> str:
    """Porta tutti i modi di scrivere date e numeri a pochi, facili da riconoscere."""
    t = testo.lower().replace("’", "'").replace("°", "").replace("\u200e", "")
    t = re.sub(r"\bprimo\b", "1", t)
    t = re.sub(r"\b(d?all?|l)'\s*", lambda m: {"l": ""}.get(m[1], m[1].rstrip("l") + "l "), t)
    for parola, giorni in (("dopodomani", 2), ("domani", 1), ("oggi", 0)):
        t = re.sub(rf"\b{parola}\b", f"{oggi + timedelta(days=giorni):%d/%m/%Y}", t)
    t = re.sub(r"\b(?:lun|mar|mer|gio|ven)(?:ted[iì]|coled[iì]|ed[iì]|ved[iì]|erd[iì])\b|\bsabato\b|\bdomenica\b", "", t)
    # i numeri a parole diventano cifre; "un" e "una" solo se contano persone
    t = re.sub(rf"\b({'|'.join(_PAROLE)})\b", lambda m: m[0] if m[0] in ("un", "uno", "una") else str(_PAROLE[m[0]]), t)
    # le date dettate: "1 barra 5 barra 2027"
    t = re.sub(r"(?<=\d)\s*(?:\bbarra\b|\bslash\b)\s*(?=\d)", "/", t)
    # l'ora e la data in testa ai messaggi di WhatsApp non sono un arrivo
    t = re.sub(r"(?m)^\s*\[?\d{1,2}/\d{1,2}/\d{2,4},?\s+\d{1,2}[:.]\d{2}(?:[:.]\d{2})?\]?\s*-?", " ", t)
    t = re.sub(r"\b\d{1,2}:\d{2}\b|\b(?:alle|ore|h)\s+\d{1,2}(?:[:.]\d{2})?\b", " ", t)
    t = "\n".join(_mese_nel_titolo(t.splitlines()))
    t = "\n".join(_elenco_di_uscite(r) for r in t.splitlines())
    # il mese detto una volta sola: "5-8 gennaio", "dal 5 al 8/1", "dal 5 gennaio al 8"
    fine = rf"\d{{1,2}}\s*(?:di\s+)?{_MESE}|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?(?![/\d])"
    t = re.sub(rf"(?<![\d/.\-])(\d{{1,2}})({_FRA})(?={fine})", _primo_giorno(t), t)
    t = re.sub(rf"(\d{{1,2}}\s*(?:di\s+)?({_MESE})|(?<![\d/])\d{{1,2}}/(\d{{1,2}}))(\s*(?:-|–|\bal\b|\bfino\s+al\b)\s*(?:il\s+)?)"
                  rf"(\d{{1,2}})\b(?!\s*(?:[/.:-]\s*\d|{_MESE}|{_PERSONE}|nott|adult|bambin))",
                  lambda m: f"{m[1]}{m[4]}{m[5]}/{m[3] or MESI.index(m[2][:3]) + 1}", t)
    return "\n".join(_giorno_da_solo(r) for r in t.splitlines())


_SOLO = rf"(\d{{1,2}})\b(?!\s*(?:[/.:-]\s*\d|(?:di\s+)?{_MESE}|{_PERSONE}|nott|adult|bambin))"


def _elenco_di_uscite(riga: str) -> str:
    """In "check-out il 5, 8 e 12 gennaio" ogni giorno prende il mese dell'ultimo."""
    if not _USCITA.search(riga) or _INGRESSO.search(riga):
        return riga
    prima = None
    while prima != riga:
        prima = riga
        for m in reversed(list(re.finditer(r"(?<![\d/.\-])(\d{1,2})(?=\s*(?:,\s*(?:e\s+)?|\be\s+)(?:il\s+)?(?=\d))", riga))):
            seguente = _DATA.search(riga, m.end())
            if seguente and re.fullmatch(r"\s*(?:,\s*(?:e\s+)?|e\s+)(?:il\s+)?", riga[m.end():seguente.start()]):
                giorno, mese, anno = _pezzi(seguente)
                if int(m[1]) > giorno:  # "il 30 e 2 gennaio"
                    mese, anno = (12, anno and anno - 1) if mese == 1 else (mese - 1, anno)
                riga = f"{riga[:m.end()]}/{mese}{f'/{anno}' if anno else ''}{riga[m.end():]}"
    return riga


def _solo_uscite(testo: str, oggi: date) -> bool:
    """Si parla solo di check-out: nessun arrivo, nessun "dal... al..." e la parola viene prima delle date."""
    date_ = _date(testo, oggi)
    if not date_ or _INGRESSO.search(testo):
        return False
    if any(re.fullmatch(r"\s*(?:-|–|—|→|>|/|al?|fino al?|sino al?)\s*(?:il\s+)?", testo[a[1]:b[0]])
           for a, b in zip(date_, date_[1:])):
        return False
    return bool(_USCITA.search(testo if len(date_) == 1 else testo[:date_[0][0]]))


def _mese_nel_titolo(righe: list[str]) -> list[str]:
    """"Gennaio: 2-5 2 pax, 7-9 3 pax": il mese scritto da solo vale per i giorni che seguono."""
    mese, scritte = 0, []
    for riga in righe:
        if m := re.search(rf"(?<!\d)(?<!\d\s)(?<!di\s)\b({_MESE})", riga):
            mese = MESI.index(m[1][:3]) + 1
        elif _DATA.search(riga) and re.search(_MESE, riga):
            mese = 0  # qui i mesi sono scritti accanto ai giorni
        if mese:
            riga = re.sub(rf"(?<![\d/.\-])(\d{{1,2}})\s*(?:-|–|\bal\b)\s*(\d{{1,2}})(?![\d/.\-]|\s*(?:di\s+)?{_MESE})",
                          lambda m: f"{m[1]}/{mese} al {m[2]}/{mese}" if int(m[1]) < int(m[2]) else m[0], riga)
        scritte.append(riga)
    return scritte


def _giorno_da_solo(riga: str) -> str:
    """"Arrivano il 5 e partono l'8 gennaio", oppure "arrivano il 5 gennaio e partono il 9"."""
    date_ = list(_DATA.finditer(riga))
    if len(date_) != 1:
        return riga
    giorno, mese, _ = _pezzi(date_[0])
    prima, dopo = riga[:date_[0].start()], riga[date_[0].end():]
    if m := re.search(rf"\b(?:arriv\w*|entr\w*|check[\s-]?in|dal)\s*:?\s*(?:il\s+|dal\s+)?{_SOLO}", prima):
        altro = mese if int(m[1]) < giorno else (mese + 10) % 12 + 1
        return f"{riga[:m.end(1)]}/{altro} {riga[m.end(1):]}"
    if m := re.search(rf"\b(?:part\w*|via|usc\w*|lasci\w*|check[\s-]?out|fino)\s*:?\s*(?:il\s+|al\s+)?{_SOLO}", dopo):
        altro = mese if int(m[1]) > giorno else mese % 12 + 1
        fine = date_[0].end() + m.end(1)
        return f"{riga[:fine]}/{altro} {riga[fine:]}"
    return riga


def _primo_giorno(testo: str):
    """Completa il primo giorno con il mese del secondo, o con quello prima se il giorno è più alto."""
    def cambia(m: re.Match) -> str:
        fine = _DATA.match(testo, m.end())
        if not fine:
            return m[0]
        giorno, mese, anno = _pezzi(fine)
        if int(m[1]) >= giorno:
            mese, anno = (12, anno and anno - 1) if mese == 1 else (mese - 1, anno)
        return f"{m[1]}/{mese}{f'/{anno}' if anno else ''} al "
    return cambia


def _pezzi(m: re.Match) -> tuple[int, int, int]:
    mese = m["m1"] or m["m3"]
    anno = int(m["a1"] or m["a2"] or m["a3"] or 0)
    return (int(m["g1"] or m["g2"] or m["g3"]), int(mese) if mese else MESI.index(m["m2"][:3]) + 1,
            anno + 2000 if 0 < anno < 100 else anno)


def cancella(testo: str) -> bool:
    return bool(_CANCELLATA.search(testo.lower()))


def ha_date(testo: str) -> bool:
    return bool(_DATA.search(testo))


def _date(riga: str, oggi: date) -> list[tuple[int, int, date, bool]]:
    """Inizio, fine, giorno e se l'anno era scritto. Senza anno vale la prossima volta."""
    trovate = []
    for m in _DATA.finditer(riga):
        giorno, mese, anno = _pezzi(m)
        try:
            quando = date(anno or oggi.year, mese, giorno)
            if not anno and quando < oggi - timedelta(days=60):
                quando = quando.replace(year=quando.year + 1)
        except ValueError:
            continue
        trovate.append((m.start(), m.end(), quando, bool(anno)))
    return trovate


def persone(testo: str) -> int:
    """Quante persone, da un pezzo di messaggio senza date. Zero se non è chiaro."""
    def conta(cosa: str) -> int:
        return sum(_numero(n) for n in re.findall(rf"{_N}\s*{cosa}", testo))
    piccoli = conta(r"(?:bambin|bimb|neonat|ragazz|figl|minor|infant)\w*")
    if "di cui" in testo or "compres" in testo or "inclus" in testo:
        piccoli = 0
    totale = conta(_PERSONE)
    if not totale and (m := re.search(rf"(?:{_PERSONE}|totale|numero)\s*(?:[:=]|sono)?\s*{_N}", testo)):
        totale = _numero(m[1])
    totale = totale or conta(r"(?:adult|grand)\w*") or (2 if re.search(r"\bcoppia\b", testo) else 0)
    if totale:
        return totale + piccoli if totale + piccoli <= 12 else 0
    if m := re.search(rf"\b(?:siamo|sono|saremo|saranno|vengono|in)\s+(?:in\s+)?{_N}", testo):
        return _numero(m[1]) if _numero(m[1]) <= 12 else 0
    soli = [_numero(n) for n in re.findall(_N, re.sub(rf"{_N}\s*(?:nott|euro|€)\w*", " ", testo))]
    return soli[0] if len(soli) == 1 and 0 < soli[0] <= 12 else 0


def leggi_frasi(testo: str, oggi: date) -> tuple[list[Soggiorno], bool]:
    """I soggiorni trovati e se è rimasto qualcosa di non chiaro."""
    righe = [r for r in prepara(testo, oggi).splitlines() if r.strip()]
    # Un arrivo e una partenza su due righe, e le persone su una riga a parte, vanno insieme.
    gruppi: list[tuple[str, int]] = []
    for riga in righe:
        quante = len(_date(riga, oggi))
        elenco = bool(gruppi) and quante == 1 and not _INGRESSO.search(riga) and _solo_uscite(gruppi[-1][0], oggi)
        if gruppi and (elenco or quante == 0 or gruppi[-1][1] == 0 or (gruppi[-1][1] == quante == 1
                                                          and not re.search(r"\bnott", gruppi[-1][0]))):
            gruppi[-1] = (f"{gruppi[-1][0]} \n {riga}", gruppi[-1][1] + quante)
        else:
            gruppi.append((riga, quante))
    trovati, dubbi = [], False
    for gruppo, _ in gruppi:
        letti, dubbio = _leggi_gruppo(gruppo, oggi)
        trovati += letti
        dubbi = dubbi or dubbio
    return trovati, dubbi


def _leggi_gruppo(testo: str, oggi: date) -> tuple[list[Soggiorno], bool]:
    date_, coppie, dubbi, i = _date(testo, oggi), [], False, 0
    if _solo_uscite(testo, oggi):
        coppie, i = [(inizio, fine, None, giorno) for inizio, fine, giorno, _ in date_], len(date_)
    while i < len(date_):
        inizio, fine, arrivo, _ = date_[i]
        dopo = testo[fine:date_[i + 1][0] if i + 1 < len(date_) else len(testo)]
        prima = testo[date_[i - 1][1] if i else 0:inizio]
        notti = re.search(rf"{_N}\s*nott[ie]", dopo) or (len(date_) == 1 and re.search(rf"{_N}\s*nott[ie]", prima))
        if notti:
            coppie.append((inizio, fine, arrivo, arrivo + timedelta(days=_numero(notti[1]))))
            i += 1
            continue
        if i + 1 == len(date_):
            dubbi = True
            break
        _, fine, partenza, con_anno = date_[i + 1]
        if partenza <= arrivo and re.search(r"part|check[\s-]?out|usc", prima):
            arrivo, partenza = partenza, arrivo
        elif partenza <= arrivo and not con_anno:
            partenza += timedelta(days=365)
        if arrivo < partenza:
            coppie.append((inizio, fine, arrivo, partenza))
        else:
            dubbi = True
        i += 2
    trovati = []
    for n, (inizio, fine, arrivo, partenza) in enumerate(coppie):
        prima = testo[coppie[n - 1][1] if n else 0:inizio]
        dentro = _DATA.sub(" ", testo[inizio:fine])
        dopo = testo[fine:coppie[n + 1][0] if n + 1 < len(coppie) else len(testo)]
        quante = persone(f"{dentro} {dopo}") or (persone(prima) if n == 0 or not trovati[-1].persone else 0)
        # "cancellata" si riferisce alla riga, o al pezzo prima se la riga ha più soggiorni
        dove = f"{prima} {dentro} {dopo}" if len(coppie) == 1 else f"{prima} {dentro}"
        trovati.append(Soggiorno(arrivo, partenza, quante, bool(_CANCELLATA.search(dove))))
    return trovati, dubbi
