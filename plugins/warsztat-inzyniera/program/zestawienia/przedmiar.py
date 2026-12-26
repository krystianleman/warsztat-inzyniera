"""Przedmiar z rysunku CAD i modelu IFC: sztuki, długości, pola i ilości z numerami obiektów oraz rozliczeniem pominiętych."""
import collections
import math
from dataclasses import dataclass, field
from decimal import Decimal

from cad.kontrola.jednostki import METRY, NAZWY
from rdzen import wynik as rw
from rdzen.bilans import zamknij
from rdzen.model import NIEPEWNY, ODCZYTANY, STRUKTURA, Obiekt, Zbior
from rdzen.policz import JEDNOSTKI
from rdzen.zapis import Arkusz
from zestawienia import wspolne
from zestawienia.geometria import LICZONE, LIMIT_PAR, nalozone, zmierz
from zestawienia.wspolne import Blad, dec, przelicz, slad, zaokr

SZTUKI, ZAGN, DLUGOSC, POLE = "sztuki", "sztuki w innych blokach", "długość", "pole"
LIMIT_ZAGN = 200_000
OPISY = {"TEXT", "MTEXT", "ATTDEF", "DIMENSION", "ARC_DIMENSION", "LEADER", "MULTILEADER", "MLEADER", "TOLERANCE", "ACAD_TABLE"}
BEZ_MIARY = {**dict.fromkeys(OPISY, "opis, wymiar lub tabela: nie jest elementem przedmiaru"), **dict.fromkeys(("XLINE", "RAY"), "linia konstrukcyjna bez końca"),
             "VIEWPORT": "rzutnia", "POINT": "punkt: bez długości i pola", **dict.fromkeys(("IMAGE", "WIPEOUT", "PDFUNDERLAY", "DWFUNDERLAY", "DGNUNDERLAY"), "obraz lub podkład"),
             **dict.fromkeys(("ATTRIB", "VERTEX"), "część obiektu nadrzędnego, rozliczona razem z nim")}
NIE_ELEMENT = "nie jest elementem ani pomieszczeniem (np. projekt, kondygnacja, typ, otwór)"
BEZ_UWAGI = {*BEZ_MIARY.values(), NIE_ELEMENT}   # pominięcia, które nie są brakiem
IFC_RODZAJ = {"IfcQuantityLength": "długość", "IfcQuantityArea": "pole", "IfcQuantityVolume": "objętość", "IfcQuantityWeight": "masa", "IfcQuantityTime": "czas"}
DOCELOWE = {"długość": "m", "pole": "m2", "objętość": "m3", "masa": "kg"}


@dataclass
class Pozycja(Obiekt):
    """uchwyt = numer pozycji; typ, warstwa i miejsce jak w obiektach źródłowych."""
    wielkosc: str = ""
    nazwa: str = ""          # blok, nazwa ilości IFC
    zestaw: str = ""
    ilosc: Decimal | None = None
    jednostka: str = ""
    obiektow: int = 0
    metoda: str = ""
    zrodla: list = field(default_factory=list)
    uwagi: list = field(default_factory=list)


@dataclass
class Przedmiar(Zbior):
    parametry: dict = field(default_factory=dict)
    zrodla: list = field(default_factory=list)      # wartość każdego obiektu w każdej pozycji
    pominiete: list = field(default_factory=list)   # {uchwyt, typ, warstwa, miejsce, nazwa, wielkosc, powod}; pusta wielkość = cały obiekt
    podwojne: list = field(default_factory=list)
    atrybuty: list = field(default_factory=list)    # wstawienia według bloku i kompletu atrybutów
    kontrola: list = field(default_factory=list)    # [opis, liczba]


