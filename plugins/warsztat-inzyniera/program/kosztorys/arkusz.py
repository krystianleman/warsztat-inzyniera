"""Kosztorys lub przedmiar w XLSX: kolumny po nagłówkach, każdy niepusty wiersz to obiekt."""
import datetime
import re
import warnings
import zipfile
from xml.etree import ElementTree

import openpyxl

from kosztorys.model import Kosztorys, liczba, zaokr
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, STRUKTURA, Obiekt
from rdzen.narzedzia import BladCzytnika

NAZWY = {"lp": "lp.", "podstawa": "podstawa", "opis": "opis", "jm": "j.m.", "ilosc": "ilość", "cena": "cena jednostkowa",
         "wartosc": "wartość", "poszcz": "wyliczenie częściowe"}
_JEDN = r"(jedn|jednostk\w*|j)\.?"
WZORY = {k: re.compile(w) for k, w in {
    "lp": r"l\.? ?p|(nr|numer)( poz(ycji)?)?|poz(ycja)?",
    "podstawa": r"podst(awa)?( (wyceny|nakładów|nakładu|kalkulacji|ustalenia.*|normatywna))?",
    "opis": r"(opis|nazwa|wyszczególnienie|rodzaj)( (robót|robot|pozycji|roboty))?( i .+)?",
    "jm": r"j\.? ?m|jedn(\.|ostka)?( ?(miary|obmiaru|przedmiaru|przedm\.?|obm\.?|m))?",
    "ilosc": r"ilość( (jednostek|robót|j\.? ?m\.?))?|obmiar|przedmiar|liczba jednostek",
    "cena": rf"cena( {_JEDN})?( (netto|brutto))?|c\.? ?j",
    "wartosc": r"(wartość|kwota)( (robót|pozycji|całkowita|ogółem))?( (netto|brutto))?",
    "poszcz": r"poszcz(\.|ególne)?", "razem": r"razem"}.items()}
KATALOG = re.compile(r"\b(KNR|KNNR|KSNR|KNP|NNRNKB|TZKNBK|KNCK|ZKNR|KNK)\b")
PODSTAWA = re.compile(KATALOG.pattern + r"|(?i:\bkalk|\banaliza|\bwycena)")
TYTUL = re.compile(r"(?i)^(\w+ )?(kosztorys|przedmiar)\b")
INNY_TYTUL = re.compile(r"(?i)\b(faktura|paragon|proforma|WZ|zestawienie|RMS)\b|^(dotyczy|wg|według|do)\b.*\b(kosztorys|przedmiar)")
TYTUL_ZESTAWIENIA = re.compile(r"(?i)^[\W\d]*(zestawienie|wykaz|tabela|RMS)\b")  # tabela pod kosztorysem, np. materiały
WALUTA = re.compile(r"(?i)(?<![a-ząćęłńóśźż])(zł|PLN|EUR|€|USD|\$|GBP|£|CHF|CZK)(?![a-ząćęłńóśźż])")
MNOZNIK = re.compile(r"(?i)(?<!\d)(?<!\d )\b(tys|mln|mld)\b|/ ?\d+")  # „tys. zł”, „zł/100 m2”
STRONA = re.compile(r"(?i)^(suma|razem|ogółem|łącznie)\W+(na |ze? )?stron(y|ie|a)?\W*(nr )?\d*$|\bprzeniesieni\w*")
CPV = re.compile(r"(CPV:? ?)?\d{8}(-\d)?")
TYSIACE = re.compile(r"[+-]?\d{1,3}[.,]\d{3}")  # „1.500”: 1,5 albo 1500
SUMA = re.compile(r"(?i)^(razem|suma|ogółem|łącznie|podsumowanie|wartość (kosztorysu|robót|ogółem|całkowita|netto|działu|elementu))\b")
OGOLNA = re.compile(r"(?i)\b(ogółem|kosztorys\w*|całkowit\w*|przedmiar\w*|łącznie)\b")
NARZUT = re.compile(r"(?i)\b(vat|brutto|podat\w+|narzut\w*|koszty (pośrednie|zakupu|ogólne)|kp|zysk)\b")
DZIAL = re.compile(r"(?i)^(dział|element|rozdział|branża|etap)\b\W*(\d+(?:\.\d+)*)?")
NUMER = re.compile(r"(\d+(?:\.\d+)*|[IVXLC]+|[A-Z])\.?")


def _styl(nr, stos):
    """Rodzaj numeracji działu. „C” po „B” to litera, a nie liczba rzymska."""
    if not nr or nr[0].isdigit():
        return "cyfry" if nr else ""
    if len(nr) == 1 and any(d["styl"] == "litery" and ord(d["nr"]) == ord(nr) - 1 for d in stos):
        return "litery"
    return "rzymskie" if re.fullmatch("[IVXLC]+", nr) else "litery"


