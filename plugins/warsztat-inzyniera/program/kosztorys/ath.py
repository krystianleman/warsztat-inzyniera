"""Czytnik ATH (Athenasoft Norma): plik tekstowy i archiwum ZIP.

Formatu nie opisano publicznie; nie znaleziono też otwartego czytnika. Stan wiedzy (sieć, 2026-12-26):
POTWIERDZONE
 - pierwszy wiersz [KOSZTORYS ATHENASOFT], a w „v2.x” początek PK 03 04, czyli ZIP: filext.com/file-extension/ATH
 - lista formatów programu Norma Viewer ma pozycję „ATH 2 (XML)”: ath.pl/oprogramowanie/kosztorysowanie/norma-viewer
WYWNIOSKOWANE Z PRZYKŁADÓW (treść jawnych plików ATH z gov.pl i BIP, NORMA 4.03–5.15, widziana w wynikach wyszukiwarki, nie w całości)
 - [SEKCJA] i pod nią pole=wartość; sekcje i pola wypisane niżej; [ELEMENT 1] i [ELEMENT 2] to dział i poddział;
 - ob = ilość, bo równa się wynikowi wo (np. ob=153.819 i wo=153.819);
 - cj = cena jednostkowa z narzutami, kj = koszty jednostkowe bez narzutów, wn = kwoty narzutów na całą pozycję, bo
   cj = (ob · suma kj + suma wn) / ob, np. ob=50, kj=11.215 5.537 0, wn=366.75 139.7, cj=26.88. Zgadza się w 3 sprawdzonych pozycjach.
DOMYSŁ
 - wartości jednego pola rozdziela tabulator; kodowanie cp1250; [PRZEDMIAR], [RMS n] i [MNOŻNIKI RMS] należą do poprzedniej [POZYCJA];
 - układ wnętrza ZIP: nieznany, więc XML oddajemy element po elemencie bez nadawania znaczenia.
Pole lub sekcja spoza listy zostaje w `surowe` i trafia do raportu."""
import io
import re
import zipfile
import zlib
from decimal import Decimal
from xml.etree import ElementTree

from kosztorys.model import Kosztorys, liczba, zaokr
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, Obiekt
from rdzen.narzedzia import BladCzytnika

ZNACZNIK = b"[KOSZTORYS ATHENASOFT]"
BOM = b"\xef\xbb\xbf"
LIMIT_ZIP = 512 << 20
OBCE = (b"%PDF", b"PK\3\4", b"\xd0\xcf\x11\xe0", b"AC10")  # paczka dokumentów, a nie plik ATH

# sekcja -> (typ obiektu, {pole: nazwa w wyniku})
SEKCJE = {
    "KOSZTORYS ATHENASOFT": ("Nagłówek", {"co": "prawa autorskie", "wf": "wersja formatu", "pr": "program"}),
    "STRONA TYT": ("Strona tytułowa", {"na": "rodzaj opracowania", "nb": "nazwa budowy", "ni": "inwestor"}),
    "NARZUTY NORMA": ("Narzut", {"na": "nazwa"}),
    "ELEMENT": ("Dział", {"na": "nazwa", "id": "id", "nu": "numer"}),
    "POZYCJA": ("Pozycja", {"id": "id", "nu": "numer", "pd": "podstawa", "na": "opis", "jm": "jednostka miary", "ob": "ilość",
                            "cj": "cena jednostkowa", "kj": "koszty jednostkowe bez narzutów", "wn": "kwoty narzutów"}),
    "PRZEDMIAR": ("Przedmiar", {"wo": "wyliczenie"}),
    "RMS ZEST": ("Zasób", {"ty": "rodzaj", "na": "nazwa", "id": "id", "jm": "jednostka miary"}),
    "RMS": ("Nakład", {}),
    "MNOŻNIKI RMS": ("Mnożniki nakładów", {}),
}
NIEZNANA = "Sekcja nieznana"
PODRZEDNE = ("PRZEDMIAR", "RMS", "MNOŻNIKI RMS")