class Wynik(wspolne.Wynik):
    POLECENIE = "przedmiar"

    def wstep(self):
        d = self.dane
        w = [f"Pozycji przedmiaru: {len(d.obiekty)}, z obiektów źródłowych: {len({z['uchwyt'] for z in d.zrodla})}. Pominiętych wpisów: {len(d.pominiete)} (arkusz „Pominięte”, każdy z powodem)."]
        if d.podwojne:
            w.append(f"UWAGA: możliwych podwójnych policzeń: {len(d.podwojne)}. Niczego nie odjęto; sprawdź arkusz „Możliwe podwójne”.")
        return w + ["Pozycje mają różne znaczenie (np. obwód i pole tego samego obiektu, ilości netto i brutto), więc nie wolno ich dodawać do siebie."]

    def podsumowanie(self):
        return [("Plik źródłowy", self.nazwa), ("Odcisk pliku (SHA-256)", self.sha256), *((k.replace("_", " ").capitalize(), v if not isinstance(v, dict) else ", ".join(f"{a}: {b}" for a, b in v.items() if b)) for k, v in self.dane.parametry.items()),
                ("Pozycje przedmiaru", len(self.dane.obiekty)), *((k, v) for k, v in self.dane.kontrola)]

    def arkusze(self):
        d = self.dane
        kat = [("uchwyt", "Uchwyt lub GUID", 30), ("typ", "Typ", 22), ("warstwa", "Warstwa lub typ elementu", 28), ("miejsce", "Układ lub kondygnacja", 22)]

        def tab(nazwa, wiersze, pola):
            return Arkusz(nazwa, [p[1] for p in pola], ([w[p[0]] for p in pola] for w in wiersze), [p[2] for p in pola])
        a = [Arkusz("Przedmiar", ["Nr", "Wielkość", "Nazwa (blok, ilość)", "Zestaw", "Warstwa lub typ elementu", "Typ obiektu", "Układ lub kondygnacja", "Ilość", "Jednostka", "Obiektów", "Metoda", "Uwagi", "Numery obiektów źródłowych"],
                    ([o.uchwyt, o.wielkosc, o.nazwa, o.zestaw, o.warstwa, o.typ, o.miejsce, zaokr(o.ilosc, 6), o.jednostka, o.obiektow, o.metoda, "; ".join(o.uwagi), ", ".join(o.zrodla)] for o in d.obiekty),
                    [8, 20, 28, 26, 28, 22, 22, 14, 10, 10, 40, 50, 80])]
        if d.atrybuty:
            a.append(tab("Bloki i atrybuty", d.atrybuty, [("blok", "Blok", 28), ("atrybuty", "Atrybuty", 60), ("ilosc", "Sztuk", 9), ("uchwyty", "Uchwyty wstawień", 60)]))
        return [*a, tab("Obiekty źródłowe", d.zrodla, [("pozycja", "Pozycja", 8), *kat, ("wielkosc", "Wielkość", 20), ("nazwa", "Nazwa", 26), ("wartosc", "Wartość", 16), ("jednostka", "Jednostka", 10),
                                                      ("w_pliku", "W jednostce pliku", 18), ("metoda", "Metoda", 44), ("status", "Status odczytu", 14)]),
                tab("Pominięte", d.pominiete, [*kat, ("nazwa", "Blok", 26), ("wielkosc", "Czego nie policzono", 20), ("powod", "Powód", 80)]),
                tab("Możliwe podwójne", d.podwojne, [("a", "Obiekt 1", 30), ("b", "Obiekt 2", 30), ("pozycje", "Pozycje", 16), ("wspolne", "Wspólna długość lub wartość", 16), ("jednostka", "Jednostka", 10), ("powod", "Powód", 80)]),
                Arkusz("Kontrola", ["Rozliczenie", "Liczba"], [*d.kontrola, *([f"Pominięte: {p}" + (f" ({w})" if w else ""), n] for (p, w), n in collections.Counter((x["powod"], x["wielkosc"]) for x in d.pominiete).most_common())], [100, 12])]

    def sekcje(self):
        d = self.dane
        return [(f"Pozycje ({min(len(d.obiekty), 500)} z {len(d.obiekty)})", ["Nr", "Wielkość", "Nazwa", "Warstwa lub typ", "Typ obiektu", "Miejsce", "Ilość", "Jednostka", "Obiektów"],
                 [[o.uchwyt, o.wielkosc, o.nazwa, o.warstwa, o.typ, o.miejsce, wspolne.tekst(o.ilosc), o.jednostka, o.obiektow] for o in d.obiekty[:500]], (6, 8)),
                ("Rozliczenie", ["Co", "Liczba"], d.kontrola, (1,))]


