"""XLSX: komórki, formuły, formaty, daty, scalenia i ukrycia, wprost z XML. Duży skoroszyt: jeden obiekt na wiersz."""
import collections
import datetime
import re
from decimal import Decimal

from lxml import etree
from openpyxl.formula.translate import Translator
from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format, is_timedelta_format

from biuro.model import ZbiorBiuro
from biuro.pakiet import atr, dziecko, litery, nazwa, przejdz
from rdzen.model import CZESCIOWY, NIEPEWNY
from rdzen.narzedzia import BladCzytnika

LIMIT_KOMOREK = 20_000  # w całym skoroszycie; powyżej jeden obiekt to wiersz
UKRYCIA = {"hidden": "ukryty", "veryHidden": "ukryty głęboko (nie widać go na liście „Odkryj”)"}
TYPY = {"n": "Liczba", "s": "Tekst", "str": "Tekst", "inlineStr": "Tekst", "b": "Logiczna", "e": "Błąd", "d": "Data"}
BEZ_WYNIKU = "formuła bez zapisanej wartości: plik zapisał program, który nie liczy; otwórz go w Excelu lub LibreOffice i zapisz ponownie"
_ADRES = re.compile(r"([A-Z]+)(\d+)")


def kolumna(lit):
    n = 0
    for c in lit:
        n = n * 26 + ord(c) - 64
    return n


def zakresy(numery, f=str):
    """[1,2,3,7] -> „1–3, 7”."""
    wy, n = [], sorted(numery)
    i = 0
    while i < len(n):
        j = i
        while j + 1 < len(n) and n[j + 1] == n[j] + 1:
            j += 1
        wy.append(f(n[i]) if i == j else f"{f(n[i])}–{f(n[j])}")
        i = j + 1
    return ", ".join(wy)


def _napis(t):
    """Znaki sterujące zapisane w OOXML jako _x000D_."""
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), t) if "_x" in t else t


def _tekst(e):
    """Napis zwykły albo złożony z kawałków; bez zapisu fonetycznego."""
    return _napis("".join(t.text or "" for t in e.iter(etree.Element) if nazwa(t.tag) == "x:t" and nazwa(t.getparent().tag) != "x:rPh"))


def liczba(t):
    """Liczba bez utraty cyfr: gdy zapis ma ich więcej, niż mieści typ dziesiętny JSON, zostaje napisem."""
    f = float(t)
    if f in (float("inf"), float("-inf")) or f != f:
        return t
    if f.is_integer() and abs(f) < 1e15:
        return int(f)
    return f if len(Decimal(t).normalize().as_tuple().digits) <= 17 else t


def data(t, format, od1904):
    """Numer seryjny -> (napis ISO, rodzaj) albo None, gdy takiej daty nie ma."""
    x = Decimal(t)
    if is_timedelta_format(format):  # „[h]:mm” to czas trwania, nie godzina
        s = int((abs(x) * 86400).to_integral_value())
        return f"{'-' if x < 0 else ''}{s // 3600}:{s // 60 % 60:02}:{s % 60:02}", "Czas trwania"
    if x < 0 or x >= 2958466 or (not od1904 and 60 <= x < 61):  # Excel liczy nieistniejący 29.02.1900
        return None
    ms = int((x * 86400000).to_integral_value())
    czas = datetime.timedelta(milliseconds=ms)
    if x < 1:
        if not re.search("[yYdD]", re.sub(r'"[^"]*"|\[[^]]*\]|\\.', "", format)):
            return (datetime.datetime.min + czas).time().isoformat(), "Godzina"
        if not od1904:  # Excel pokazuje wtedy „0 stycznia 1900”
            return None
    d = datetime.datetime(1904, 1, 1) if od1904 else datetime.datetime(1899, 12, 31 if x < 60 else 30)
    try:
        d += czas
    except OverflowError:
        return None
    return (d.date().isoformat() if not ms % 86400000 else d.isoformat()), "Data"