def _jest_ath(p):
    return p.removeprefix(BOM).lstrip(b" \t\r\n").startswith(ZNACZNIK)


def rozpoznaj(plik):
    """„ATH”, „ATH (ZIP)” albo None."""
    with open(plik, "rb") as f:
        p = f.read(8192)
    if _jest_ath(p):
        return "ATH"
    if not p.startswith(b"PK\3\4"):
        return None
    try:
        with zipfile.ZipFile(plik) as z:
            nazwy = [i for i in z.infolist() if not i.is_dir()]
            if {"[Content_Types].xml", "mimetype"} & {i.filename for i in nazwy}:
                return None  # Office i OpenDocument
            nasz = False
            for i in nazwy:
                with z.open(i) as f:
                    c = f.read(8192)
                if c.startswith(OBCE):
                    return None
                nasz = nasz or _jest_ath(c) or _xml(c) and b"athenasoft" in c.replace(b"\0", b"").lower()
            return "ATH (ZIP)" if nasz else None
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError, OSError, EOFError, zlib.error):
        return "ATH (ZIP)" if _jest_ath(_pierwszy(p)) else None


def _pierwszy(p):
    """Początek pierwszego pliku z archiwum bez spisu treści (urwanego)."""
    metoda, n, d = (int.from_bytes(p[i:i + 2], "little") for i in (8, 26, 28))
    tresc, wy, r = p[30 + n + d:], b"", zlib.decompressobj(-15)
    if metoda != 8:
        return tresc
    try:
        for i in range(0, len(tresc), 64):  # małymi porcjami: liczy się to, co jest przed uszkodzeniem
            wy += r.decompress(tresc[i:i + 64], 4096)
    except zlib.error:
        pass
    return wy


def _xml(p):
    return p.replace(b"\0", b"").lstrip(b"\xef\xbb\xbf\xff\xfe \t\r\n").startswith(b"<")


def czytaj(plik, format, kodowanie=None):
    """Zwraca (zbiór, spis do bilansu, powód niepełności)."""
    z = Kosztorys("Warsztat ATH", "1")
    z.zglos("niepewny", "format ATH nie ma publicznego opisu; znaczenie pól ustalono z jawnych przykładów. Porównaj wynik z wydrukiem z programu Norma", typ="FORMAT")
    if format == "ATH":
        dane = plik.read_bytes()
        niepelny = _tekst(z, dane, kodowanie)
        spis = {"sekcje": _spis_sekcji(dane), "pola": (_spis_pol(dane), z.ile_pol)}
    else:
        spis, niepelny = _archiwum(z, plik, kodowanie)
    if not z.pozycje:
        z.zglos("niepewny", "nie znaleziono żadnej pozycji kosztorysu", typ="PLIK")
    waluty = {m for o in z.obiekty for w in o.surowe or [] for m in re.findall(r"(?:^|[\t =])(PLN|EUR|USD)(?=$|[\t ])", str(w))}
    if len(waluty) == 1:
        z.jednostki = {"nazwa": waluty.pop(), "źródło": "symbol waluty w polach o nieustalonym znaczeniu"}
    else:
        z.jednostki = {"nazwa": None}
        z.zglos("niepewny", "w pliku nie znaleziono waluty" if not waluty else "w pliku są różne waluty: " + ", ".join(sorted(waluty)), typ="JEDNOSTKI")
    return z, spis, niepelny


# --- spis niezależny: surowe bajty, bez dekodowania i bez podziału na wiersze ---
def _spis_sekcji(d):
    return len(re.findall(rb"(?:^|[\r\n])[ \t]*\[[^\]\r\n]+\][ \t]*(?=[\r\n]|$)", d.removeprefix(BOM)))


def _spis_pol(d):
    return len(re.findall(rb"(?:^|[\r\n])[ \t]*[A-Za-z_][A-Za-z_0-9]{0,15}=", d.removeprefix(BOM)))