class _Budowa:
    """Zbiera wartości obiektów i pominięcia, na końcu grupuje w pozycje."""
    def __init__(self):
        self.p, self.rozliczone = Przedmiar("Warsztat przedmiar", "1"), set()

    def dodaj(self, o, nr, wielkosc, wartosc, jednostka, metoda, w_pliku, nazwa="", zestaw="", adres=None, **inne):
        self.rozliczone.add(nr)
        self.p.zrodla.append({"pozycja": "", "uchwyt": adres or o["uchwyt"], "typ": o["typ"], "warstwa": o["warstwa"], "miejsce": o["miejsce"], "wielkosc": wielkosc, "nazwa": nazwa, "zestaw": zestaw,
                              "wartosc": wartosc, "jednostka": jednostka, "w_pliku": w_pliku, "metoda": metoda, "status": o["status"], "atrybuty": {}, **inne})
        return self.p.zrodla[-1]

    def pomin(self, o, nr, powod, wielkosc="", adres=None):
        self.rozliczone.add(nr)
        self.p.pominiete.append({"uchwyt": adres or o["uchwyt"], "typ": o["typ"], "warstwa": o["warstwa"], "miejsce": o["miejsce"], "wielkosc": wielkosc, "powod": powod,
                                 "nazwa": _nazwa_bloku(o.get("geometria") or {}) if o["typ"] == "INSERT" else ""})

    def pozycje(self):
        grupy = {}
        for z in self.p.zrodla:
            grupy.setdefault(tuple(z[k] for k in ("wielkosc", "nazwa", "zestaw", "warstwa", "typ", "miejsce", "jednostka")) + (z.get("zrodlo", ""),), []).append(z)
        for k in sorted(grupy, key=lambda k: [str(x).lower() for x in k]):
            g = grupy[k]
            nr = f"P{len(self.p.obiekty) + 1}"
            for z in g:
                z["pozycja"] = nr
            poz = Pozycja(nr, k[4], k[3], k[5], wielkosc=k[0], nazwa=k[1], zestaw=k[2], jednostka=k[6], ilosc=sum((z["wartosc"] for z in g), Decimal(0)), obiektow=len({z["uchwyt"] for z in g}),
                          metoda="; ".join(dict.fromkeys(z["metoda"] for z in g)), zrodla=list(dict.fromkeys(z["uchwyt"] for z in g)))
            poz.tekst = " ".join(filter(None, (k[1], k[3])))
            self.p.obiekty.append(poz)
            st = collections.Counter(z["status"] for z in g if z["status"] != ODCZYTANY)
            if st:
                self.uwaga(poz, "obiekty odczytane niepewnie lub częściowo: " + ", ".join(f"{a}: {b}" for a, b in st.items()))
            for u in dict.fromkeys(z["uwaga"] for z in g if z.get("uwaga")):
                self.uwaga(poz, u, NIEPEWNY if k[7] else ODCZYTANY)

    def uwaga(self, poz, powod, status=ODCZYTANY):
        poz.uwagi.append(powod)
        if status == NIEPEWNY:
            poz.status = NIEPEWNY
            self.p.zglos("niepewny", powod, poz)

    def podwojne(self, a, b, wspolne_, jednostka, powod):
        self.p.podwojne.append({"a": a, "b": b, "pozycje": "", "wspolne": wspolne_, "jednostka": jednostka, "powod": powod})

    def zamknij(self, d, wszystkich, opis, parametry):
        p = self.p
        gdzie = collections.defaultdict(dict)
        for z in p.zrodla:
            gdzie[z["uchwyt"]][z["pozycja"]] = None
        for x in p.podwojne:
            x["pozycje"] = ", ".join({**gdzie[x["a"]], **gdzie[x["b"]]})
        for (powod, w, typ, warstwa), n in collections.Counter((x["powod"], x["wielkosc"], x["typ"], x["warstwa"]) for x in p.pominiete).items():
            p.zglos("informacja" if powod in BEZ_UWAGI else "ostrzeżenie", f"nie policzono{' (' + w + ')' if w else ''}: {powod}", typ=typ, warstwa=warstwa, ile=n)
        if p.podwojne:
            p.zglos("ostrzeżenie", "możliwe podwójne policzenie; lista w arkuszu „Możliwe podwójne”, niczego nie odjęto", typ="KONTROLA", ile=len(p.podwojne))
        if not d["dane"]["bilans"].get("zgodny"):
            p.zglos("ostrzeżenie", "odczyt pliku źródłowego jest niepełny (bilans się nie zgadza), więc przedmiar też może być niepełny", typ="PLIK")
        p.kontrola.insert(0, [opis, wszystkich])
        p.kontrola.insert(1, ["w tym rozliczone (policzone albo pominięte z powodem)", len(self.rozliczone)])
        p.parametry = {"źródło": slad(d), **parametry}
        zamknij(p, {opis: (wszystkich, len(self.rozliczone))}, "numer")
        return Wynik(d["plik"], rw.teraz(), d["sha256"], p, "PRZEDMIAR")


