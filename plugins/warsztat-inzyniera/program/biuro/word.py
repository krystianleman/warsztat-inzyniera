"""DOCX: akapity, tabele, nagłówki i stopki, przypisy, pola tekstowe, komentarze i śledzone zmiany, wprost z XML."""
import collections
import re

from lxml import etree

from biuro.model import ZbiorBiuro
from biuro.pakiet import atr, dziecko, litery, nazwa, przejdz, wlaczony
from rdzen.model import CZESCIOWY, NIEPEWNY
from rdzen.narzedzia import BladCzytnika

ZMIANY = {"w:ins": "Wstawiono", "w:del": "Usunięto", "w:moveFrom": "Przeniesiono stąd", "w:moveTo": "Przeniesiono tutaj"}
USUWA = ("w:del", "w:moveFrom")
CZESCI = {"header": "nagłówek strony", "footer": "stopka strony", "footnotes": "przypis", "endnotes": "przypis końcowy", "comments": "komentarz"}
KORZENIE = ("w:document", "w:hdr", "w:ftr", "w:footnotes", "w:endnotes", "w:comments")
ZMIANY_WYGLADU = {"w:rPrChange", "w:pPrChange", "w:tblPrChange", "w:tcPrChange", "w:trPrChange", "w:sectPrChange", "w:tblGridChange", "w:numberingChange", "w:tblPrExChange"}
BEZ_TRESCI = re.compile(r"w:(bookmark\w*|proofErr|perm\w+|lastRenderedPageBreak|comment\w+|\w*Ref|(continuationS|s)eparator|move(From|To)Range\w+|customXml(Ins|Del|Move)\w+"
                        r"|softHyphen|sectPr|tblPr|tblGrid|trPr|tcPr|tblPrEx|sdtPr|sdtEndPr|rPr|pPr|dayShort|monthShort|yearShort|dayLong|monthLong|yearLong|pgNum)")


def _dzieci(e):
    """Dzieci elementu; z zapisu alternatywnego tylko pierwszy wariant, bo zapasowy powtarza tę samą treść."""
    for x in e:
        n = nazwa(x.tag)
        if n == "mc:AlternateContent":
            w = dziecko(x, "mc:Choice")
            w = w if w is not None else dziecko(x, "mc:Fallback")
            if w is not None:
                yield from _dzieci(w)
        elif n:
            yield n, x


def spis(p):
    """Akapity i znaki policzone osobnym czytnikiem XML we wszystkich częściach z treścią, także niepowiązanych."""
    ile, znaki, glebokosc = 0, 0, 0
    for n in p.nazwy.values():
        if not re.fullmatch(r"(?i)word[/\\][^/\\]+\.xml", n) and n.lower() != p.glowna.lower():
            continue
        stos, wybrane, pomin, w_t = [], [], 0, 0

        def start(t, a):
            nonlocal ile, pomin, w_t
            if not stos and t not in KORZENIE:
                raise _Inna
            rodzic = stos[-1] if stos else ""
            stos.append(t)
            if t == "mc:AlternateContent":
                wybrane.append(False)
            if pomin:
                pomin += 1
            elif rodzic == "mc:AlternateContent" and t in ("mc:Choice", "mc:Fallback"):
                if wybrane[-1]:
                    pomin = 1
                wybrane[-1] = True
            if not pomin:
                ile += t == "w:p"
                w_t += t in ("w:t", "w:delText", "m:t")

        def koniec(t):
            nonlocal pomin, w_t
            stos.pop()
            if t == "mc:AlternateContent":
                wybrane.pop()
            if pomin:
                pomin -= 1
            elif t in ("w:t", "w:delText", "m:t"):
                w_t -= 1

        def dane(d):
            nonlocal znaki
            if w_t and not pomin:
                znaki += len(d)
        try:
            with p.z.open(n) as f:
                przejdz(f, start, koniec, dane)
        except _Inna:
            pass
        except Exception:
            return None, None  # uszkodzona część; powód zgłasza czytnik
    return ile, znaki