def spis(p, arkusze):
    """{arkusz: (komórki z treścią, [scalenia])} osobnym czytnikiem XML; None przy uszkodzonej części."""
    wy = {}
    for n in arkusze:
        ile, scal, pelna, w_t = 0, [], False, False

        def start(t, a):
            nonlocal pelna, w_t
            if t == "x:c":
                pelna = False
            elif t == "x:f":
                pelna = True
            elif t in ("x:v", "x:t"):
                w_t = True
            elif t == "x:mergeCell":
                scal.append(a.get("ref", ""))

        def koniec(t):
            nonlocal ile, w_t
            if t == "x:c":
                ile += pelna
            elif t in ("x:v", "x:t"):
                w_t = False

        def dane(d):
            nonlocal pelna
            if w_t:
                pelna = True
        try:
            with p.z.open(p.nazwy[n.lower()]) as f:
                przejdz(f, start, koniec, dane)
            wy[n] = ile, scal
        except Exception:
            wy[n] = None, scal
    return wy


class _Skoroszyt:
    def __init__(self, p, z):
        self.p, self.z = p, z
        self.rel = p.powiazania(p.glowna)
        self.wb = p.xml(p.glowna)
        pr = dziecko(self.wb, "x:workbookPr")
        self.od1904 = pr is not None and atr(pr, "date1904") in ("1", "true")
        self.napisy = self.wspolne()
        self.formaty = self.style()
        calc = dziecko(self.wb, "x:calcPr")
        self.do_przeliczenia = calc is not None and atr(calc, "fullCalcOnLoad") in ("1", "true")
        self.przeczytane = 0

    def cel(self, rodzaj):
        return next((c for t, c, z in self.rel.values() if t == rodzaj and not z and self.p.jest(c)), None)

    def wspolne(self):
        c = self.cel("sharedStrings")
        return [_tekst(e) for e in self.p.xml(c) if nazwa(e.tag) == "x:si"] if c else []

    def style(self):
        """Lista: numer stylu komórki -> (format, czy data); format None = nieznany numer."""
        c = self.cel("styles")
        if not c:
            return [("General", False)]
        e = self.p.xml(c)
        wlasne = {atr(x, "numFmtId"): atr(x, "formatCode", "") for x in e.iter(etree.Element) if nazwa(x.tag) == "x:numFmt" and nazwa(x.getparent().tag) == "x:numFmts"}
        wy = []
        for x in dziecko(e, "x:cellXfs") if dziecko(e, "x:cellXfs") is not None else ():
            nr = atr(x, "numFmtId", "0")
            f = wlasne.get(nr) or BUILTIN_FORMATS.get(int(nr))
            wy.append((f, bool(f) and f != "General" and bool(is_date_format(f) or is_timedelta_format(f))))
        return wy or [("General", False)]

    def czytaj(self):
        z, p, niepelny = self.z, self.p, ""
        lista = []
        arkusze = dziecko(self.wb, "x:sheets")
        for e in (arkusze if arkusze is not None else ()):
            rodzaj, cel, _ = self.rel.get(atr(e, "r:id"), ("", "", False))
            lista.append((atr(e, "name", "?"), atr(e, "state", "visible"), rodzaj, cel))
        if not lista:
            raise BladCzytnika("plik jest uszkodzony: skoroszyt nie ma arkuszy")
        zwykle = [c for _, _, r, c in lista if r == "worksheet" and p.jest(c)]
        self.spis = spis(p, zwykle)
        self.wierszami = sum(n or 0 for n, _ in self.spis.values()) > LIMIT_KOMOREK
        z.uklad = ("jeden obiekt to wiersz arkusza (skoroszyt jest duży); wartości: pole komórki.LITERA, np. komórki.C" if self.wierszami
                   else "jeden obiekt to komórka; miejsce = kolumna, warstwa = arkusz")
        for nazwa_, stan, rodzaj, cel in lista:
            ob = z.dodaj(nazwa_, "Arkusz", nazwa_, "", ukryty=stan != "visible")
            if stan != "visible":
                ob.wlasciwosci["niewidoczny"] = "arkusz " + UKRYCIA.get(stan, stan)
                z.zglos("ostrzeżenie", "arkusz " + UKRYCIA.get(stan, stan), ob)
            if rodzaj != "worksheet" or not p.jest(cel):
                z.uwaga(ob, CZESCIOWY, "arkusza z wykresem lub makrem nie odczytano" if rodzaj and rodzaj != "worksheet" else "skoroszyt wymienia arkusz, którego nie ma w pliku")
                if not rodzaj or rodzaj == "worksheet":
                    niepelny = f"brak części arkusza {nazwa_}"
                continue
            try:
                a = _Arkusz(self, ob, nazwa_, cel)
                a.czytaj()
            except (etree.XMLSyntaxError, BladCzytnika, EOFError, OSError, ValueError, KeyError) as e:
                niepelny = f"uszkodzony arkusz {nazwa_}"
                z.uwaga(ob, CZESCIOWY, f"arkusz jest uszkodzony; odczytano tylko jego początek ({type(e).__name__}: {str(e)[:200]})")
            except Exception as e:
                if type(e).__module__ not in ("zlib", "zipfile"):
                    raise
                niepelny = f"uszkodzony arkusz {nazwa_}"
                z.uwaga(ob, CZESCIOWY, f"arkusz jest uszkodzony; odczytano tylko jego początek ({type(e).__name__}: {e})")
        self.uwagi_koncowe()
        w_pliku = [n for n, _ in self.spis.values()]
        return z, {"komórki": (sum(w_pliku), self.przeczytane)} if None not in w_pliku else {"komórki": None}, niepelny

    def uwagi_koncowe(self):
        z = self.z
        nz = dziecko(self.wb, "x:definedNames")
        z.nazwy = [{"nazwa": atr(e, "name"), "odwołanie": e.text, "ukryta": atr(e, "hidden") in ("1", "true")} for e in (nz if nz is not None else ())]
        zewn = [c for t, c, _ in self.rel.values() if t == "externalLink"]
        if zewn:
            cele = []
            for c in zewn:
                cele += [x for _, x, _ in self.p.powiazania(c).values()]
            z.zglos("ostrzeżenie", "formuły odwołują się do innych plików ([1], [2]…): " + ", ".join(cele) + "; wartości pochodzą z ostatniego zapisu", typ="FORMUŁY", ile=len(zewn))
        inne = [n for n in self.p.nieczytane() if not re.search(r"(?i)/(theme|printerSettings|persons)/|/(calcChain|metadata)\.xml$|^docProps/|vmlDrawing|externalLinks/", n)]
        osadzone = [n for n in inne if "/embeddings/" in n.lower()]
        if osadzone:
            z.zglos("nieodczytany", "osadzone pliki: " + ", ".join(osadzone[:20]), typ="Obiekt osadzony", ile=len(osadzone))
        reszta = [n for n in inne if n not in osadzone and not re.search(r"(?i)/(media|charts)/", n)]
        if reszta:
            z.zglos("informacja", "części pakietu, których moduł nie czyta: " + ", ".join(reszta[:20]) + (" …" if len(reszta) > 20 else ""), typ="CZĘŚĆ", ile=len(reszta))