def przedmiar(d, uklad=None, jednostka=(), skala=None, ukryte=False, tolerancja=Decimal("0.001")):
    """d: wynik odczytu CAD albo IFC. jednostka: ["mm"] dla CAD, ["długość=mm", ...] dla IFC. tolerancja: w metrach, tylko do szukania nałożonych obiektów."""
    if d["modul"] == "cad":
        return _cad(d, uklad, list(jednostka), skala, ukryte, tolerancja)
    if d["modul"] == "bim":
        if uklad or skala or ukryte:
            raise Blad("--uklad, --skala i --z-ukrytymi dotyczą tylko rysunku CAD")
        return _ifc(d, list(jednostka))
    raise Blad(f"przedmiar robi się z rysunku CAD albo modelu IFC, a to jest {d['format']} (moduł {d['modul']})")


# --- CAD ---
def _jednostka_cad(r, podane):
    """(metrów w jednostce rysunku, opis)."""
    kod = r["jednostki"].get("kod")
    if len(podane) > 1 or podane and "=" in podane[0]:
        raise Blad("dla rysunku podaj jedną jednostkę, np. --jednostka mm")
    if podane:
        t = JEDNOSTKI["długość"]
        if podane[0] not in t:
            raise Blad(f"nieznana jednostka długości: {podane[0]}. Znane: {', '.join(t)}")
        m, plik = Decimal(t[podane[0]]), METRY.get(kod)
        w = f"1 jednostka rysunku = {podane[0]} (podał użytkownik; w pliku: {r['jednostki'].get('nazwa')})"
        return m, w, "" if not kod or plik and dec(plik) == m else f"jednostka podana przez użytkownika ({podane[0]}) jest inna niż zapisana w pliku ({r['jednostki'].get('nazwa')}); użyto podanej"
    if kod not in METRY:
        raise Blad(f"jednostka rysunku: {r['jednostki'].get('nazwa')}. Podaj ją jawnie, np. --jednostka mm (ustal ją ze znanego wymiaru)" if not kod else
                   f"jednostki „{NAZWY.get(kod, kod)}” program nie przelicza; podaj --jednostka")
    return dec(METRY[kod]), f"1 jednostka rysunku = {NAZWY[kod]} (z pliku, $INSUNITS = {kod}; niepotwierdzone)", ""


class _Widocznosc:
    def __init__(self, r):
        self.w = {x["nazwa"].lower(): x for x in r["warstwy"]}

    def powod(self, o, nad_warstwa=""):
        """(dlaczego obiektu nie widać, jego warstwa, dlaczego nie widać też zawartości bloku). Obiekt na warstwie 0 w bloku przejmuje warstwę wstawienia.
        Warstwa wyłączona, inaczej niż zamrożona, nie chowa zawartości wstawienia leżącej na innych warstwach."""
        n = nad_warstwa if nad_warstwa and o["warstwa"] == "0" else o["warstwa"]
        x = self.w.get(n.lower(), {})
        p = [(t, cala) for t, jest, cala in (("obiekt ukryty", o["ukryty"], True), (f"warstwa wyłączona: {n}", x.get("wyłączona"), False), (f"warstwa zamrożona: {n}", x.get("zamrożona"), True)) if jest]
        return ", ".join(t for t, _ in p), n, ", ".join(t for t, cala in p if cala)


def _krotnosc(g):
    s = g.get("szyk")
    return max(1, s["wiersze"]) * max(1, s["kolumny"]) if s else 1