def tekst(v):
    """Napis z komórki; liczba całkowita bez „.0”."""
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        v = int(v)
    return re.sub(r"\s+", " ", str(v)).strip()


def _naglowek(v):
    t = re.sub(r"\[.*?\]|\(.*?\)", " ", tekst(v).lower())
    t = re.sub(r"\b(w )?(zł|pln|eur)\b", " ", t).replace("ilosc", "ilość").replace("wartosc", "wartość")
    return re.sub(r"\s+", " ", t).strip(" .:;,*")


def kolumny(wiersz):
    """{kolumna: wartość} -> {rodzaj: [kolumny]} albo None, gdy to nie jest nagłówek tabeli kosztorysu."""
    k = {}
    for c, v in wiersz.items():
        t = _naglowek(v) if isinstance(v, str) and len(v) < 120 else ""
        for r, w in WZORY.items():
            if t and w.fullmatch(t):
                k.setdefault(r, []).append(c)
                break
    # Wydruk przedmiaru „Poszcz. | Razem”: Razem to ilość. W tabeli z ceną Razem to wartość.
    if "razem" in k:
        cel = "ilosc" if "poszcz" in k and "ilosc" not in k else "wartosc" if "cena" in k and "wartosc" not in k else None
        if cel:
            k[cel] = k.pop("razem")
    return k if {"opis", "jm", "ilosc"} <= k.keys() else None


def _to_kosztorys(nazwa, wiersze, start):
    """Sama tabela „opis, j.m., ilość” to także faktura lub zamówienie, więc potrzebny jest tytuł albo katalog nakładów."""
    k, przed = kolumny(wiersze[start][1]), [tekst(v) for _, w in wiersze[:start] for v in w.values()] + [nazwa]
    for _, w in wiersze[start + 1:]:
        if any(PODSTAWA.search(tekst(w.get(c))) for c in k.get("podstawa", ())) or any(isinstance(v, str) and KATALOG.search(v) for v in w.values()):
            return True
    if any(INNY_TYTUL.search(t) for t in przed):
        return False
    return any(TYTUL.match(c.strip()) for t in przed for c in re.split(r"[-–:]", t))


def _start(nazwa, wiersze):
    """Numer wiersza z nagłówkiem na liście albo None."""
    i = next((i for i, (_, w) in enumerate(wiersze) if kolumny(w)), None)
    return i if i is not None and _to_kosztorys(nazwa, wiersze, i) else None


def rozpoznaj(plik):
    with open(plik, "rb") as f:
        if f.read(4) != b"PK\3\4":
            return None
    try:
        with zipfile.ZipFile(plik) as z:
            if "xl/workbook.xml" not in z.namelist():
                return None
        with warnings.catch_warnings(), open(plik, "rb") as f:  # uchwyt: openpyxl odrzuca inne rozszerzenia
            warnings.simplefilter("ignore")
            ks = openpyxl.load_workbook(f, read_only=True, data_only=True)
            for a in ks.worksheets:
                a.reset_dimensions()  # zapisany w pliku wymiar arkusza bywa błędny i ucina odczyt
                w = [(i, {n: v for n, v in enumerate(r) if v is not None}) for i, r in enumerate(a.iter_rows(max_row=2000, values_only=True), 1)]
                if _start(a.title, w) is not None:
                    return "XLSX"
    except Exception:  # uszkodzony arkusz: nie wiadomo, czy to kosztorys
        return None
    return None


def _spis(plik):
    """Niepuste wiersze i komórki policzone wprost z XML arkuszy, bez openpyxl."""
    wierszy = komorek = 0
    with zipfile.ZipFile(plik) as z:
        czesci = [n for n in z.namelist() if re.fullmatch(r"xl/worksheets/[^/]+\.xml", n)]
        rysunki = any(re.match(r"xl/(drawings/drawing|media/|embeddings/)", n) for n in z.namelist())
        for n in czesci:
            with z.open(n) as f:
                for _, e in ElementTree.iterparse(f):
                    if e.tag.endswith("}row"):
                        ile = sum(any(x.tag.endswith("}f") or x.tag.endswith(("}v", "}t")) and x.text for x in c.iter()) for c in e)
                        komorek, wierszy = komorek + ile, wierszy + bool(ile)
                        e.clear()
    return (wierszy, komorek, rysunki) if czesci else (None, None, rysunki)