class _Inna(Exception):
    """Część bez treści dokumentu, np. style."""


class _Styl:
    def __init__(self, p, pow_):
        self.s, self.domyslny = {}, ""
        cel = next((c for t, c, z in pow_ if t == "styles" and not z), None)
        for e in (p.xml(cel) if cel and p.jest(cel) else ()):
            if nazwa(e.tag) == "w:style":
                i = atr(e, "w:styleId", "")
                self.s[i] = e
                if atr(e, "w:type") == "paragraph" and atr(e, "w:default") in ("1", "true"):
                    self.domyslny = i

    def nazwa(self, i):
        n = dziecko(self.s[i], "w:name") if i in self.s else None
        return atr(n, "w:val", i) if n is not None else i

    def szukaj(self, i, f):
        """Pierwsza znana wartość w łańcuchu dziedziczenia stylu."""
        byly = set()
        while i in self.s and i not in byly:
            byly.add(i)
            w = f(self.s[i])
            if w is not None:
                return w
            b = dziecko(self.s[i], "w:basedOn")
            i = atr(b, "w:val") if b is not None else None
        return None


def _poziom(ppr):
    x = dziecko(ppr, "w:outlineLvl") if ppr is not None else None
    v = atr(x, "w:val", "") if x is not None else ""
    return int(v) if v.isdigit() else None


class _Akapit:
    """Treść jednego akapitu w kawałkach: (tekst, numer zmiany albo None, czy ukryty)."""

    def __init__(self):
        self.kawalki, self.zmiany, self.pola, self.lacza, self.uwagi, self.cechy = [], [], [], [], [], {}
        self.komentarze, self.osadzone, self.ramki = [], [], []

    def tekst(self):
        return "".join(t for t, z, _ in self.kawalki if z is None or self.zmiany[z][0] not in USUWA)

    def surowy(self):
        wy = []
        for t, z, _ in self.kawalki:
            znak = "" if z is None else "-" if self.zmiany[z][0] in USUWA else "+"
            wy.append(f"[{znak}{t}{znak}]" if znak and t else t)
        return "".join(wy)