def _cad(d, uklad, podane, skala, ukryte, tolerancja):
    r = d["dane"]
    uklady = {u["nazwa"].lower(): u for u in r["uklady"]}
    model = next((u["nazwa"] for u in r["uklady"] if u["model"]), "Model")
    u = uklady.get((uklad or model).lower())
    if u is None:
        raise Blad(f"nie ma układu „{uklad or model}”. Układy: {', '.join(x['nazwa'] for x in r['uklady']) or 'brak'}")
    if not u["model"] and skala is None:
        raise Blad(f"„{u['nazwa']}” to układ wydruku: podaj --skala, czyli ile jednostek rzeczywistych odpowiada jednej jednostce arkusza (np. 50 dla 1:50)")
    m, opis_j, sprzeczne = _jednostka_cad(r, podane)
    if skala is not None and skala <= 0:
        raise Blad("--skala musi być większa od zera")
    k = m * (skala or 1)
    b, wid = _Budowa(), _Widocznosc(r)
    if sprzeczne:
        b.p.zglos("ostrzeżenie", sprzeczne, typ="JEDNOSTKI")
    w_ukladzie = [(i, o) for i, o in enumerate(r["obiekty"]) if o["miejsce"] == u["nazwa"] and o["status"] != STRUKTURA]
    xref = {x["nazwa"].lower() for x in r["bloki"] if x["xref"]}
    zawartosc = collections.defaultdict(list)
    for o in r["obiekty"]:
        if o["miejsce"].startswith("blok: ") and o["status"] != STRUKTURA:
            zawartosc[o["miejsce"][6:].lower()].append(o)
    zagn = _Zagniezdzone(b, wid, zawartosc, xref, ukryte)
    geom, wstaw, pola = [], [], []
    for i, o in w_ukladzie:
        if o["typ"] in ("ATTRIB", "VERTEX") and o["rodzic"]:
            b.pomin(o, i, BEZ_MIARY[o["typ"]])
            continue
        powod, _, chowa = wid.powod(o)
        if o["typ"] == "INSERT" and o["geometria"]:
            zagn.wstawienie(o, chowa)
        if powod and not ukryte:
            b.pomin(o, i, f"niewidoczny ({powod})")
            continue
        if o["typ"] == "INSERT":
            if _wstawienie(b, i, o, xref):
                wstaw.append(o)
        elif o["typ"] in LICZONE:
            w = zmierz(o)
            if isinstance(w, str):
                b.pomin(o, i, w)
                continue
            for wielkosc, v, wyk, j in ((DLUGOSC, w.dlugosc, 1, "m"), (POLE, w.pole, 2, "m2")):
                if v is not None:
                    b.dodaj(o, i, wielkosc, v * k ** wyk, j, w.metoda, v)
            for wielkosc, p in w.braki:
                b.pomin(o, i, p, wielkosc)
            if w.odcinki:
                geom.append((len(geom), w.odcinki, o))
            if w.pole is not None:
                pola.append((o, w.pole))
        else:
            b.pomin(o, i, BEZ_MIARY.get(o["typ"]) or ("długości krzywej nie da się podać wzorem ścisłym" if o["typ"] in ("SPLINE", "HELIX") else f"typ {o['typ']}: ilości nie odczytano"))
    b.pozycje()
    _nalozone_cad(b, geom, wstaw, pola, k, tolerancja)
    _atrybuty(b)
    zagn.kontrola(u["nazwa"], r)
    poza = collections.Counter(o["miejsce"] for o in r["obiekty"] if o["status"] != STRUKTURA and o["miejsce"] != u["nazwa"] and not o["miejsce"].startswith("blok: "))
    b.p.kontrola += [[f"Obiekty w innym układzie, poza przedmiarem: {x}", n] for x, n in poza.items()]
    b.p.jednostki = {"nazwa": "długość: m, pole: m2, sztuki: szt"}
    return b.zamknij(d, len(w_ukladzie), f"Obiekty w układzie „{u['nazwa']}”", {
        "układ": u["nazwa"], "jednostka": opis_j, "skala": f"1 jednostka rysunku = {skala} jednostek rzeczywistych (podał użytkownik)" if skala else "przyjęto rysunek w skali 1:1 (niesprawdzone; sprawdź na znanym wymiarze)",
        "ukryte": "policzone razem z widocznymi (na życzenie użytkownika)" if ukryte else "pominięte i wypisane", "wnętrze_bloków": "wstawienia w innych blokach liczone osobno; długości i pola wewnątrz bloków nie są liczone",
        "nakładanie": f"szukano wspólnych odcinków, łuków i pól z tolerancją {tolerancja} m; częściowego nakładania samych pól nie sprawdzono"})


def _nazwa_bloku(g):
    return g.get("blok_dynamiczny") or g.get("blok") or ""


def _wstawienie(b, nr, o, xref):
    g = o["geometria"]
    if not g.get("blok"):
        return b.pomin(o, nr, "wstawienie bez odczytanej nazwy bloku")
    if g["blok"].lower() in xref:
        return b.pomin(o, nr, "wstawienie pliku zewnętrznego (xref): jego zawartości nie ma w przedmiarze")
    n = _krotnosc(g)
    uwaga = "blok dynamiczny: wariantów i wymiarów program nie rozróżnia" if g.get("blok_dynamiczny") else "blok anonimowy, bez nazwy nadanej przez projektanta" if g["blok"].startswith("*") else ""
    z = b.dodaj(o, nr, SZTUKI, Decimal(n), "szt", f"liczba wstawień{f', szyk × {n}' if n > 1 else ''}", Decimal(n), nazwa=_nazwa_bloku(g), atrybuty=g.get("atrybuty") or {}, blok_w_pliku=g["blok"])
    if uwaga:
        z["uwaga"] = uwaga
    return True