class _Arkusz:
    def __init__(self, s, ob, nazwa_, cel):
        self.s, self.z, self.ob, self.nazwa, self.cel = s, s.z, ob, nazwa_, cel
        self.rel = {}
        self.ukryte_kol, self.ukryte_wiersze, self.wspolne, self.po_adresie = set(), [], {}, {}
        self.format_kol, self.tablice, self.bledy, self.ukrytych = {}, [], [], 0
        self.obszary = []  # formuły tablicowe na wiele komórek: wzór ma tylko pierwsza z nich
        self.scal = {}
        for ref in s.spis[cel][1]:
            m = re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", ref)
            if m:
                self.scal[f"{m[1]}{m[2]}"] = (kolumna(m[1]), int(m[2]), kolumna(m[3]), int(m[4]), ref)
        self.przykryte = {}  # wiersz -> scalenia, które go obejmują
        for k1, w1, k2, w2, ref in self.scal.values():
            for w in range(w1, w2 + 1) if w2 - w1 < 100_000 else ():
                self.przykryte.setdefault(w, []).append((k1, k2, w == w1, ref))

    def czytaj(self):
        p, w = self.s.p, self.ob.wlasciwosci
        self.nr = 0
        lacza, rysunki = {}, []
        tagi = ["{*}" + t for t in ("row", "cols", "sheetFormatPr", "hyperlink", "headerFooter", "drawing", "autoFilter", "dataValidation")]
        self.rel = p.powiazania(self.cel)
        try:
            with p.otworz(self.cel) as f:
                for _, e in etree.iterparse(f, tag=tagi, resolve_entities=False, no_network=True, huge_tree=True):
                    n = nazwa(e.tag)
                    if n == "x:row":
                        self.wiersz(e)
                        e.clear()
                        while e.getprevious() is not None:
                            del e.getparent()[0]
                    elif n == "x:cols":
                        for k in e:
                            if atr(k, "hidden") in ("1", "true") or float(atr(k, "width", "1")) == 0:
                                self.ukryte_kol.update(range(int(atr(k, "min")), min(int(atr(k, "max")), 16384) + 1))
                    elif n == "x:sheetFormatPr" and atr(e, "zeroHeight") in ("1", "true"):
                        self.z.uwaga(self.ob, NIEPEWNY, "wiersze arkusza są domyślnie ukryte; oznaczono tylko te, przy których plik mówi to wprost")
                    elif n == "x:hyperlink":
                        lacza[atr(e, "ref", "?")] = self.rel.get(atr(e, "r:id"), ("", "", False))[1] or atr(e, "location", "")
                    elif n.endswith(":dataValidation") and e.get("type") == "list":  # także odmiana z Excela 2010, z zakresem w elemencie
                        x = {nazwa(y.tag).rpartition(":")[2]: "".join(y.itertext()) for y in e}
                        w.setdefault("listy wyboru", {})[e.get("sqref") or x.get("sqref", "?")] = x.get("formula1", "")
                    elif n == "x:headerFooter":
                        w["nagłówki i stopki wydruku"] = {nazwa(x.tag)[2:]: x.text for x in e if x.text}
                    elif n == "x:drawing":
                        rysunki.append(self.rel.get(atr(e, "r:id"), ("", "", False))[1])
                    elif n == "x:autoFilter" and self.ukryte_wiersze:
                        w["autofiltr"] = atr(e, "ref", "")
        finally:
            self.opis(lacza)
        self.komentarze()
        for r in rysunki:
            self.rysunek(r)

    def opis(self, lacza):
        w = self.ob.wlasciwosci
        w["komórek z treścią"] = self.ile if hasattr(self, "ile") else 0
        for k, v in (("format_kolumny", {k: v for k, v in self.format_kol.items() if v != "General"}), ("scalenia", [x[4] for x in self.scal.values()]), ("łącza", lacza), ("ukryte wiersze", zakresy(self.ukryte_wiersze)),
                     ("ukryte kolumny", zakresy(self.ukryte_kol, litery)), ("formuły tablicowe", self.tablice)):
            if v:
                w[k] = v
        if self.s.spis[self.cel][0] == 0:
            self.z.zglos("informacja", "arkusz jest pusty", self.ob)
        if self.ukrytych and not self.ob.ukryty:
            self.z.zglos("ostrzeżenie", "komórki z treścią w ukrytych wierszach lub kolumnach (" + "; ".join(f"{k}: {w[k]}" for k in ("ukryte wiersze", "ukryte kolumny") if k in w) + ")", self.ob, ile=self.ukrytych)
        if self.bledy:
            self.z.zglos("ostrzeżenie", "komórki z błędem Excela: " + ", ".join(self.bledy[:20]) + (" …" if len(self.bledy) > 20 else ""), self.ob, ile=len(self.bledy))

    def wiersz(self, e):
        self.nr = nr = int(e.get("r") or self.nr + 1)
        ukryty = e.get("hidden") in ("1", "true") or e.get("ht") == "0"
        if ukryty:
            self.ukryte_wiersze.append(nr)
        k, komorki = 0, []
        for c in e:
            if nazwa(c.tag) != "x:c":
                continue
            m = _ADRES.fullmatch(c.get("r") or "")
            k = kolumna(m[1]) if m else k + 1
            x = self.komorka(c, k, nr)
            if x:
                komorki.append((k, x))
        if not komorki:
            return
        self.ile = getattr(self, "ile", 0) + len(komorki)
        self.s.przeczytane += len(komorki)
        self.ukrytych += len(komorki) if ukryty else sum(k in self.ukryte_kol for k, _ in komorki)
        (self.jako_wiersz if self.s.wierszami else self.jako_komorki)(nr, komorki, ukryty)

    def _przykryta(self, k, nr):
        return next((ref for k1, k2, gora, ref in self.przykryte.get(nr, ()) if k1 <= k <= k2 and not (gora and k == k1)), None)

    def _powod(self, ukryty, k=None):
        return ", ".join(t for t, jest in (("ukryty wiersz", ukryty), ("ukryta kolumna", k in self.ukryte_kol), ("ukryty arkusz", self.ob.ukryty)) if jest)

    def jako_komorki(self, nr, komorki, ukryty):
        for k, x in komorki:
            lit = litery(k)
            ad = f"{lit}{nr}"
            powod = self._powod(ukryty, k)
            wl = {"wartość": x["wartość"], **{n: x[n] for n in ("formuła", "format", "liczba") if x.get(n) is not None}}
            if ad in self.scal:
                wl["scalenie"] = self.scal[ad][4]
            if powod:
                wl["niewidoczny"] = powod
            ob = self.z.dodaj(f"{self.nazwa}!{ad}", x["typ"], self.nazwa, lit, tekst=x["tekst"], wlasciwosci=wl, ukryty=bool(powod))
            self.uwagi(ob, x, self._przykryta(k, nr))

    def jako_wiersz(self, nr, komorki, ukryty):
        """Format tylko wtedy, gdy jest inny niż pierwszy w tej kolumnie (format_kolumny przy arkuszu)."""
        wl = {"komórki": {}, "formuły": {}, "formaty": {}, "liczby": {}}
        powod = self._powod(ukryty)
        ob = self.z.dodaj(f"{self.nazwa}!{nr}", "Wiersz", self.nazwa, "", ukryty=bool(powod))
        for k, x in komorki:
            lit = litery(k)
            wl["komórki"][lit] = x["wartość"]
            if x.get("formuła"):
                wl["formuły"][lit] = x["formuła"]
            if x["_format"] != self.format_kol[lit]:
                wl["formaty"][lit] = x["_format"]
            if x.get("liczba") is not None:
                wl["liczby"][lit] = x["liczba"]
            self.uwagi(ob, x, self._przykryta(k, nr), f"{self.nazwa}!{lit}{nr}")
        ob.tekst = " | ".join(x["tekst"] for _, x in komorki)
        ob.wlasciwosci = {k: v for k, v in wl.items() if v}
        if powod:
            ob.wlasciwosci["niewidoczny"] = powod

    def uwagi(self, ob, x, przykryta, adres=None):
        for status, powod in x["uwagi"]:
            self.z.uwaga(ob, status, powod, adres)
        if przykryta:
            self.z.uwaga(ob, NIEPEWNY, "komórka jest przykryta scaleniem, a ma własną wartość (w Excelu jej nie widać)", adres)
        if x["typ"] == "Błąd":
            self.bledy.append(f"{adres or ob.uchwyt} {x['tekst']}")

    def komorka(self, c, k, nr):
        """None, gdy komórka ma tylko wygląd."""
        s, t = self.s, c.get("t", "n")
        v = f = napis = None
        for x in c:
            n = nazwa(x.tag)
            if n == "x:v":
                v = x.text
            elif n == "x:f":
                f = x
            elif n == "x:is":
                napis = _tekst(x)
        if f is None and not v and not napis:
            return None
        nr_stylu = int(c.get("s", "0"))
        format, jest_data = s.formaty[nr_stylu] if nr_stylu < len(s.formaty) else (None, False)
        lit = litery(k)
        self.format_kol.setdefault(lit, format)
        w = {"typ": TYPY.get(t, "Liczba"), "_format": format, "uwagi": []}
        if format and format != "General":
            w["format"] = format
        if f is not None:
            w["formuła"] = self.formula(f, lit, nr, w)
        elif self.obszary:
            self.obszary = [x for x in self.obszary if x[3] >= nr]
            skad = next((x[4] for x in self.obszary if x[0] <= k <= x[2] and x[1] <= nr), None)
            if skad:
                w["formuła"] = f"jak {skad}"
        if "formuła" in w:
            if s.do_przeliczenia and v:
                w["uwagi"].append((NIEPEWNY, "plik każe przeliczyć formuły przy otwarciu: zapisana wartość może być nieaktualna albo zastępcza (np. 0)"))
        if t == "str":
            wartosc = _napis(v or "")
        elif napis is not None:
            wartosc = napis
        elif not v:
            wartosc = None
            w["typ"] = "Formuła bez wartości"
            w["uwagi"].append((CZESCIOWY, BEZ_WYNIKU))
        elif t == "s":
            wartosc = s.napisy[int(v)] if v.isdigit() and int(v) < len(s.napisy) else None
            if wartosc is None:
                w["uwagi"].append((CZESCIOWY, "brak napisu we wspólnej tabeli napisów (plik uszkodzony)"))
        elif t == "b":
            wartosc = v == "1"
        elif t in ("e", "d"):
            wartosc = v
        else:
            try:
                wartosc = liczba(v)
            except (ValueError, ArithmeticError):
                wartosc = v
                w["uwagi"].append((NIEPEWNY, "komórka oznaczona jako liczba zawiera coś innego"))
            else:
                if jest_data:
                    d = data(v, format, s.od1904)
                    if d:
                        w["liczba"], (wartosc, w["typ"]) = wartosc, d
                    else:
                        w["uwagi"].append((NIEPEWNY, "format daty przy liczbie, która nie jest datą"))
                elif format is None:
                    w["uwagi"].append((NIEPEWNY, "nieznany format liczby: może to być data"))
        w["wartość"] = wartosc
        w["tekst"] = "" if wartosc is None else ("PRAWDA" if wartosc else "FAŁSZ") if isinstance(wartosc, bool) else str(wartosc)
        return w

    def formula(self, f, lit, nr, w):
        t, si, tresc = f.get("t", "normal"), f.get("si"), _napis(f.text or "")
        if t == "shared":
            if tresc:
                self.wspolne[si] = ("=" + tresc, f"{lit}{nr}")
            elif si in self.wspolne:
                wzor, skad = self.wspolne[si]
                if self.s.wierszami:  # przesuwanie setek tysięcy wzorów trwa dłużej niż odczyt
                    return f"jak {skad}"
                try:
                    return Translator(wzor, skad).translate_formula(f"{lit}{nr}")
                except Exception:  # np. odwołanie wychodzi poza arkusz; jedna formuła nie może zabrać całego pliku
                    w["uwagi"].append((CZESCIOWY, f"formuły wspólnej nie udało się przesunąć do tej komórki; wzór jest w {skad}"))
                    return f"jak {skad}"
            else:
                w["uwagi"].append((CZESCIOWY, "formuła wspólna bez wzoru (plik uszkodzony)"))
                return "?"
        if t in ("array", "dataTable") and (m := re.fullmatch(r"([A-Z]+)(\d+):([A-Z]+)(\d+)", f.get("ref", ""))):
            self.obszary.append((kolumna(m[1]), int(m[2]), kolumna(m[3]), int(m[4]), f"{lit}{nr}"))
        if t == "array":
            self.tablice.append(f.get("ref", ""))
            return "{=" + tresc + "}"
        elif t == "dataTable":
            return f"{{tabela danych {f.get('ref', '')}}}"
        return "=" + tresc

    def komentarze(self):
        p = self.s.p
        for rodzaj, cel, _ in self.rel.values():
            if rodzaj not in ("comments", "threadedComment"):
                continue
            try:
                e = p.xml(cel)
            except BladCzytnika as b:
                self.z.zglos("nieodczytany", str(b), typ="Komentarz", warstwa=self.nazwa)
                continue
            autorzy = [x.text or "" for x in (dziecko(e, "x:authors") if dziecko(e, "x:authors") is not None else ())]
            nr = collections.Counter()
            for x in e.iter(etree.Element):
                n = nazwa(x.tag)
                if n == "x:comment":
                    i = int(atr(x, "authorId", "0"))
                    autor = autorzy[i] if i < len(autorzy) else ""
                    if autor.startswith("tc="):  # kopia komentarza z wątku dla starszych wersji Excela
                        continue
                    t = _tekst(x)
                elif n == "tc:threadedComment":
                    tt = dziecko(x, "tc:text")
                    autor, t = "", tt.text if tt is not None else ""
                else:
                    continue
                ref = atr(x, "ref", "?")
                nr[ref] += 1
                self.z.dodaj(f"{self.nazwa}!{ref}/komentarz {nr[ref]}" if n[0] == "x" else f"{self.nazwa}!{ref}/wątek {nr[ref]}", "Komentarz", self.nazwa, _ADRES.sub(r"\1", ref), tekst=t,
                             rodzic=f"{self.nazwa}!{ref}", wlasciwosci={k: v for k, v in (("autor", autor), ("data", atr(x, "dT"))) if v})

    def rysunek(self, czesc):
        p = self.s.p
        try:
            e, rel = p.xml(czesc), p.powiazania(czesc)
        except BladCzytnika as b:
            self.z.zglos("nieodczytany", str(b), typ="Rysunek", warstwa=self.nazwa)
            return
        nr = collections.Counter()
        for kotw in e:
            od = dziecko(kotw, "xdr:from")
            miejsce = f"{litery(int(dziecko(od, 'xdr:col').text) + 1)}{int(dziecko(od, 'xdr:row').text) + 1}" if od is not None else "?"
            for x in kotw.iter(etree.Element):
                n = nazwa(x.tag)
                if n == "xdr:txBody":
                    t = "\n".join("".join(y.text or "" for y in ak.iter(etree.Element) if nazwa(y.tag) == "a:t") for ak in x if nazwa(ak.tag) == "a:p")
                    if t.strip():
                        nr["pole"] += 1
                        self.z.dodaj(f"{self.nazwa}!{miejsce}/pole tekstowe {nr['pole']}", "Pole tekstowe", self.nazwa, "", tekst=t)
                elif n in ("a:blip", "c:chart"):
                    typ = "Obraz" if n == "a:blip" else "Wykres"
                    nr[typ] += 1
                    ob = self.z.dodaj(f"{self.nazwa}!{miejsce}/{typ.lower()} {nr[typ]}", typ, self.nazwa, "")
                    ob.wlasciwosci["plik"] = rel.get(atr(x, "r:embed") or atr(x, "r:id"), ("", "", False))[1]
                    self.z.uwaga(ob, CZESCIOWY, "obrazu nie odczytano" if typ == "Obraz" else "wykresu nie odczytano (jego dane są zwykle w komórkach)")


def czytaj(p):
    """Zwraca (zbiór, spis do bilansu, powód niekompletności)."""
    z = ZbiorBiuro("biuro (lxml)", etree.__version__, jednostki={"nazwa": None}, metadane=p.metadane())
    return _Skoroszyt(p, z).czytaj()