def _dekoduj(z, d, kodowanie, skad):
    if kodowanie:
        try:
            t = d.removeprefix(BOM).decode(kodowanie)
        except LookupError as e:
            raise BladCzytnika(f"nieznane kodowanie: {kodowanie}") from e
        except UnicodeDecodeError as e:
            raise BladCzytnika(f"tekstu w pliku nie da się odczytać w kodowaniu {kodowanie}: {e.reason}") from e
        z.zglos("ostrzeżenie", f"teksty odczytano w kodowaniu wskazanym przez użytkownika: {kodowanie}", typ="KODOWANIE", uchwyt=skad)
        return t
    if d.isascii():
        return d.decode("ascii")
    try:
        t = d.decode("utf-8-sig")
        if not d.startswith(BOM):
            z.zglos("niepewny", "plik nie podaje kodowania; teksty odczytano jako UTF-8, bo tylko tak bajty są poprawne", typ="KODOWANIE", uchwyt=skad)
        return t
    except UnicodeDecodeError:
        z.zglos("niepewny", "plik nie podaje kodowania, przyjęto cp1250; polskie znaki mogą być błędne. Sprawdź je i w razie potrzeby "
                "odczytaj plik z opcją --kodowanie (np. cp852, utf-8)", typ="KODOWANIE", uchwyt=skad)
        return d.decode("cp1250", "replace")


def _tekst(z, dane, kodowanie, skad=""):
    """Dopisuje obiekty z jednego pliku tekstowego ATH; zwraca powód niepełności."""
    tekst = _dekoduj(z, dane, kodowanie, skad)
    adres = f"{skad}!w. " if skad else "w. "
    sekcje, niepelny = [], ""
    if tekst.endswith("\x1a"):
        tekst = tekst.rstrip("\x1a")
        z.zglos("informacja", "plik kończy się znakiem końca pliku z systemu DOS (0x1A)", typ="PLIK", uchwyt=skad)
    wiersze = re.split(r"\r\n|\r|\n", tekst)
    for nr, w in enumerate(wiersze, 1):
        c = w.strip(" \t")
        if not c:
            continue
        if c.startswith("[") and c.endswith("]") and len(c) > 2:
            sekcje.append((nr, c[1:-1], []))
        elif not sekcje:
            z.zglos("niepewny", "wiersz przed pierwszą sekcją: " + c[:200], typ="PLIK", uchwyt=adres + str(nr))
        else:
            sekcje[-1][2].append((nr, w))
        if "\0" in w:
            niepelny = "uszkodzony, zawiera puste bajty"
            z.zglos("nieodczytany", "wiersz zawiera puste bajty, plik jest uszkodzony", typ="PLIK", uchwyt=adres + str(nr))
    if wiersze[-1].strip():
        ost = wiersze[-1].strip()
        if not (ost.startswith("[") and ost.endswith("]") or "=" in ost):
            niepelny = niepelny or "urwany w środku wiersza"
            z.zglos("nieodczytany", "plik jest urwany w środku ostatniego wiersza: " + ost[:200], typ="PLIK", uchwyt=adres + str(len(wiersze)))
        else:
            z.zglos("niepewny", "ostatni wiersz nie ma końca wiersza: plik może być urwany", typ="PLIK", uchwyt=adres + str(len(wiersze)))
    z.zglos("informacja", "nie jest znany znacznik końca ATH, więc urwania dokładnie na końcu wiersza nie da się wykryć", typ="PLIK", uchwyt=skad)

    dzialy, poz = [], None  # otwarte działy: (poziom, dział)
    for nr, nazwa, pola in sekcje:
        m = re.fullmatch(r"(.*?)(?:\s+(\d+))?", nazwa)
        rodzaj, numer = m[1], int(m[2]) if m[2] else None
        typ, znane = SEKCJE.get(rodzaj, (NIEZNANA, {}))
        if rodzaj == "ELEMENT":
            while dzialy and dzialy[-1][0] >= (numer or 1):
                dzialy.pop()
        ob = Obiekt(adres + str(nr), typ, rodzaj, dzialy[-1][1]["miejsce"] if dzialy else "", rodzic=dzialy[-1][1]["uchwyt"] if dzialy else "")
        z.obiekty.append(ob)
        if numer is not None:
            ob.wlasciwosci["numer sekcji"] = numer
        w = _pola(z, ob, pola, znane)
        if typ == NIEZNANA:
            z.uwaga(ob, NIEODCZYTANY, "nieodczytany", f"sekcja [{rodzaj}] nie jest rozpoznawana; jej treść jest w polu „surowe”", True)
        for p, naz in znane.items():
            if p in w and p != "wo":
                ob.wlasciwosci[naz] = w[p][0] if len(w[p]) == 1 else w[p]
        if any("\ufffd" in x for _, x in pola):
            z.uwaga(ob, NIEPEWNY, "niepewny", "tekst zawiera bajty spoza przyjętego kodowania; część znaków jest błędna")
        ob.tekst = _zlacz(w.get("na")) or None
        if rodzaj == "ELEMENT":
            nr_d = _zlacz(w.get("nu"))
            if not ob.tekst:
                z.uwaga(ob, NIEPEWNY, "niepewny", "dział nie ma nazwy")
            miejsce = " / ".join(x for x in (ob.miejsce, f"{nr_d} {ob.tekst or ''}".strip()) if x)
            d = {"uchwyt": ob.uchwyt, "nr": nr_d, "nazwa": ob.tekst or "", "poziom": numer, "miejsce": miejsce, "wartosc": None, "wartosc_wyliczona": None}
            z.dzialy.append(d)
            dzialy.append((numer or 1, d))
            poz = None
        elif rodzaj == "POZYCJA":
            poz = (ob, _pozycja(z, ob, w))
        elif rodzaj in PODRZEDNE:
            if poz is None:
                z.uwaga(ob, NIEPEWNY, "niepewny", "sekcja nie ma przed sobą pozycji, do której mogłaby należeć")
            else:
                ob.rodzic = poz[0].uchwyt
                if rodzaj == "PRZEDMIAR":
                    _przedmiar(z, ob, *poz, pola)
        else:
            poz = None  # inna sekcja kończy pozycję
    return niepelny