class _Zagniezdzone:
    """Wstawienia wewnątrz bloków: osobne pozycje z adresem „wstawienie > obiekt w bloku”."""
    def __init__(self, b, wid, zawartosc, xref, ukryte):
        self.b, self.wid, self.zawartosc, self.xref, self.ukryte = b, wid, zawartosc, xref, ukryte
        self.razem = self.z_miara = self.niewidoczne = 0
        self.przerwano = False

    def wstawienie(self, o, powod):
        if (o["geometria"].get("blok") or "").lower() not in self.xref:
            self.zejdz(o, [o["uchwyt"]], (o["geometria"].get("blok", "").lower(),), _krotnosc(o["geometria"]), powod, o["warstwa"], o["miejsce"])

    def zejdz(self, o, adres, sciezka, n, powod, warstwa, uklad):
        for x in self.zawartosc.get(sciezka[-1], ()):
            if x["typ"] in LICZONE:
                self.z_miara += n
            if x["typ"] != "INSERT" or not x["geometria"].get("blok"):
                continue
            g = x["geometria"]
            blok = g["blok"].lower()
            if blok in sciezka or self.przerwano:
                continue
            m = n * _krotnosc(g)
            self.razem += m
            if self.razem > LIMIT_ZAGN:
                self.przerwano = True
                return
            wlasny, w, chowa = self.wid.powod(x, warstwa)
            p = powod or wlasny
            ad = [*adres, x["uchwyt"]]
            wpis = {**x, "miejsce": uklad, "warstwa": w}
            if p and not self.ukryte:
                self.niewidoczne += m
                self.b.pomin(wpis, None, f"wstawienie w bloku niewidoczne ({p})", ZAGN, " > ".join(ad))
            elif blok in self.xref:
                self.b.pomin(wpis, None, "wstawienie pliku zewnętrznego (xref): jego zawartości nie ma w przedmiarze", ZAGN, " > ".join(ad))
            else:
                self.b.dodaj(wpis, None, ZAGN, Decimal(m), "szt", "liczba wstawień wewnątrz bloków" + (f", krotność {m}" if m > 1 else ""), Decimal(m), nazwa=_nazwa_bloku(g), adres=" > ".join(ad), atrybuty=g.get("atrybuty") or {}, blok_w_pliku=g["blok"])
            self.zejdz(x, ad, (*sciezka, blok), m, powod or chowa, w, uklad)

    def kontrola(self, uklad, r):
        self.b.rozliczone.discard(None)
        z_czytnika = sum(x["układ"] == uklad for x in r["wstawienia_zagniezdzone"])
        k = self.b.p.kontrola
        k += [["Wstawienia wewnątrz bloków (wszystkie poziomy, z krotnością)", self.razem], ["Te same wstawienia według listy czytnika", z_czytnika]]
        if self.z_miara:
            k.append(["Obiekty z długością lub polem wewnątrz wstawionych bloków, NIE wliczone", self.z_miara])
            self.b.p.zglos("ostrzeżenie", "długości i pola obiektów wewnątrz bloków nie są liczone", typ="BLOKI", ile=self.z_miara)
        if self.przerwano:
            self.b.p.zglos("niepewny", f"liczenie wstawień wewnątrz bloków przerwano po {LIMIT_ZAGN}", typ="BLOKI")
        elif z_czytnika != self.razem:
            self.b.p.zglos("niepewny", f"liczba wstawień wewnątrz bloków ({self.razem}) różni się od listy czytnika ({z_czytnika})", typ="BLOKI")


def _atrybuty(b):
    g = {}
    for z in b.p.zrodla:
        if z["wielkosc"] == SZTUKI:
            g.setdefault((z["nazwa"], tuple(sorted((k, v or "") for k, v in z["atrybuty"].items()))), []).append(z)
    b.p.atrybuty = [{"blok": n, "atrybuty": "; ".join(f"{k} = {v}" for k, v in a) or "(bez atrybutów)", "ilosc": sum(z["wartosc"] for z in w), "uchwyty": ", ".join(z["uchwyt"] for z in w)}
                    for (n, a), w in sorted(g.items(), key=lambda x: (x[0][0].lower(), x[0][1]))]