def czytaj(plik):
    """Zwraca (zbiór, spis do bilansu)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wzory, wart = openpyxl.load_workbook(plik), openpyxl.load_workbook(plik, data_only=True)
        wierszy, komorek, rysunki = _spis(plik)
    except Exception as e:
        raise BladCzytnika(f"nie udało się odczytać skoroszytu: {type(e).__name__}: {e}") from e
    z = Kosztorys("openpyxl", openpyxl.__version__)
    waluty, przeczytane = set(), 0
    for a in wzory.worksheets:
        przeczytane += _Arkusz(z, a, wart[a.title], waluty, _pod_scaleniem(plik, a)).czytaj()
    for a in wzory.chartsheets:
        ob = Obiekt(a.title, "Arkusz z wykresem", a.title, "")
        z.obiekty.append(ob)
        z.uwaga(ob, NIEODCZYTANY, "nieodczytany", "arkusza z wykresem program nie czyta")
    if rysunki:
        z.zglos("ostrzeżenie", "skoroszyt zawiera rysunki, wykresy lub obiekty osadzone; ich treści nie odczytano", typ="PLIK")
    if len(waluty) == 1:
        z.jednostki = {"nazwa": waluty.pop(), "źródło": "nagłówki i formaty komórek"}
    else:
        z.jednostki = {"nazwa": None}
        z.zglos("niepewny", "w różnych miejscach są różne waluty: " + ", ".join(sorted(waluty)) if waluty else "plik nie podaje waluty (sprawdzono wiersze nad tabelą, nagłówki i formaty komórek)", typ="JEDNOSTKI")
    if not z.pozycje:
        z.zglos("niepewny", "nie znaleziono żadnej pozycji kosztorysu", typ="PLIK")
    n = sum(o.typ != "Arkusz z wykresem" for o in z.obiekty)
    return z, {"wiersze": (wierszy, n), "komórki": (komorek, przeczytane)} if wierszy is not None else {"wiersze": None}


def _pod_scaleniem(plik, a):
    """{wiersz: {adres: wartość}} z komórek przykrytych scaleniem; openpyxl w zwykłym trybie je usuwa."""
    if not a.merged_cells.ranges:
        return {}
    przykryte = {}
    for s in a.merged_cells.ranges:
        for r in range(s.min_row, s.max_row + 1):
            przykryte.setdefault(r, []).append((s.min_col, s.max_col, r == s.min_row))
    ks, wy = openpyxl.load_workbook(plik, read_only=True), {}
    try:
        ks[a.title].reset_dimensions()
        for w in ks[a.title].iter_rows():
            for k in w:
                if k.value is not None and any(p <= k.column <= o and not (gora and k.column == p) for p, o, gora in przykryte.get(k.row, ())):
                    wy.setdefault(k.row, {})[k.coordinate] = k.value
    finally:
        ks.close()
    return wy


class _Arkusz:
    def __init__(self, z, a, wart, waluty, pod_scaleniem):
        self.z, self.a, self.wart, self.waluty, self.pod_scaleniem = z, a, wart, waluty, pod_scaleniem
        self.obca, self.przed = False, []             # tabela inna niż kosztorys; teksty od ostatniej pozycji lub sumy
        self.po_sumie = False                         # wiersz sumy zamknął dział, a nowego jeszcze nie ma
        self.kol, self.nag, self.obiekty = {}, {}, {}
        self.stos, self.sumy, self.poz = [], [], []   # otwarte działy; wiersze sum; pozycje arkusza
        self.dzialy = []                              # (dział, jego pozycje razem z poddziałami)
        self.wyliczenia = {}                          # adres pozycji -> wyniki wierszy wyliczenia

    def czytaj(self):
        z, a = self.z, self.a
        po_wierszu, uwagi = {n: {} for n in self.pod_scaleniem}, {}
        for (n, _), c in sorted(a._cells.items()):  # iter_rows tworzy komórki aż do ostatniego wiersza arkusza
            if c.value is not None:
                po_wierszu.setdefault(n, {})[c.column_letter] = c
            if c.comment:
                uwagi.setdefault(n, {})[c.coordinate] = c.comment.text
        for n in uwagi.keys() - po_wierszu.keys():
            for adres, t in uwagi[n].items():
                z.zglos("ostrzeżenie", "komentarz w pustym wierszu: " + t[:500], typ="KOMENTARZ", uchwyt=f"{a.title}!{adres}", warstwa=a.title)
        wiersze = sorted(po_wierszu.items())
        if not wiersze:
            z.zglos("informacja", "arkusz jest pusty", typ="ARKUSZ", warstwa=a.title)
            return 0
        if a.sheet_state != "visible":
            z.zglos("ostrzeżenie", "arkusz jest ukryty w skoroszycie", typ="ARKUSZ", warstwa=a.title)
        ukryte = {c for d in a.column_dimensions.values() if d.hidden for c in range(d.min or 0, (d.max or 0) + 1)}  # wpis obejmuje zakres kolumn
        start = _start(a.title, [(n, {c: k.value for c, k in w.items()}) for n, w in wiersze])
        for i, (n, w) in enumerate(wiersze):
            ob = Obiekt(f"{a.title}!{n}", "", a.title, "", ukryty=a.sheet_state != "visible" or a.row_dimensions[n].hidden)
            z.obiekty.append(ob)
            v = self.wartosci(ob, n, w)
            ob.wlasciwosci.update({"komentarz " + adres: t for adres, t in uwagi.get(n, {}).items()})
            ob.tekst = " | ".join(x for x in map(tekst, v.values()) if x) or None
            if start is None:
                ob.typ = "Wiersz poza kosztorysem"
                z.uwaga(ob, NIEODCZYTANY, "nieodczytany", "w arkuszu nie ma tabeli kosztorysu ani przedmiaru; treść wiersza zachowano, ale nie nadano jej znaczenia", True)
            elif i < start:
                ob.typ = "Nagłówek arkusza"
                self.waluta(ob.tekst)
                if ob.tekst and (m := MNOZNIK.search(ob.tekst)) and m[1]:
                    z.uwaga(ob, NIEPEWNY, "niepewny", f"wiersz nad tabelą podaje mnożnik „{m[0]}”; kwoty podano tak, jak w pliku, bez przeliczenia")
            else:
                self.wiersz(ob, w, v)
                if ob.ukryty and a.sheet_state == "visible" and ob.status != STRUKTURA:
                    z.grupa("ostrzeżenie", "wiersz jest ukryty w arkuszu, a jest liczony razem z widocznymi", ob)
            if n in self.pod_scaleniem:
                ob.wlasciwosci["wartości pod scaleniem"] = p = {k: x if isinstance(x, (str, int, float)) else str(x) for k, x in self.pod_scaleniem[n].items()}
                z.uwaga(ob, NIEPEWNY, "niepewny", "komórki przykryte scaleniem mają wartości niewidoczne w Excelu: " + ", ".join(f"{k} = {tekst(x)[:80]}" for k, x in p.items()))
            if any(k.data_type == "e" for k in w.values()) or any(isinstance(x, str) and re.fullmatch(r"#[A-Z/0!?]+", x) for x in v.values()):
                z.uwaga(ob, CZESCIOWY, "częściowy", "komórka zawiera błąd Excela: " + ", ".join(sorted({x for x in v.values() if isinstance(x, str) and x.startswith("#")})))
            if n_u := [self.nag.get(c, c) for c, k in w.items() if k.column in ukryte]:
                z.grupa("ostrzeżenie", "wartości w ukrytych kolumnach: " + ", ".join(n_u), ob)
        if start is not None:
            self.sprawdz_pozycje()
            self.sprawdz_sumy()
        return sum(len(w) for _, w in wiersze) + sum(map(len, self.pod_scaleniem.values()))

    def wartosci(self, ob, n, w):
        """Wartości zapisane w pliku; formuły i komentarze osobno, a formuła bez wyniku jest zgłoszona."""
        v, formuly, bez = {}, {}, []
        for c, k in w.items():
            x = k.value
            if k.data_type == "f":
                formuly[c + str(n)] = x if isinstance(x, str) else str(getattr(x, "text", None) or f"formuła {type(x).__name__}")
                x = self.wart[f"{c}{n}"].value
                if x is None:
                    bez.append(c + str(n))
                    continue
            v[c] = x if isinstance(x, (str, int, float, datetime.date, datetime.time)) else str(x)
        if formuly:
            ob.wlasciwosci["formuły"] = formuly
        if bez:
            self.z.uwaga(ob, CZESCIOWY, "częściowy", f"formuła bez zapisanej wartości ({', '.join(bez)}); przelicz i zapisz plik w Excelu")
        return v

    def naglowek(self, ob, v, k):
        """Ustala znaczenie kolumn; przy dwóch pasujących nie wybiera, chyba że tylko jedna jest netto."""
        z = self.z
        ob.typ, ob.status = "Nagłówek tabeli", STRUKTURA
        self.kol, self.nag = {}, {}
        for c, x in v.items():
            t = tekst(x)
            self.nag[c] = t if t and t not in self.nag.values() else f"{t} ({c})"
        for r, kand in k.items():
            netto = [c for c in kand if "netto" in _naglowek(v[c])]
            if len(kand) > 1 and len(netto) != 1 or r == "razem":
                z.zglos("niepewny", f"nie wiadomo, która kolumna to {NAZWY.get(r, r)}: " + ", ".join(f"{self.nag[c]} [{c}]" for c in kand)
                        + "; żadnej nie użyto, wartości są we właściwościach wiersza", ob)
                continue
            self.kol[r] = netto[0] if len(kand) > 1 else kand[0]
            if len(kand) > 1:
                z.zglos("informacja", f"jako {NAZWY[r]} przyjęto kolumnę „{self.nag[self.kol[r]]}”; pozostałe są we właściwościach wiersza", ob)
        inne = [f"{self.nag[c]} [{c}]" for c in v if not any(c in x for x in k.values())]
        if inne:
            z.zglos("ostrzeżenie", "kolumny o nierozpoznanym nagłówku: " + ", ".join(inne) + "; ich wartości są we właściwościach wiersza", ob)
        for r in ("ilosc", "cena", "wartosc"):
            t = tekst(v.get(self.kol.get(r)))
            if MNOZNIK.search(t):
                z.grupa("niepewny", f"nagłówek „{t}” podaje mnożnik; liczby podano tak, jak w pliku, bez przeliczenia", ob)
            if "brutto" in t.lower():
                z.grupa("ostrzeżenie", f"{NAZWY[r]} pochodzi z kolumny „{t}”, więc jest kwotą brutto", ob)
        if "wartosc" in self.kol and "cena" not in self.kol:
            z.grupa("ostrzeżenie", "tabela ma wartości, ale nie ma ustalonej kolumny z ceną: rachunku ilość × cena nie sprawdzono", ob)
        z.kolumny.append({"uchwyt": ob.uchwyt, "kolumny": {r: {"kolumna": c, "nagłówek": self.nag[c]} for r, c in self.kol.items()}, "nierozpoznane": inne})
        self.waluta(*(tekst(v[c]) for r in ("cena", "wartosc") for c in k.get(r, ())))

    def waluta(self, *teksty):
        for t in teksty:
            t = re.sub(r"\[\$([^\]-]*)[^\]]*\]", r" \1 ", t or "")  # format komórki, np. [$€-407]
            self.waluty.update({"zł": "PLN", "€": "EUR", "$": "USD", "£": "GBP"}.get(m.lower(), m.upper()) for m in WALUTA.findall(t))

    def wiersz(self, ob, w, v):
        z = self.z
        k = kolumny(v)
        if k:
            if any(map(TYTUL_ZESTAWIENIA.match, self.przed)):
                self.obca = True
            elif any(map(TYTUL.match, self.przed)):
                self.obca = False
            self.przed = []
            if not self.obca:
                return self.naglowek(ob, v, k)
        if self.obca:
            self.przed = [*self.przed[-9:], *filter(None, map(tekst, v.values()))]
            ob.typ = "Wiersz poza kosztorysem"
            ob.wlasciwosci.update({f"kolumna {c}": x for c, x in v.items()})
            return z.uwaga(ob, NIEODCZYTANY, "nieodczytany", "tabela pod kosztorysem ma tytuł zestawienia, więc jej wierszy nie wliczono do pozycji; treść zachowano", True)
        for c, x in v.items():
            ob.wlasciwosci[self.nag.get(c, f"kolumna {c}")] = x
            if c not in self.nag and tekst(x):
                z.grupa("ostrzeżenie", f"wartości w kolumnie {c}, która nie ma nagłówka", ob, "Wiersz")
        t = {r: tekst(v.get(c)) for r, c in self.kol.items()}
        t = {**dict.fromkeys(NAZWY, ""), **t}
        for r in ("cena", "wartosc"):
            if self.kol.get(r) in w:
                self.waluta(w[self.kol[r]].number_format, t[r])
        pelne = [x for x in map(tekst, v.values()) if x]
        napisy = [x for x in pelne if liczba(x) is None]
        if not pelne and not ob.wlasciwosci.get("formuły"):
            ob.typ, ob.status = "Wiersz pusty", STRUKTURA
        elif len(pelne) > 2 and pelne == [str(i) for i in range(1, len(pelne) + 1)]:
            ob.typ, ob.status = "Numeracja kolumn", STRUKTURA
        elif "poszcz" in self.kol and not t["lp"] and not t["podstawa"] and self.poz and (t["poszcz"] or any(x.lower() == "razem" for x in pelne)):
            self.wyliczenie(ob, t, pelne)
        elif self.to_pozycja(t, w):
            self.pozycja(ob, t, v)
        elif (nap := next((x for x in napisy if SUMA.match(x) or NARZUT.search(x) or re.match(r"(?i)(z|do) przeniesienia\b", x)), None)) and not NUMER.fullmatch(t["lp"]):
            self.suma(ob, nap, v, pelne)
        elif napisy and not t["jm"] + t["ilosc"] + t["cena"] and self.to_dzial(t, napisy):
            self.dzial(ob, t, napisy, v)
        else:
            ob.typ = "Wiersz opisowy"
            self.miejsce(ob)
            if self.poz and self.poz[-1]["miejsce"] == ob.miejsce:
                ob.rodzic = self.poz[-1]["uchwyt"]
            z.uwaga(ob, NIEPEWNY, "niepewny", "wiersz nie wygląda na pozycję, dział ani sumę (np. dopisek do pozycji albo dział bez numeru)")
        self.przed = self.przed + pelne if ob.typ in ("Dział", "Wiersz opisowy") else []

    def miejsce(self, ob):
        if self.stos:
            ob.miejsce, ob.rodzic = self.stos[-1]["miejsce"], self.stos[-1]["uchwyt"]

    def to_pozycja(self, t, w):
        jest = {r for r, c in self.kol.items() if c in w}  # także formuła bez wartości
        if SUMA.match(t["opis"]) and not t["jm"] or not t["opis"] and not t["podstawa"]:
            return False
        return bool(t["jm"] and (t["lp"] or t["podstawa"] or {"ilosc", "cena", "wartosc"} & jest)
                    or {"ilosc", "cena"} & jest and not SUMA.match(t["lp"]) and not NARZUT.search(t["opis"]))

    def to_dzial(self, t, napisy):
        if DZIAL.match(napisy[0]) or t["lp"] and t["opis"] and NUMER.fullmatch(t["lp"]) and (not t["podstawa"] or CPV.fullmatch(t["podstawa"])):
            return True
        return len(napisy) == 1 and bool(re.match(r"(\d+(\.\d+)*\.?|[IVXLC]+\.|[A-Z]\.) +\w", napisy[0]))

    def dzial(self, ob, t, napisy, v):
        ob.typ = "Dział"
        opis = t["opis"] if t["lp"] and t["opis"] else " ".join(napisy)
        m = DZIAL.match(opis) or DZIAL.match(napisy[0])
        nr = (m[2] if m else "") or (t["lp"] if NUMER.fullmatch(t["lp"]) else "")
        if not nr and (n := NUMER.match(opis)) and opis[n.end():n.end() + 1] in " .":
            nr = n[0]
        nr = nr.rstrip(".")
        styl, kropki = _styl(nr, self.stos), nr.count(".")
        ten = [i for i, d in enumerate(self.stos) if d["styl"] == styl]
        if ten or not styl:  # ten sam rodzaj numeru: zamyka działy tego samego i niższego poziomu
            ile = next((i for i in ten if self.stos[i]["nr"].count(".") >= kropki), len(self.stos)) if styl else 0
        else:  # inny rodzaj: „I” jest nad „1”, reszta to poddział
            ile = 0 if styl == "rzymskie" and self.stos and self.stos[0]["styl"] == "cyfry" else len(self.stos)
            if self.stos:
                self.z.uwaga(ob, NIEPEWNY, "niepewny", "położenie działu wywnioskowano ze zmiany rodzaju numeracji (np. I, potem 1)", True)
        del self.stos[ile:]
        self.po_sumie = False
        poziom = max(kropki, len(self.stos)) + 1
        self.miejsce(ob)
        nazwa = opis if m or re.match(rf"{re.escape(nr)}(?!\w)", opis) else f"{nr} {opis}"
        ob.tekst = opis
        d = {"uchwyt": ob.uchwyt, "nr": nr, "nazwa": opis, "poziom": poziom, "miejsce": " / ".join(x for x in (ob.miejsce, nazwa) if x),
             "wartosc": liczba(v.get(self.kol.get("wartosc"))), "wartosc_wyliczona": None}
        self.z.dzialy.append(d)
        self.stos.append({**d, "styl": styl, "poz": []})
        self.dzialy.append((d, self.stos[-1]["poz"]))
        if d["wartosc"] is not None:
            self.sumy.append((ob, opis, d["wartosc"], [("dział " + nazwa, self.stos[-1]["poz"])]))

    def pozycja(self, ob, t, v):
        ob.typ = "Pozycja"
        self.miejsce(ob)
        ob.tekst = t["opis"] or None
        for r in ("ilosc", "cena", "wartosc"):
            if t[r] and liczba(v.get(self.kol[r])) is None:
                self.z.uwaga(ob, CZESCIOWY, "częściowy", f"{NAZWY[r]} nie jest liczbą: {t[r][:80]}")
        if self.po_sumie and self.dzialy:
            self.z.uwaga(ob, NIEPEWNY, "niepewny", "pozycja stoi po wierszu sumy, a przed następnym działem: jej dział jest niepewny", True)
        lp = v.get(self.kol.get("lp"))
        if isinstance(lp, float) and not lp.is_integer():
            self.z.uwaga(ob, NIEPEWNY, "niepewny", f"numer pozycji zapisano jako liczbę {t['lp']}: końcowe zero mogło zginąć (1.10 → 1.1)")
        elif isinstance(lp, datetime.date):
            self.z.uwaga(ob, NIEPEWNY, "niepewny", f"numer pozycji Excel zamienił na datę {t['lp']}")
        p = self.z.pozycja(ob, **{r: t[r] for r in ("lp", "podstawa", "opis", "jm")},
                           **{r: liczba(v.get(self.kol.get(r))) for r in ("ilosc", "cena", "wartosc")})
        self.poz.append(p)
        self.obiekty[ob.uchwyt] = ob
        for d in self.stos:
            d["poz"].append(p)

    def wyliczenie(self, ob, t, pelne):
        """Wydruk „Poszcz. | Razem”: wiersze wyliczenia pod pozycją i wiersz RAZEM z ilością."""
        ob.typ, p = "Wyliczenie", self.poz[-1]
        ob.miejsce, ob.rodzic = p["miejsce"], p["uchwyt"]
        il = liczba(t["ilosc"])
        if any(x.lower() == "razem" for x in pelne):
            if il is None or p["ilosc"] is not None:
                return self.z.uwaga(ob, NIEPEWNY, "niepewny", "wiersz RAZEM bez liczby albo drugi dla tej samej pozycji")
            p["ilosc"] = il
            wyn = self.wyliczenia.get(p["uchwyt"], [])
            if wyn and None not in wyn and sum(wyn) != il:
                self.z.uwaga(ob, NIEPEWNY, "różnica", f"suma wyliczeń {sum(wyn)} różni się od RAZEM {il}")
        else:
            self.wyliczenia.setdefault(p["uchwyt"], []).append(liczba(t["poszcz"]))
            if liczba(t["poszcz"]) is None:
                self.z.uwaga(ob, CZESCIOWY, "częściowy", f"wyniku wyliczenia nie da się odczytać jako liczby: {t['poszcz'][:80]}")

    def suma(self, ob, nap, v, pelne):
        ob.typ = "Suma"
        liczby = [x for x in map(liczba, v.values()) if x is not None]
        kwota = liczba(v.get(self.kol.get("wartosc")))
        if kwota is None and len(liczby) == 1:
            kwota = liczby[0]
        if NARZUT.search(nap):
            ob.typ = "Narzut lub podatek"
            self.z.sumy.append({"uchwyt": ob.uchwyt, "opis": nap, "w_pliku": kwota, "wyliczona": None, "wynik": "nie sprawdzono", "dotyczy": ""})
            return self.z.uwaga(ob, NIEPEWNY, "niepewny", "narzut, podatek albo kwota brutto: program jej nie sprawdza")
        if STRONA.search(nap):  # nie zamyka działu
            self.z.sumy.append({"uchwyt": ob.uchwyt, "opis": nap, "w_pliku": kwota, "wyliczona": None, "wynik": "nie sprawdzono", "dotyczy": ""})
            return self.z.uwaga(ob, NIEPEWNY, "niepewny", "suma strony albo kwota z przeniesienia: program jej nie sprawdza")
        cel, self.po_sumie = [], True
        if self.stos and not OGOLNA.search(nap):
            nazwany = [d for d in self.stos if d["nazwa"].lower() in nap.lower() or d["nr"] and re.search(rf"(?i)(dział|element|rozdział|branża|etap)\w*\W+{re.escape(d['nr'])}(?![\d.]*\d)", nap)
                       or d["nr"] and re.match(rf"(?i)(razem|suma|ogółem|wartość)\W+{re.escape(d['nr'])}(?!\w|\.\d)", nap)]
            d = nazwany[-1] if nazwany else self.stos[-1]
            cel.append(("dział " + d["miejsce"].split(" / ")[-1], list(d["poz"])))
            if nazwany or DZIAL.match(re.sub(r"(?i)^(razem|suma|ogółem|wartość)\W+", "", nap)):
                while self.stos.pop()["uchwyt"] != d["uchwyt"]:
                    pass
            else:  # samo „Razem”: dział albo całość
                cel.append(("cały arkusz", list(self.poz)))
                self.stos.pop()
        else:
            cel.append(("cały arkusz", list(self.poz)))
            self.stos.clear()
        self.sumy.append((ob, nap, kwota, cel))

    def sprawdz_pozycje(self):
        z = self.z
        lp = {}
        for p in self.poz:
            ob = self.obiekty[p["uchwyt"]]
            if p["ilosc"] is None and ob.status != CZESCIOWY:
                z.uwaga(ob, CZESCIOWY, "częściowy", "pozycja nie ma ilości")
            for r in ("jm", "opis", *(["lp"] if "lp" in self.kol else [])):
                if not p[r]:
                    z.uwaga(ob, NIEPEWNY, "niepewny", f"pozycja bez pola {NAZWY[r]}")
            if p["lp"] and lp.setdefault((p["miejsce"], p["lp"]), p["uchwyt"]) != p["uchwyt"]:
                z.uwaga(ob, NIEPEWNY, "niepewny", f"numer {p['lp']} powtarza się w tym samym dziale")
            if {"cena", "wartosc"} & self.kol.keys() and not p["cena"] and not p["wartosc"] and ob.status != CZESCIOWY:
                z.grupa("ostrzeżenie", "pozycja niewyceniona: brak ceny i wartości albo równe 0", ob)
            for r in ("ilosc", "cena", "wartosc"):
                v = ob.wlasciwosci.get(self.nag.get(self.kol.get(r)))
                if isinstance(v, str) and TYSIACE.fullmatch(v.strip()) and (p["wartosc"] is None or p["ilosc"] is None or p["cena"] is None or zaokr(p["ilosc"] * p["cena"]) != zaokr(p["wartosc"])):
                    z.uwaga(ob, NIEPEWNY, "niepewny", f"{NAZWY[r]} zapisana jako tekst z trzema cyframi po znaku „{re.sub(r'[^.,]', '', v)}”: przyjęto, że to znak dziesiętny, ale może też rozdzielać tysiące", True)
            if p["cena"] is None and p["wartosc"] is not None and "cena" in self.kol and ob.status != CZESCIOWY:
                z.uwaga(ob, NIEPEWNY, "niepewny", "pozycja ma wartość, ale nie ma ceny jednostkowej: rachunku nie sprawdzono")
            if p["ilosc"] is None or p["cena"] is None:
                continue
            il = p["ilosc"] * p["cena"]
            p["wartosc_wyliczona"] = zaokr(il)
            if p["wartosc"] is None:
                z.grupa("ostrzeżenie", "pozycja nie ma wartości w pliku; podana jest policzona: ilość × cena, zaokrąglona do 0,01", ob)
            elif zaokr(p["wartosc"]) != zaokr(il) and p["wartosc"] != il:
                z.uwaga(ob, NIEPEWNY, "różnica", f"ilość × cena = {zaokr(il)}, a wartość w pliku to {p['wartosc']}")

    def sprawdz_sumy(self):
        """Suma w pliku ma się równać sumie wartości pozycji: zaokrąglonych osobno albo dopiero razem."""
        z = self.z
        po = {o.uchwyt: o for o in z.obiekty}
        for d, poz in self.dzialy:
            if not poz:
                z.uwaga(po[d["uchwyt"]], NIEPEWNY, "niepewny", "dział bez pozycji: może to być pozycja bez jednostki i ilości")
            if poz and all(p["wartosc"] is not None for p in poz):
                d["wartosc_wyliczona"] = sum(zaokr(p["wartosc"]) for p in poz)
        for ob, nap, kwota, cel in self.sumy:
            s = {"uchwyt": ob.uchwyt, "opis": nap, "w_pliku": kwota, "wyliczona": None, "wynik": "nie sprawdzono", "dotyczy": cel[0][0]}
            z.sumy.append(s)
            if kwota is None:
                z.uwaga(ob, NIEPEWNY, "niepewny", "w wierszu sumy nie ma jednoznacznej kwoty")
                continue
            opisy = []
            for nazwa, poz in cel:
                braki = sum(p["wartosc"] is None for p in poz)
                if not poz or braki:
                    opisy.append(f"{nazwa}: " + (f"{braki} pozycji nie ma wartości w pliku" if poz else "brak pozycji"))
                    continue
                osobno, razem = sum(zaokr(p["wartosc"]) for p in poz), zaokr(sum(p["wartosc"] for p in poz))
                s["wyliczona"] = osobno if s["wyliczona"] is None else s["wyliczona"]
                if zaokr(kwota) in (osobno, razem):
                    s.update(wyliczona=zaokr(kwota), wynik="zgodna", dotyczy=nazwa)
                    break
                opisy.append(f"{nazwa}: suma pozycji {osobno}")
            else:
                if s["wyliczona"] is None:
                    z.uwaga(ob, NIEPEWNY, "niepewny", f"sumy {kwota} nie dało się sprawdzić ({'; '.join(opisy)})")
                else:
                    s["wynik"] = "niezgodna"
                    z.uwaga(ob, NIEPEWNY, "różnica", f"suma w pliku {kwota} nie zgadza się z pozycjami ({'; '.join(opisy)})")