def _zlacz(w):
    return " ".join(x.strip() for x in w or [] if x.strip())


def _pola(z, ob, wiersze, znane):
    """{pole: [wartości]} dla znanych pól; reszta trafia do surowe i raportu."""
    w = {}
    for nr, t in wiersze:
        m = re.match(r"[ \t]*([A-Za-z_][A-Za-z_0-9]{0,15})=(.*)", t, re.S)
        z.ile_pol = z.ile_pol + bool(m)
        if m and m[1] in znane:
            if m[1] not in w:
                w[m[1]] = m[2].rstrip("\t ").split("\t")
                continue
            if m[1] == "wo":
                continue
            z.uwaga(ob, NIEPEWNY, "niepewny", f"pole {m[1]} występuje w sekcji więcej niż raz; użyto pierwszego, dalsze są w polu „surowe”")
        elif ob.typ != NIEZNANA:
            z.uwaga(ob, CZESCIOWY, "częściowy", f"pole {m[1]} ma nieustalone znaczenie; wartość jest w polu „surowe”" if m
                    else "wiersz bez nazwy pola (może ciąg dalszy poprzedniego); treść jest w polu „surowe”", True)
        ob.surowe = (ob.surowe or []) + [t]
    return w


def _pozycja(z, ob, w):
    p = z.pozycja(ob, lp=_zlacz(w.get("nu")), podstawa=_zlacz(w.get("pd")), opis=ob.tekst or "", jm=(w.get("jm") or [""])[0].strip())
    for pole, klucz, nazwa in (("ob", "ilosc", "ilości"), ("cj", "cena", "ceny jednostkowej")):
        if _zlacz(w.get(pole)):
            p[klucz] = liczba(w[pole][0]) if len(w[pole]) == 1 else None
            if p[klucz] is None:
                z.uwaga(ob, CZESCIOWY, "częściowy", f"{nazwa} nie da się odczytać jako liczby: {_zlacz(w[pole])}")
        elif pole == "ob":
            z.uwaga(ob, CZESCIOWY, "częściowy", "pozycja nie ma ilości (pole ob)")
    if not p["jm"]:
        z.uwaga(ob, NIEPEWNY, "niepewny", "pozycja nie ma jednostki miary")
    if not p["lp"]:
        z.uwaga(ob, NIEPEWNY, "niepewny", "pozycja nie ma numeru", True)
    if not p["opis"]:
        z.uwaga(ob, NIEPEWNY, "niepewny", "pozycja nie ma opisu")
    if not p["cena"]:
        if p["cena"] is not None or not _zlacz(w.get("cj")):
            z.grupa("ostrzeżenie", "pozycja niewyceniona: cena jednostkowa równa 0 albo jej brak", ob)
        return p
    il, kj, wn = p["ilosc"], [liczba(x) for x in w.get("kj", [])], [liczba(x) for x in w.get("wn", [])]
    if not (il and kj and wn) or None in kj + wn:
        z.uwaga(ob, NIEPEWNY, "niepewny", "ceny jednostkowej nie dało się sprawdzić ze składników (pola kj i wn), więc wartości pozycji nie policzono", True)
        return p
    wyl = (il * sum(kj) + sum(wn)) / il
    luz = Decimal("0.005") + Decimal("0.0005") * len(kj) + Decimal("0.005") * len(wn) / abs(il)  # zaokrąglenia zapisu w pliku
    if abs(wyl - p["cena"]) > luz:
        z.uwaga(ob, NIEPEWNY, "różnica", f"cena jednostkowa {p['cena']} nie wynika ze składników w pliku ({zaokr(wyl)}); wartości pozycji nie policzono")
    else:
        p["wartosc_wyliczona"] = zaokr(il * p["cena"])
        z.grupa("ostrzeżenie", "w pliku nie znaleziono wartości pozycji; podana jest policzona: ilość × cena jednostkowa, zaokrąglona do 0,01", ob)
    return p