def _nalozone_cad(b, geom, wstaw, pola, k, tolerancja):
    tol = float(tolerancja / k)
    pary, przerwano = nalozone([(n, od) for n, od, _ in geom], tol)
    for (x, y), dl in sorted(pary.items()):
        p, q = geom[x][2], geom[y][2]
        b.podwojne(p["uchwyt"], q["uchwyt"], round(float(dec(dl) * k), 6), "m", f"nakładające się odcinki lub łuki ({p['typ']} na „{p['warstwa']}” i {q['typ']} na „{q['warstwa']}”)")
    if przerwano:
        b.p.zglos("niepewny", f"szukanie nałożonych odcinków i łuków przerwano po {len(pary)} parach", typ="KONTROLA")

    def dosc(co, start):
        """Tysiące obiektów w jednym miejscu dają miliony par; ich lista nic już nie wnosi."""
        if len(b.p.podwojne) - start > LIMIT_PAR:
            b.p.zglos("niepewny", f"szukanie nałożonych {co} przerwano po {len(b.p.podwojne) - start} parach", typ="KONTROLA")
            return True
        return False
    start = len(b.p.podwojne)
    miejsca = collections.defaultdict(list)
    for o in wstaw:
        if dosc("wstawień", start):
            break
        g, pkt = o["geometria"], o["geometria"]["punkt"]
        kl = [math.floor(v / tol) for v in pkt]
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for x in miejsca.get((_nazwa_bloku(g), kl[0] + dx, kl[1] + dy), ()):
                    if math.dist(x["geometria"]["punkt"], pkt) <= tol:
                        b.podwojne(x["uchwyt"], o["uchwyt"], None, "", f"dwa wstawienia bloku „{_nazwa_bloku(g)}” w tym samym punkcie")
        miejsca[_nazwa_bloku(g), kl[0], kl[1]].append(o)
    # Pola: ta sama powierzchnia i ten sam zasięg. Obwód i wypełnienie tego samego pomieszczenia to częsty przypadek.
    wg = []
    for o, p in pola:
        z = _zasieg(o)
        if z:
            wg.append((float(p), z, o))
    wg.sort(key=lambda x: x[0])
    start = len(b.p.podwojne)
    for i, (p, z, o) in enumerate(wg):
        if dosc("pól", start):
            break
        luz = tol * 2 * (z[2] - z[0] + z[3] - z[1]) + 1e-9 * p
        for q, z2, o2 in wg[i + 1:]:
            if q > p + luz:
                break
            if all(abs(s - t) <= tol for s, t in zip(z, z2)):
                b.podwojne(o["uchwyt"], o2["uchwyt"], round(float(dec(p) * k * k), 6), "m2", f"to samo pole i zasięg ({o['typ']} na „{o['warstwa']}” i {o2['typ']} na „{o2['warstwa']}”)")


def _zasieg(o):
    """Prostokąt opisany na punktach obrysu; koło z promienia. Dla obrysu z łukami to zasięg wierzchołków, taki sam dla takich samych obrysów."""
    g = o["geometria"]
    if o["typ"] == "CIRCLE":
        (x, y, _), r = g["środek"], g["promień"]
        return x - r, y - r, x + r, y + r
    pkt = g.get("punkty") or [p for gr in g.get("granice", ()) for p in gr.get("punkty") or [q for k in gr.get("krawędzie_w_układzie_obiektu", ()) for q in (k.get("start"), k.get("end")) if q]]
    return (min(p[0] for p in pkt), min(p[1] for p in pkt), max(p[0] for p in pkt), max(p[1] for p in pkt)) if pkt else None


# --- IFC ---
def _jednostki_ifc(podane):
    w = {}
    for x in podane:
        k, z, j = x.partition("=")
        if not z or k not in DOCELOWE or j not in JEDNOSTKI[k]:
            raise Blad(f"dla IFC podaj jednostkę z wielkością, np. --jednostka długość=mm; wielkości: {', '.join(DOCELOWE)}")
        w[k] = j
    return w