class _Czytnik:
    def __init__(self, p, z):
        self.p, self.z = p, z
        self.akapitow = self.znakow = self.pustych = self.list = self.wyglad = 0
        self.zmian = collections.Counter()
        self.nieznane, self.miejsca_kom, self.sekcje = collections.Counter(), {}, {}
        self.rozdzialy = []
        self.styl = _Styl(p, p.powiazania(p.glowna).values())

    # --- części pakietu ---
    def czytaj(self):
        p, z = self.p, self.z
        pow_ = p.powiazania(p.glowna)
        cialo = dziecko(p.xml(p.glowna), "w:body")
        if cialo is None:
            raise BladCzytnika("plik jest uszkodzony: dokument nie ma treści (w:body)")
        self.rel = pow_
        self.blok(cialo, "", "treść")
        niepelny, gotowe = "", set()
        for i, (rodzaj, cel, zewn) in pow_.items():
            if rodzaj not in CZESCI or zewn or cel in gotowe:
                continue
            gotowe.add(cel)
            skrot = cel.rpartition("/")[2].removesuffix(".xml")
            try:
                korzen, self.rel = p.xml(cel), p.powiazania(cel)
            except BladCzytnika as e:
                z.zglos("nieodczytany", f"{CZESCI[rodzaj]}: {e}", typ="CZĘŚĆ", uchwyt=skrot)
                niepelny = f"uszkodzona część {cel}"
                continue
            if rodzaj in ("header", "footer"):
                self.rozdzialy = []
                self.blok(korzen, skrot + "/", CZESCI[rodzaj] + (f" ({', '.join(self.sekcje[i])})" if i in self.sekcje else " (nieużywana w żadnej sekcji)"))
            else:
                self.wpisy(korzen, rodzaj)
        for (typ, _), n in self.nieznane.items():
            z.zglos("ostrzeżenie", f"nieznany element {typ} bez tekstu; pominięty", typ="ELEMENT", ile=n)
        self.uwagi_koncowe()
        return niepelny

    def uwagi_koncowe(self):
        z = self.z
        if self.zmian:
            z.zglos("ostrzeżenie", "dokument ma niezatwierdzone zmiany (" + ", ".join(f"{ZMIANY[k].lower()}: {n}" for k, n in self.zmian.items())
                    + "); pole tekst pokazuje stan po ich przyjęciu, tekst_surowy oba stany: [+wstawione+] i [-usunięte-]", typ="ŚLEDZONE ZMIANY", ile=self.zmian.total())
        if self.wyglad:
            z.zglos("informacja", "śledzone zmiany samego wyglądu (czcionka, odstępy); treści nie zmieniają", typ="ŚLEDZONE ZMIANY", ile=self.wyglad)
        if self.pustych:
            z.zglos("informacja", "puste akapity: policzone w numeracji, ale niewypisane", typ="Akapit", ile=self.pustych)
        if self.list:
            z.zglos("ostrzeżenie", "punkty list numerowanych i wypunktowanych: numer („1.2”, „§ 3”, „a)”) nadaje Word przy wyświetlaniu, w pliku go nie ma, więc nie ma go też w wyniku",
                    typ="LISTA", ile=self.list)

    def wpisy(self, korzen, rodzaj):
        """Przypisy i komentarze: jeden wpis to jeden obiekt."""
        rozw = self._rozwiazane() if rodzaj == "comments" else {}
        for n, e in _dzieci(korzen):
            i = atr(e, "w:id", "?")
            adres = {"footnotes": f"przypis {i}", "endnotes": f"przypis końcowy {i}", "comments": f"komentarz {i}"}[rodzaj]
            typ = {"footnotes": "Przypis", "endnotes": "Przypis końcowy", "comments": "Komentarz"}[rodzaj]
            ob = self.zlozony(e, adres, typ, CZESCI[rodzaj], zachowaj=rodzaj == "comments")
            if ob is None:
                continue
            if rodzaj == "comments":
                ob.wlasciwosci = {**{k: v for k, v in (("autor", atr(e, "w:author")), ("data", atr(e, "w:date"))) if v}, **ob.wlasciwosci}
                ob.rodzic = self.miejsca_kom.get(i, "")
                if not ob.rodzic:
                    self.z.uwaga(ob, NIEPEWNY, "komentarz nie wskazuje miejsca w dokumencie")
                ids = [atr(a, "w14:paraId") for a in e.iter() if nazwa(a.tag) == "w:p"]
                if ids and ids[-1] in rozw:
                    ob.wlasciwosci["rozwiązany"] = rozw[ids[-1]]

    def _rozwiazane(self):
        cel = next((c for t, c, _ in self.p.powiazania(self.p.glowna).values() if t == "commentsExtended"), None)
        try:
            return {atr(e, "w15:paraId"): atr(e, "w15:done", "0") in ("1", "true") for e in self.p.xml(cel)} if cel else {}
        except BladCzytnika as e:
            self.z.zglos("ostrzeżenie", str(e), typ="CZĘŚĆ")
            return {}

    # --- bloki: akapity i tabele ---
    def blok(self, e, prefiks, miejsce, licznik=None):
        licznik = licznik if licznik is not None else collections.Counter()
        for n, x in _dzieci(e):
            if n == "w:p":
                licznik["ak"] += 1
                self.akapit(x, f"{prefiks}ak. {licznik['ak']}", miejsce)
            elif n == "w:tbl":
                licznik["tab"] += 1
                self.tabela(x, f"{prefiks}tab. {licznik['tab']}", miejsce)
            elif n == "w:sectPr":
                self.sekcja(x)
            elif n == "w:altChunk":
                self.obcy(f"{prefiks}wstawka {atr(x, 'r:id', '?')}", miejsce, "Wstawiony plik", "treść dołączonego pliku (HTML, RTF lub DOCX) nie jest odczytana")
            elif not BEZ_TRESCI.fullmatch(n):
                self.blok(x, prefiks, miejsce, licznik)  # w:sdt, w:customXml, w:ins i inne opakowania

    def obcy(self, adres, miejsce, typ, powod, **wl):
        ob = self.z.dodaj(adres, typ, "", miejsce, wlasciwosci={k: v for k, v in wl.items() if v}, tekst=" ".join(dict.fromkeys(v for v in wl.values() if v)) or None)
        self.z.uwaga(ob, CZESCIOWY, powod)

    def sekcja(self, e):
        self.nr_sekcji = getattr(self, "nr_sekcji", 0) + 1
        for n, x in _dzieci(e):
            if n in ("w:headerReference", "w:footerReference"):
                rodzaj = {"first": "pierwsza strona", "even": "strony parzyste"}.get(atr(x, "w:type"), "wszystkie strony")
                self.sekcje.setdefault(atr(x, "r:id"), []).append(f"sekcja {self.nr_sekcji}: {rodzaj}")
            self.wyglad += n in ZMIANY_WYGLADU

    def akapit(self, e, adres, miejsce):
        a = self.tresc(e)
        styl, poziom = a.cechy.pop("styl"), a.cechy.pop("poziom")
        t = a.tekst()
        if poziom is not None and t.strip() and miejsce == "treść":
            self.rozdzialy = self.rozdzialy[:poziom] + [""] * (poziom - len(self.rozdzialy)) + [" ".join(t.split())]
        elif self.rozdzialy and miejsce == "treść":
            a.cechy["rozdział"] = " > ".join(x for x in self.rozdzialy if x)
        if t.strip() or a.surowy().strip():
            ob = self.z.dodaj(adres, "Akapit" if poziom is None else "Nagłówek", self.styl.nazwa(styl), miejsce, tekst=t)
            if poziom is not None:
                ob.wlasciwosci["poziom"] = poziom + 1
            self.opisz(ob, [a])
        else:
            self.pustych += 1
        self.dodatki(a, adres, miejsce)

    def zlozony(self, e, adres, typ, miejsce, zachowaj=False):
        """Komórka, przypis lub komentarz: akapity razem w jednym obiekcie, tabele i ramki jako osobne obiekty. None, gdy pusty."""
        akapity, licznik = [], collections.Counter()

        def idz(x):
            for n, y in _dzieci(x):
                if n == "w:p":
                    akapity.append(self.tresc(y))
                elif n == "w:tbl":
                    licznik["tab"] += 1
                    self.tabela(y, f"{adres}/tab. {licznik['tab']}", miejsce)
                elif n == "w:altChunk":
                    self.obcy(f"{adres}/wstawka", miejsce, "Wstawiony plik", "treść dołączonego pliku (HTML, RTF lub DOCX) nie jest odczytana")
                elif not BEZ_TRESCI.fullmatch(n):
                    idz(y)
        idz(e)
        ob = None
        if zachowaj or any(a.surowy().strip() for a in akapity):
            styl = next((a.cechy["styl"] for a in akapity if a.surowy().strip()), "")
            ob = self.z.dodaj(adres, typ, self.styl.nazwa(styl), miejsce, tekst="\n".join(a.tekst() for a in akapity))
            if self.rozdzialy and miejsce == "treść":
                ob.wlasciwosci["rozdział"] = " > ".join(x for x in self.rozdzialy if x)
            for a in akapity:
                a.cechy.pop("styl")
                a.cechy.pop("poziom")
            self.opisz(ob, akapity)
        else:
            self.pustych += len(akapity)
        razem = _Akapit()
        for a in akapity:
            razem.osadzone += a.osadzone
            razem.ramki += a.ramki
            razem.komentarze += a.komentarze
        self.dodatki(razem, adres, miejsce)
        return ob

    def opisz(self, ob, akapity):
        """Właściwości wspólne i osobne obiekty zmian."""
        w = ob.wlasciwosci
        for a in akapity:
            for k, v in a.cechy.items():
                w.setdefault(k, v)
            for k, v in (("pola", a.pola), ("łącza", a.lacza)):
                if v:
                    w.setdefault(k, []).extend(v)
            for status, powod in a.uwagi:
                self.z.uwaga(ob, status, powod)
        kaw = [k for a in akapity for k in a.kawalki if k[0].strip()]
        ukryte = [t for t, _, u in kaw if u]
        if ukryte:
            ob.ukryty = len(ukryte) == len(kaw)
            w["niewidoczny"] = "tekst ukryty" if ob.ukryty else "część tekstu ukryta: " + " | ".join(ukryte)
        if any(a.zmiany for a in akapity):
            ob.tekst_surowy = "\n".join(a.surowy() for a in akapity)
            if not ob.tekst.strip():
                w["zmiana"] = "cała treść usunięta w śledzonych zmianach"
            elif ob.tekst_surowy != ob.tekst:
                w["NIEZATWIERDZONA ZMIANA"] = ob.tekst_surowy  # przy samym akapicie, bo osobnej listy zmian łatwo nie zauważyć
            nr = 0
            for a in akapity:
                for i, (rodzaj, autor, data) in enumerate(a.zmiany):
                    t = "".join(k[0] for k in a.kawalki if k[1] == i)
                    if t:
                        nr += 1
                        self.zmian[rodzaj] += 1
                        self.z.dodaj(f"{ob.uchwyt}/zmiana {nr}", ZMIANY[rodzaj], ob.warstwa, ob.miejsce, tekst=t, rodzic=ob.uchwyt,
                                     wlasciwosci={k: v for k, v in (("autor", autor), ("data", data)) if v})

    def dodatki(self, a, adres, miejsce):
        for i in a.komentarze:
            self.miejsca_kom.setdefault(i, adres)
        for nr, (typ, powod, wl) in enumerate(a.osadzone, 1):
            self.obcy(f"{adres}/{typ.lower()} {nr}", miejsce, typ, powod, **wl)
        for nr, r in enumerate(a.ramki, 1):
            self.blok(r, f"{adres}/pole tekstowe {nr}/", f"pole tekstowe ({miejsce})")

    def tabela(self, e, adres, miejsce):
        tab = self.z.dodaj(adres, "Tabela", "", miejsce)
        wiersze, scalone, kolumn = 0, {}, 0

        def wiersz(tr):
            nonlocal wiersze, kolumn
            wiersze += 1
            pr = dziecko(tr, "w:trPr")
            zmiana = next((ZMIANY[n] for n in ("w:del", "w:ins") if dziecko(pr, n) is not None), "") if pr is not None else ""
            przed = dziecko(pr, "w:gridBefore") if pr is not None else None
            kol = int(atr(przed, "w:val", "0")) if przed is not None else 0

            def komorki(x):
                nonlocal kol
                for n, y in _dzieci(x):
                    if n != "w:tc":
                        if not BEZ_TRESCI.fullmatch(n):
                            komorki(y)
                        continue
                    tcpr = dziecko(y, "w:tcPr")
                    sp = dziecko(tcpr, "w:gridSpan") if tcpr is not None else None
                    szer = max(int(atr(sp, "w:val", "1")), 1) if sp is not None else 1
                    vm = dziecko(tcpr, "w:vMerge") if tcpr is not None else None
                    ad = f"{adres}!{litery(kol + 1)}{wiersze}"
                    ob = self.zlozony(y, ad, "Komórka", miejsce)
                    ciag = vm is not None and atr(vm, "w:val", "continue") == "continue"
                    if ciag and kol in scalone:
                        gora = scalone[kol]
                        gora["scalenie"] = f"{gora['_od']}:{litery(kol + szer)}{wiersze}"
                        if ob:
                            self.z.uwaga(ob, NIEPEWNY, "komórka jest przykryta scaleniem w pionie, a ma własną treść (w Wordzie jej nie widać)")
                    else:
                        scalone.pop(kol, None)
                        if ob or vm is not None:
                            wl = ob.wlasciwosci if ob else {}
                            wl["_od"] = f"{litery(kol + 1)}{wiersze}"
                            if szer > 1:
                                wl["scalenie"] = f"{wl['_od']}:{litery(kol + szer)}{wiersze}"
                            czyste.append(wl)
                            if vm is not None:
                                scalone[kol] = wl
                    if ob:
                        ob.rodzic = adres
                        if zmiana:
                            ob.wlasciwosci["wiersz w śledzonych zmianach"] = zmiana.lower()
                    kol += szer
            komorki(tr)
            kolumn = max(kolumn, kol)
        czyste = []

        def idz(x):
            for n, y in _dzieci(x):
                if n == "w:tr":
                    wiersz(y)
                elif not BEZ_TRESCI.fullmatch(n):
                    idz(y)
        idz(e)
        for w in czyste:
            w.pop("_od", None)
        tab.geometria = {"wierszy": wiersze, "kolumn": kolumn}

    # --- treść akapitu ---
    def tresc(self, e):
        self.akapitow += 1
        a = _Akapit()
        ppr = dziecko(e, "w:pPr")
        st = dziecko(ppr, "w:pStyle") if ppr is not None else None
        a.cechy["styl"] = styl = atr(st, "w:val", "") if st is not None else self.styl.domyslny
        poziom = _poziom(ppr)
        if poziom is None:
            poziom = self.styl.szukaj(styl, lambda s: _poziom(dziecko(s, "w:pPr")))
        if poziom is None:
            m = re.fullmatch(r"(?i)(?:heading|nagłówek) ([1-9])", self.styl.nazwa(styl))
            poziom = int(m[1]) - 1 if m else None
        a.cechy["poziom"] = poziom if poziom is not None and poziom < 9 else None  # 9 = tekst podstawowy
        lista = dziecko(ppr, "w:numPr") if ppr is not None else None
        if lista is None:
            lista = self.styl.szukaj(styl, lambda s: dziecko(s, "w:pPr", "w:numPr"))
        if lista is not None:
            num, lvl = dziecko(lista, "w:numId"), dziecko(lista, "w:ilvl")
            if num is None or atr(num, "w:val") != "0":  # 0 = numeracja zdjęta
                a.cechy["poziom listy"] = int(atr(lvl, "w:val", "0")) + 1 if lvl is not None else 1
                self.list += 1
        if ppr is not None:
            for x in ppr.iter(etree.Element):
                self.wyglad += nazwa(x.tag) in ZMIANY_WYGLADU
            s = dziecko(ppr, "w:sectPr")
            if s is not None:
                self.sekcja(s)
            znak = dziecko(ppr, "w:rPr")
            for n in ZMIANY if znak is not None else ():
                if dziecko(znak, n) is not None:
                    a.cechy["znak końca akapitu"] = ZMIANY[n].lower()
        ukryty = self.styl.szukaj(styl, lambda s: wlaczony(dziecko(s, "w:rPr"), "w:vanish"))
        self._pole = []
        self.bieg(e, a, None, bool(ukryty))
        return a

    def bieg(self, e, a, zmiana, ukryty):
        def dodaj(t):
            if t:
                a.kawalki.append((t, zmiana, ukryty))
        for n, x in _dzieci(e):
            if n in ("w:t", "w:delText"):
                t = x.text or ""
                self.znakow += len(t)
                dodaj(t)
            elif n == "w:r":
                pr = dziecko(x, "w:rPr")
                u = wlaczony(pr, "w:vanish")
                if u is None and pr is not None and dziecko(pr, "w:rStyle") is not None:
                    u = self.styl.szukaj(atr(dziecko(pr, "w:rStyle"), "w:val"), lambda s: wlaczony(dziecko(s, "w:rPr"), "w:vanish"))
                self.wyglad += dziecko(pr, "w:rPrChange") is not None if pr is not None else 0
                self.bieg(x, a, zmiana, ukryty if u is None else u)
            elif n in ZMIANY:
                z = (n, atr(x, "w:author", ""), atr(x, "w:date", ""))
                if not (a.zmiany and a.zmiany[-1] == z and a.kawalki and a.kawalki[-1][1] == len(a.zmiany) - 1):
                    a.zmiany.append(z)  # kolejne kawałki tej samej zmiany są jedną zmianą
                nr = len(a.zmiany) - 1
                # Usunięcie wewnątrz wstawienia (i odwrotnie) znika z tekstu, więc „usunięto” ma pierwszeństwo.
                self.bieg(x, a, zmiana if zmiana is not None and a.zmiany[zmiana][0] in USUWA else nr, ukryty)
            elif n in ("w:tab", "w:ptab"):
                dodaj("\t")
            elif n in ("w:br", "w:cr"):
                dodaj("\n")
            elif n == "w:noBreakHyphen":
                dodaj("-")
            elif n == "w:sym":
                dodaj(f"[symbol {atr(x, 'w:font', '?')} {atr(x, 'w:char', '?')}]")
                a.uwagi.append((NIEPEWNY, "znak z czcionki symbolicznej (np. pole wyboru, strzałka): w tekście jest nazwa czcionki i kod, nie wygląd"))
            elif n in ("w:instrText", "w:delInstrText"):
                if self._pole:
                    self._pole[-1] += x.text or ""
            elif n == "w:fldChar":
                self.znacznik_pola(x, a, dodaj)
            elif n == "w:fldSimple":
                a.pola.append(" ".join(atr(x, "w:instr", "").split()))
                self.bieg(x, a, zmiana, ukryty)
            elif n == "w:hyperlink":
                cel = self.rel.get(atr(x, "r:id"), ("", "", False))[1] or atr(x, "w:anchor", "")
                if cel:
                    a.lacza.append(cel)
                self.bieg(x, a, zmiana, ukryty)
            elif n == "w:footnoteReference":
                dodaj(f"[przypis {atr(x, 'w:id')}]")
            elif n == "w:endnoteReference":
                dodaj(f"[przypis końcowy {atr(x, 'w:id')}]")
            elif n == "w:commentReference":
                a.komentarze.append(atr(x, "w:id"))
            elif n in ("m:oMath", "m:oMathPara"):
                zn = [y.text or "" for y in x.iter(etree.Element) if nazwa(y.tag) == "m:t"]
                self.znakow += sum(map(len, zn))
                dodaj("[równanie: " + " ".join(zn) + "]")
                a.uwagi.append((CZESCIOWY, "równanie: wypisano jego znaki po kolei, bez ułamków, potęg i indeksów"))
            elif n in ("w:drawing", "w:pict", "w:object"):
                self.rysunek(x, a)
            elif n == "w:sdt":
                if wlaczony(dziecko(x, "w:sdtPr"), "w:showingPlcHdr"):
                    a.uwagi.append((NIEPEWNY, "niewypełnione pole formularza: tekst jest podpowiedzią, nie treścią"))
                self.bieg(x, a, zmiana, ukryty)
            elif n == "w:subDoc":
                a.osadzone.append(("Dokument podrzędny", "treść dokumentu podrzędnego jest w osobnym pliku; tutaj jej nie odczytano", {"plik": self.rel.get(atr(x, "r:id"), ("", "", False))[1]}))
            elif BEZ_TRESCI.fullmatch(n):
                continue
            elif len(x):
                self.bieg(x, a, zmiana, ukryty)
            elif n not in ("w:sdtContent", "w:smartTag", "w:customXml"):
                self.nieznane[n, ""] += 1

    def znacznik_pola(self, x, a, dodaj):
        rodzaj = atr(x, "w:fldCharType")
        if rodzaj == "begin":
            self._pole.append("")
            ff = dziecko(x, "w:ffData")
            wybor, lista = (dziecko(ff, "w:checkBox"), dziecko(ff, "w:ddList")) if ff is not None else (None, None)
            if wybor is not None:
                z = wlaczony(wybor, "w:checked")
                dodaj("[x]" if (z if z is not None else wlaczony(wybor, "w:default")) else "[ ]")
            if lista is not None:
                poz = [atr(y, "w:val", "") for n, y in _dzieci(lista) if n == "w:listEntry"]
                w = dziecko(lista, "w:result")
                w = w if w is not None else dziecko(lista, "w:default")
                i = int(atr(w, "w:val", "0")) if w is not None else 0
                dodaj(f"[wybór: {poz[i] if i < len(poz) else '?'}]")
        elif rodzaj == "end" and self._pole:
            kod = " ".join(self._pole.pop().split())
            if kod:
                a.pola.append(kod)

    def rysunek(self, e, a):
        """Obrazy, wykresy, obiekty osadzone i pola tekstowe wewnątrz rysunku."""
        opis, znal = {}, []

        def idz(x):
            for n, y in _dzieci(x):
                if n == "wp:docPr":
                    opis.update({"opis": atr(y, "descr"), "tytuł": atr(y, "title")})
                elif n == "w:txbxContent":
                    a.ramki.append(y)
                    continue
                elif n == "a:txBody":  # napis w samym rysunku, poza polem tekstowym Worda
                    t = " ".join("".join(q.text or "" for q in ak.iter(etree.Element) if nazwa(q.tag) == "a:t") for ak in y if nazwa(ak.tag) == "a:p").strip()
                    if t:
                        a.kawalki.append((f"[tekst rysunku: {t}]", None, False))
                    continue
                elif n in ("a:blip", "v:imagedata"):
                    cel = self.rel.get(atr(y, "r:embed") or atr(y, "r:id") or atr(y, "r:link"), ("", "", False))[1]
                    znal.append(("Obraz", "obraz w dokumencie: jego treści (np. skanu, zdjęcia, pieczątki) nie odczytano", {"plik": cel}))
                elif n == "w:control":
                    znal.append(("Kontrolka formularza", "zawartości kontrolki ActiveX nie odczytano", {"nazwa": atr(y, "w:name")}))
                elif n == "c:chart":
                    znal.append(("Wykres", "wykresu nie odczytano", {}))
                elif n == "dgm:relIds":
                    znal.append(("SmartArt", "tekstu w grafice SmartArt nie odczytano", {}))
                elif n == "o:OLEObject":
                    znal[:] = [w for w in znal if w[0] != "Obraz"]  # obraz to tylko podgląd obiektu
                    znal.append(("Obiekt osadzony", "treści osadzonego pliku nie odczytano", {"program": atr(y, "ProgID"), "plik": self.rel.get(atr(y, "r:id"), ("", "", False))[1]}))
                elif n == "v:textpath" and atr(y, "string"):
                    a.kawalki.append((f"[napis ozdobny: {atr(y, 'string')}]", None, False))
                idz(y)
        idz(e)
        a.osadzone += [(t, p, {**w, **{k: v for k, v in opis.items() if v}}) for t, p, w in znal]


def czytaj(p):
    """Zwraca (zbiór, spis do bilansu, powód niekompletności)."""
    z = ZbiorBiuro("biuro (lxml)", etree.__version__, jednostki={"nazwa": None}, metadane=p.metadane(),
                   uklad="jeden obiekt to akapit, komórka tabeli, przypis, komentarz albo śledzona zmiana")
    c = _Czytnik(p, z)
    niepelny = c.czytaj()
    ak, zn = spis(p)
    inne = [n for n in p.nieczytane() if not re.search(r"(?i)/(media|theme|charts|embeddings|diagrams)/|/(settings|webSettings|fontTable|numbering|stylesWithEffects|people|commentsIds|commentsExtensible)\.xml$|^docProps/", n)]
    if inne:
        z.zglos("informacja", "części pakietu, których moduł nie czyta: " + ", ".join(inne[:20]) + (" …" if len(inne) > 20 else ""), typ="CZĘŚĆ", ile=len(inne))
    if not z.obiekty:
        z.zglos("informacja", "dokument jest pusty", typ="PLIK")
    return z, {"akapity": (ak, c.akapitow), "znaki": (zn, c.znakow)} if ak is not None else {"akapity": None}, niepelny