def _przedmiar(z, ob, poz, p, wiersze):
    """Wiersze wo: wynik, liczba o nieustalonym znaczeniu, wyrażenie. Kontrola: suma wyników = ilość pozycji."""
    wo = [m[1].rstrip("\t ").split("\t") for _, t in wiersze if (m := re.match(r"[ \t]*wo=(.*)", t, re.S))]
    ob.wlasciwosci["wyliczenia"] = wo
    ob.tekst = "; ".join(_zlacz(x[2:]) for x in wo if len(x) > 2) or None
    if not wo:
        z.uwaga(ob, NIEPEWNY, "niepewny", "przedmiar nie ma żadnego wyliczenia (pole wo)", True)
    if any(len(x) > 1 and x[1].strip() and liczba(x[1]) != 1 for x in wo):
        z.uwaga(ob, NIEPEWNY, "niepewny", "druga liczba wyliczenia przedmiaru jest inna niż 1; jej znaczenie (może krotność) nie jest ustalone i nie użyto jej w rachunku", True)
    wyniki = [liczba(x[0]) for x in wo if _zlacz(x)]
    if None in wyniki:
        z.uwaga(ob, CZESCIOWY, "częściowy", "wyniku wyliczenia przedmiaru nie da się odczytać jako liczby")
    elif wyniki and p["ilosc"] is not None:
        def pol(d):  # połowa ostatniego zapisanego miejsca, najwyżej 0,005
            return Decimal(5).scaleb(min(-3, d.as_tuple().exponent - 1))
        if abs(sum(wyniki) - p["ilosc"]) > sum(map(pol, wyniki)) + pol(p["ilosc"]):
            z.uwaga(ob, NIEPEWNY, "różnica", f"suma wyliczeń przedmiaru {sum(wyniki)} różni się od ilości pozycji {p['ilosc']} ({poz.uchwyt})")