def _ifc(d, podane):
    r, b, reczne, uzyte = d["dane"], _Budowa(), _jednostki_ifc(podane), {}
    po = collections.defaultdict(list)
    for o in r["obiekty"]:
        po[o["rekord"]].append(o)
    bez = collections.Counter()
    maja = collections.defaultdict(set)
    n_ob = len(r["obiekty"])
    for i, o in enumerate(r["obiekty"]):
        if o["ma_ilosci"] is None:
            b.pomin(o, i, "nieodczytany" if o["status"] == "nieodczytany" else NIE_ELEMENT)
            continue
        b.dodaj(o, i, SZTUKI, Decimal(1), "szt", "liczba obiektów", Decimal(1))
        if not o["ma_ilosci"]:
            bez[o["typ"]] += 1
            b.pomin(o, i, "plik nie podaje ilości tego elementu" + ("; policzono je z geometrii (osobne pozycje)" if any(q["rekord"] == o["rekord"] for q in r["ilosci"]) else ""), "ilości")
    byly = {}
    for i, q in enumerate(r["ilosci"], n_ob):
        o = next(iter(po.get(q["rekord"], ())), None)
        v, rodzaj, nazwa = dec(q["wartosc"]), IFC_RODZAJ.get(q["rodzaj"]) or {"m²": "pole", "m³": "objętość"}.get(q["jednostka"] if q["rodzaj"] == "obliczenie" else ""), q["nazwa"]
        wpis = {**q, "status": o["status"] if o else ODCZYTANY}
        if o is None or o["ma_ilosci"] is None:
            b.pomin(wpis, i, "ilość zapisana przy typie, otworze, kondygnacji lub luźnym zestawie, a nie przy elemencie", nazwa)
            continue
        if v is None or v < 0:
            b.pomin(wpis, i, f"wartość nie jest liczbą nieujemną: {q['wartosc']}", nazwa)
            continue
        z = q["jednostka"]
        reczna = z == "brak w pliku"
        if reczna:
            if rodzaj not in reczne:
                raise Blad(f"plik nie podaje jednostki dla wielkości „{rodzaj or q['rodzaj']}” (np. {nazwa}). Podaj ją jawnie: --jednostka {rodzaj}=…" if rodzaj in DOCELOWE else f"plik nie podaje jednostki dla {nazwa} ({q['rodzaj']}), a program nie ma dla niej opcji")
            z = uzyte[rodzaj] = reczne[rodzaj]
        w = przelicz(v, z, DOCELOWE[rodzaj]) if rodzaj in DOCELOWE else None
        z2 = b.dodaj(wpis, i, "liczba" if q["rodzaj"] == "IfcQuantityCount" else rodzaj or "inna", v if w is None else w, (z or ("szt" if q["rodzaj"] == "IfcQuantityCount" else "nieustalona")) if w is None else DOCELOWE[rodzaj],
                     ("wprost z pliku" if q["zrodlo"] == "plik" else q["zrodlo"] + ": " + (q["metoda"] or "")) + (f"; jednostka {z} podana przez użytkownika" if reczna else f"; przeliczono z {z}" if w is not None and z.replace("²", "2").replace("³", "3") != DOCELOWE[rodzaj] else ""),
                     v, nazwa=nazwa, zestaw=q["zestaw"], zrodlo="" if q["zrodlo"] == "plik" else q["zrodlo"])
        if q["zrodlo"] != "plik":
            z2["uwaga"] = "ilość policzona z geometrii, nie odczytana z pliku"
        maja[q["rekord"]].add(nazwa)
        kl = (q["uchwyt"], q["zestaw"], nazwa)
        if kl in byly:
            b.podwojne(q["uchwyt"], q["uchwyt"], byly[kl], q["jednostka"], f"ilość „{nazwa}” w zestawie „{q['zestaw']}” jest przy tym obiekcie więcej niż raz")
        byly[kl] = q["wartosc"]
    if nieuzyte := set(reczne) - set(uzyte):
        raise Blad(f"--jednostka {', '.join(sorted(nieuzyte))}: plik sam podaje tę jednostkę albo nie ma takich ilości, więc podana nie byłaby użyta")
    b.pozycje()
    po_guid = {o["uchwyt"]: o for o in r["obiekty"]}
    for o in r["obiekty"]:
        nad = po_guid.get(o["rodzic"])
        if nad and (wsp := maja.get(o["rekord"], set()) & maja.get(nad["rekord"], set())) and nad["ma_ilosci"] is not None:
            b.podwojne(nad["uchwyt"], o["uchwyt"], None, "", "tę samą ilość ma element i jego część: " + ", ".join(sorted(wsp)))
    ile = collections.Counter(o["uchwyt"] for o in r["obiekty"] if o["ma_ilosci"] is not None)
    for g, n in ile.items():
        if n > 1:
            b.podwojne(g, g, n, "szt", f"ten sam GUID ma {n} elementów")
    b.p.kontrola += [["Obiekty w modelu", n_ob], ["Zapisy ilości w modelu", len(r["ilosci"])], *([f"Elementy bez ilości w pliku: {k}", n] for k, n in bez.most_common())]
    b.p.jednostki = {"nazwa": "długość: m, pole: m2, objętość: m3, masa: kg, sztuki: szt; inne według pliku"}
    return b.zamknij(d, n_ob + len(r["ilosci"]), "Obiekty i zapisy ilości w modelu", {
        "jednostki_pliku": r["jednostki"].get("nazwa") or "brak w pliku", **({"jednostki_podane_przez_użytkownika": uzyte} if uzyte else {}),
        "sposób": "ilości z pliku według klasy, typu i kondygnacji; netto i brutto to osobne pozycje; kolizji i nakładania brył nie sprawdzono"})