# --- ZIP ---
def _archiwum(z, plik, kodowanie):
    surowy = plik.read_bytes()
    k = surowy.rfind(b"PK\5\6")
    w_zip = int.from_bytes(surowy[k + 10:k + 12], "little") if k >= 0 else None  # liczba plików ze stopki archiwum
    sekcji = pol = elementow = 0
    niepelny = ""
    try:
        with zipfile.ZipFile(io.BytesIO(surowy)) as a:
            if sum(i.file_size for i in a.infolist()) > LIMIT_ZIP:
                raise BladCzytnika("archiwum po rozpakowaniu ma ponad 512 MB")
            tresci = [(i, b"" if i.is_dir() else a.read(i)) for i in a.infolist()]
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError, OSError, EOFError, zlib.error) as e:
        raise BladCzytnika(f"archiwum ATH jest urwane, uszkodzone albo zaszyfrowane: {e}") from e
    for i, d in tresci:
        ob = Obiekt(i.filename, "Plik w archiwum", "", "", wlasciwosci={"rozmiar": len(d)})
        z.obiekty.append(ob)
        if _jest_ath(d):
            niepelny = _tekst(z, d, kodowanie, i.filename) or niepelny
            sekcji, pol = sekcji + _spis_sekcji(d), pol + _spis_pol(d)
        elif _xml(d):
            n, blad = _elementy(z, ob, d)
            elementow, niepelny = elementow + n, blad or niepelny
        elif not i.is_dir():
            z.uwaga(ob, NIEODCZYTANY, "nieodczytany", f"nieznana zawartość pliku w archiwum ({len(d)} bajtów)")
    ile = {t: sum(o.typ == t for o in z.obiekty) for t in ("Plik w archiwum", "Element XML")}
    return {"pliki w archiwum": (w_zip, ile["Plik w archiwum"]) if w_zip is not None else None, "sekcje": (sekcji, len(z.obiekty) - sum(ile.values())),
            "pola": (pol, z.ile_pol), "elementy XML": (elementow, ile["Element XML"])}, niepelny


def _elementy(z, plik_ob, d):
    """Każdy element XML jako obiekt; znaczenia nie nadajemy. Zwraca (liczba elementów w surowym tekście, powód niepełności)."""
    kod = "utf-16" if d[:2] in (b"\xff\xfe", b"\xfe\xff") else "latin-1"  # znaczniki są w ASCII
    czysty = re.sub(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>", "", d.decode(kod, "replace"), flags=re.S)
    w_zrodle, stos, n = len(re.findall(r"<[^\s!?/<>]", czysty)), [plik_ob.uchwyt], 0
    if "<!DOCTYPE" in czysty:
        z.uwaga(plik_ob, NIEODCZYTANY, "nieodczytany", "plik XML ma własne definicje (DOCTYPE); ze względów bezpieczeństwa nie jest czytany")
        return 0, ""
    z.uwaga(plik_ob, NIEPEWNY, "niepewny", "układ XML w archiwum ATH nie jest opisany: elementy odczytano bez nadawania im znaczenia, pozycji i sum nie wydzielono")
    try:
        for zd, e in ElementTree.iterparse(io.BytesIO(d), ("start", "end")):
            if zd == "start":
                n += 1
                stos.append(ob := Obiekt(f"{plik_ob.uchwyt}#{n}", "Element XML", e.tag, "/".join(x.warstwa for x in stos[1:]),
                                         wlasciwosci=dict(e.attrib), rodzic=getattr(stos[-1], "uchwyt", stos[-1])))
                z.obiekty.append(ob)
                z.uwaga(ob, CZESCIOWY, "częściowy", "element XML o nieustalonym znaczeniu; tekst i atrybuty zachowano bez zmian", True)
            else:
                ob = stos.pop()
                ob.tekst = e.text if e.text and e.text.strip() else None
                reszta = [x.tail for x in e if x.tail and x.tail.strip()]
                ob.surowe = reszta or None
                del e[:]
    except ElementTree.ParseError as e:
        z.zglos("nieodczytany", f"plik XML jest urwany albo uszkodzony: {e}", plik_ob)
        return w_zrodle, "urwany lub uszkodzony XML w archiwum"
    return w_zrodle, ""
