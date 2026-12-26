"""Porównanie dwóch wersji tego samego opracowania na wynikach odczytu: co dodano, usunięto i zmieniono."""
import collections
import contextlib
import re
import tempfile
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from rdzen import wynik as rw
from rdzen.bilans import zamknij
from rdzen.model import NIEPEWNY, STRUKTURA, Obiekt, Zbior
from rdzen.zapis import Arkusz, do_json
from zestawienia import wspolne
from zestawienia.dopasowanie import WIERSZOWY, Rek, dopasuj, roznice
from zestawienia.wspolne import Blad, dec, slad

DODANO, USUNIETO, ZMIENIONO = "dodano", "usunięto", "zmieniono"
POMIJANE = {"obiekty", "problemy", "bilans", "jednostki", "czytnik", "wersja_czytnika"}
# Listy wyliczone z innych pól: ich różnica powtarzałaby zmianę pokazaną przy obiekcie
POCHODNE = {"wstawienia_zagniezdzone": "wynikają ze wstawień i zawartości bloków", "pomocnicze": "techniczne obiekty pliku bez treści rysunku; pełny spis daje tylko DWG", "rekordy": "liczba rekordów według klas", "ids": "wynik kontroli IDS", "ids_wymagania": "wynik kontroli IDS"}
POCHODNE_POLA = {"liczba_obiektów", "wstawień_wprost", "wstawień_w_innych_blokach", "elementy", "znaleziono", "stan", "z_typu"}
# Pola, które zmienia samo zapisanie pliku
ZAPIS = {"$TDCREATE", "$TDUPDATE", "$TDUCREATE", "$TDUUPDATE", "$TDINDWG", "$TDUSRTIMER", "$HANDSEED", "$FINGERPRINTGUID", "$VERSIONGUID", "$LASTSAVEDBY", "$ACADMAINTVER",
         "data_zapisu", "program_zrodlowy", "CreationDate", "ModDate", "Producer", "Creator"}
POWTORZONE = ("uchwyt", "rekord", "typ", "tekst", "warstwa", "miejsce", "status")   # pola wiersza listy, które ma już obiekt
KLUCZE = (("zestaw", "nazwa"), ("typ", "element", "kombinacja", "x"), ("nazwa",), ("opis",))
ETAPY = [("podstawa i opis w tym samym dziale", ["typ", "miejsce", "pozycje.podstawa", "pozycje.opis"]), ("podstawa i opis", ["typ", "pozycje.podstawa", "pozycje.opis"]),
         ("tekst, grupa i miejsce", ["typ", "warstwa", "miejsce", "tekst"]), ("blok i atrybuty", ["typ", "geometria.blok", "geometria.blok_dynamiczny", "geometria.atrybuty"]),
         ("geometria", ["typ", "miejsce", "geometria"]), ("tekst", ["typ", "tekst"])]
TABLICE_CAD = {"style.wymiary": "DIMSTYLE", "style.teksty": "STYLE", "style.linie": "LTYPE"}
METADANE = "ustawienia i metadane"
TRESC, SZCZEGOL = "treść", "szczegół zapisu"
POLA_FORMATU = {"wersja_dwg", "$ACADVER", "$ACADMAINTVER", "$DWGCODEPAGE", "drukarka", "zmierzono_z_pliku", "actual_measurement"}   # zależą od programu zapisującego
DPI, MAX_PX = 100, 6000   # wygląd stron PDF
# Obiekty, z których odczyt zapisuje tylko opis lub liczbę: bez zastrzeżenia zero różnic byłoby fałszywą odpowiedzią
SAM_OPIS = {"CHMURA PUNKTÓW": "chmury punktów nie porównano punkt po punkcie, tylko liczby punktów, klasy i zakresy", "RASTER": "rastra nie porównano piksel po pikselu, tylko rozmiar, położenie i opisane wartości",
            "WEKTORY": "linii rysunku w PDF nie porównano, tylko ich liczbę", "OBRAZ": "treści obrazów w PDF nie porównano, tylko ich położenie i rozmiar"}
SLABY = ["warstwa", "miejsce", "typ"]


@dataclass
class Zmiana(Obiekt):
    """uchwyt = numer zmiany; typ, warstwa, miejsce i tekst opisują zmieniony obiekt."""
    rodzaj: str = ""
    lista: str = "obiekty"
    adres_a: str = ""
    adres_b: str = ""
    dopasowanie: str = ""
    zmiany: list = field(default_factory=list)   # {pole, bylo, jest, roznica, takze_w}
    uwagi: list = field(default_factory=list)
    kategoria: str = TRESC
    nazwa: str = ""                              # blok, element albo pozycja


@dataclass
class Rewizje(Zbior):
    parametry: dict = field(default_factory=dict)
    zastrzezenia: list = field(default_factory=list)
    te_same_pliki: bool = False                      # te same bajty, a nie tylko zero różnic
    listy: list = field(default_factory=list)        # rozliczenie każdej listy
    zmiany_zapisu: list = field(default_factory=list)


class Wynik(wspolne.Wynik):
    POLECENIE = "rewizje"
    GRUPA = "Grupa (warstwa, klasa, arkusz)"

    def liczby(self):
        n = collections.Counter(o.rodzaj for o in self.dane.obiekty)
        return {k: n[k] for k in (DODANO, USUNIETO, ZMIENIONO)}

    def szczegoly(self):
        return sum(o.kategoria == SZCZEGOL for o in self.dane.obiekty)

    def kod(self):
        return int(bool(self.dane.obiekty) or super().kod())

    def wstep(self):
        n, d = self.liczby(), self.dane
        w = ["ZASTRZEŻENIE: " + z for z in d.zastrzezenia]
        w.append(", ".join(f"{k}: {v}" for k, v in n.items()) + f". Bez zmian: {sum(x['bez_zmian'] for x in d.listy)}." if any(n.values())
                 else "Nie znaleziono różnic: pliki są identyczne co do bajtu." if d.te_same_pliki else "Nie znaleziono różnic w tym, co porównano, ale pliki NIE są identyczne co do bajtu.")
        if s := self.szczegoly():
            w.append(f"Z tego zmian treści: {len(d.obiekty) - s}, a szczegółów zapisu: {s} (pliki zapisały różne programy; w wyniku mają kategorię „{SZCZEGOL}”).")
        nz = sum(o.status == NIEPEWNY for o in d.obiekty)
        if nz:
            w.append(f"Niejednoznacznych dopasowań: {nz} (kolumna „Uwagi”); policzono je jako dodane lub usunięte.")
        if d.zmiany_zapisu:
            w.append(f"Różnic samego zapisu (adresy, daty zapisu, numery nadawane przez program): {len(d.zmiany_zapisu)}; nie są liczone jako zmiany.")
        return w

    def podsumowanie(self):
        p = self.dane.parametry
        return [*((f"Wersja {k}", f"{p[k]['plik']} ({p[k]['format']}), SHA-256 {p[k]['sha256']}") for k in "AB"),
                *((k.capitalize(), v) for k, v in self.liczby().items()), ("Tolerancja liczb", f"{p['tolerancja']} w jednostkach pliku"), ("Dopasowanie obiektów", p["dopasowanie"]),
                ("Porównano pola", "wszystkie pola wyniku odczytu poza listami w arkuszu „Rozliczenie” oznaczonymi jako nieporównane"), *(("Zastrzeżenie", z) for z in self.dane.zastrzezenia)]

    def arkusze(self):
        d = self.dane

        def opis(o):
            return [o.uchwyt, o.rodzaj, o.kategoria, o.lista, " ".join(filter(None, (o.typ, o.nazwa))), o.warstwa, o.miejsce, o.adres_a, o.adres_b, o.tekst]
        kol = ["Nr", "Zmiana", "Kategoria", "Lista", "Typ", self.GRUPA, "Miejsce", "Adres w A", "Adres w B", "Tekst"]
        szer = [8, 11, 16, 14, 28, 24, 24, 26, 26, 50]
        return [Arkusz("Zmiany", [*kol, "Pól zmienionych", "Dopasowanie", "Uwagi"], ([*opis(o), len(o.zmiany) or "", o.dopasowanie, "; ".join(o.uwagi)] for o in d.obiekty), [*szer, 10, 28, 60]),
                Arkusz("Zmienione pola", [*kol, "Pole", "Było (A)", "Jest (B)", "Różnica", "Ta sama zmiana także w polu"],
                       ([*opis(o), z["pole"], z["bylo"], z["jest"], z["roznica"], ", ".join(z["takze_w"])] for o in d.obiekty for z in o.zmiany), [*szer, 34, 40, 40, 14, 34]),
                Arkusz("Rozliczenie", ["Lista", "W A", "W B", "Bez zmian", "Zmieniono", "Usunięto", "Dodano", "Uwagi"],
                       ([x[k] for k in ("lista", "a", "b", "bez_zmian", "zmieniono", "usunieto", "dodano", "uwagi")] for x in d.listy), [26, 9, 9, 10, 10, 10, 9, 70]),
                Arkusz("Zmiany zapisu", ["Lista", "Adres w A", "Adres w B", "Pole", "Było (A)", "Jest (B)"],
                       ([x[k] for k in ("lista", "adres_a", "adres_b", "pole", "bylo", "jest")] for x in d.zmiany_zapisu), [16, 28, 28, 34, 40, 40])]

    def sekcje(self):
        w = [[o.uchwyt, o.rodzaj, o.typ, o.warstwa, o.adres_a or o.adres_b, z["pole"], z["bylo"], z["jest"]] for o in self.dane.obiekty for z in o.zmiany or [{"pole": "", "bylo": "", "jest": ""}]]
        return [(f"Zmiany ({min(len(w), 500)} z {len(w)}; wszystkie w Excelu)", ["Nr", "Zmiana", "Typ", "Grupa", "Adres", "Pole", "Było (A)", "Jest (B)"], w[:500], ())]


# --- przygotowanie rekordów ---
def _bez_powtorzen(modul, r):
    """Obiekty z dołączonymi wierszami list, które ich dotyczą; dzięki temu jedna zmiana jest pokazana raz, razem z jednostką."""
    ob = [{k: v for k, v in o.items() if k not in POCHODNE_POLA and k not in ("ma_ilosci", "ilosci_policzone")} for o in r["obiekty"] if o["status"] != STRUKTURA]
    ile = collections.Counter(o["uchwyt"] for o in ob)
    po = {o["uchwyt"]: o for o in ob if o["uchwyt"] and ile[o["uchwyt"]] == 1}
    z_typu = {o["uchwyt"]: o["z_typu"] for o in r["obiekty"] if o.get("z_typu")}
    reszta, dolaczone = {}, {}
    for nazwa, lista in r.items():
        if nazwa in POMIJANE or nazwa in POCHODNE or not isinstance(lista, list) or not lista or not all(isinstance(x, dict) for x in lista):
            continue
        # Warstwy, bloki i układy CAD mają własne uchwyty, które nie są obiektami rysunku.
        for x in lista:
            o = po.get(x.get("uchwyt")) if modul != "cad" else None
            if o is None or x.get("nazwa") is None and nazwa == "kondygnacje":
                reszta.setdefault(nazwa, []).append(x)
                continue
            dolaczone[nazwa] = dolaczone.get(nazwa, 0) + 1
            w = {k: v for k, v in x.items() if k not in POWTORZONE and k not in POCHODNE_POLA}
            if nazwa in ("pozycje", "dzialy", "sumy", "kondygnacje", "obliczenia"):
                o[nazwa] = w
                continue
            klucz = next((".".join(str(x.get(k) or "") for k in kk) for kk in KLUCZE if any(x.get(k) for k in kk)), "")
            cel, k, n = o.setdefault("zestawy" if nazwa == "wlasciwosci" else nazwa, {}), klucz, 1   # pole „wlasciwosci” obiekt już ma
            while k in cel:
                n += 1
                k = f"{klucz} [{n}]"
            cel[k] = w
            if modul == "bim":
                o["wlasciwosci"] = {a: b for a, b in o["wlasciwosci"].items() if a not in (k, x.get("nazwa") if x.get("zestaw") == "(atrybut)" else k)}
    for o in ob:
        if o["uchwyt"] in z_typu:
            o["wlasciwosci"] = {k: v for k, v in o["wlasciwosci"].items() if k not in z_typu[o["uchwyt"]]}
        if modul == "kosztorys":
            _wzgledne(o)
    if modul == "cad":
        ob = _czesci(ob, po)
        for o in ob:
            if o["geometria"].get("zmierzono_z_pliku") == -1:  # DWG zapisuje tak brak pomiaru
                o["geometria"] = {**o["geometria"], "zmierzono_z_pliku": None}
    return ob, reszta, dolaczone


def _wzgledne(o):
    """Adresy komórek w formułach i komentarzach liczone od własnego wiersza: wstawiony wyżej wiersz ich nie zmienia."""
    if "!" not in o["uchwyt"]:
        return
    n = int(o["uchwyt"].rpartition("!")[2])

    def f(t):
        return re.sub(r"(?<![A-Za-z0-9_$])(\$?[A-Z]{1,3})(\d+)(?![\d(A-Za-z_])", lambda m: f"{m[1]}[{int(m[2]) - n:+d}]", t)
    w = o["wlasciwosci"]
    for k in ("formuły", "wartości pod scaleniem"):
        if k in w:
            w = {**w, k: {f(a): f(b) if isinstance(b, str) and b.startswith("=") else b for a, b in w[k].items()}}
    o["wlasciwosci"] = {f(k) if k.startswith("komentarz ") else k: v for k, v in w.items()}


def _czesci(ob, po):
    """Wierzchołki są w geometrii polilinii, a treść atrybutu przy wstawieniu bloku; zostaje samo położenie atrybutu."""
    w = []
    for o in ob:
        if o["typ"] == "VERTEX" and o["rodzic"] in po and po[o["rodzic"]]["geometria"].get("punkty") is not None:
            continue
        if o["typ"] == "ATTRIB" and o["tekst"] in (po.get(o["rodzic"], {}).get("geometria", {}).get("atrybuty") or {}).values():
            o = {**o, "tekst_surowy": o["tekst_surowy"] if o["tekst_surowy"] != o["tekst"] else None, "tekst": None}
        w.append(o)
    return w


def _reki(rekordy, adres):
    ile = collections.Counter(map(adres, rekordy))
    return [Rek(o, a, bool(a) and ile[a] == 1 and not WIERSZOWY.match(a)) for o in rekordy for a in [adres(o)]]


def _adres_listy(x):
    return str(x.get("nazwa") or x.get("uchwyt") or "")


# --- geometria IFC ---
def _ksztalty(plik, d):
    """Dopisuje obiektom IFC położenie i odcisk kształtu: odczyt ich nie podaje, więc przesunięta ściana wyglądałaby na niezmienioną."""
    import hashlib

    import ifcopenshell
    from ifcopenshell.util.placement import get_local_placement

    from bim import surowy
    from rdzen.narzedzia import kopia_robocza
    with tempfile.TemporaryDirectory(prefix="warsztat_", ignore_cleanup_errors=True) as t, kopia_robocza(plik, "model.dat") as (_, kopia, _s):
        if surowy.rozpoznaj(plik) == "ifcZIP":
            surowy.rozpakuj(kopia, Path(t) / "model.ifc")
            kopia = Path(t) / "model.ifc"
        m = ifcopenshell.open(str(kopia), ".ifc")
        pamiec = {}

        def odcisk(e):
            """Odcisk rekordu razem z tym, na co wskazuje; numery rekordów nie wchodzą."""
            if isinstance(e, (tuple, list)):
                return "(" + ",".join(map(odcisk, e)) + ")"
            if not isinstance(e, ifcopenshell.entity_instance):
                return repr(e)
            if not e.id():
                return f"{e.is_a()}={e.wrappedValue!r}"
            if e.id() not in pamiec:
                pamiec[e.id()] = "?"
                pamiec[e.id()] = hashlib.sha256(f"{e.is_a()}{odcisk([e[i] for i in range(len(e))])}".encode()).hexdigest()[:24]
            return pamiec[e.id()]
        po = collections.defaultdict(list)
        for o in d["dane"]["obiekty"]:
            po[o["rekord"]].append(o)
        for e in m.by_type("IfcProduct"):
            for o in po.get(f"#{e.id()}", ()):
                if e.ObjectPlacement:
                    try:
                        o["geometria"] = {"położenie": [float(x) for x in get_local_placement(e.ObjectPlacement).flatten()]}
                    except Exception as x:
                        d["dane"]["problemy"].append({"kategoria": "niepewny", "powod": f"położenia nie da się ustalić: {type(x).__name__}", "uchwyt": o["uchwyt"]})
                if e.Representation:
                    o["geometria"] = {**o["geometria"], "odcisk_kształtu": odcisk(e.Representation)}


# --- wygląd stron PDF ---
def _wyglad_stron(fa, fb):
    """Zdanie o stronach, których obraz się różni: odczyt nie porównuje linii ani obrazów, więc to jedyny ślad ich zmiany."""
    import pypdfium2 as pdfium

    def piksele(d, i):
        with contextlib.closing(d[i]) as s, contextlib.closing(s.render(scale=min(DPI / 72, MAX_PX / max(s.get_size())))) as o:
            return o.width, o.height, bytes(o.buffer)
    try:
        with contextlib.closing(pdfium.PdfDocument(str(fa))) as a, contextlib.closing(pdfium.PdfDocument(str(fb))) as b:
            ile = len(a), len(b)
            rozne = [i + 1 for i in range(min(ile)) if piksele(a, i) != piksele(b, i)]
    except pdfium.PdfiumError as e:
        return f"wyglądu stron nie porównano: {e}"
    return (f"wygląd stron o tym samym numerze RÓŻNI SIĘ na {len(rozne)} z {min(ile)}: " + ", ".join(map(str, rozne[:30])) + (" …" if len(rozne) > 30 else "") if rozne
            else f"wygląd stron o tym samym numerze jest jednakowy na wszystkich {min(ile)}, co bardzo drobnych zmian nie wyklucza") + f" (porównanie pikseli przy {DPI} dpi" + (f"; stron w A {ile[0]}, w B {ile[1]})" if ile[0] != ile[1] else ")")


# --- porównanie ---
def _zastrzezenia(a, b, ksztalty):
    ra, rb, w = a["dane"], b["dane"], []
    if a["format"] != b["format"]:
        w.append(f"różne formaty: A to {a['format']}, B to {b['format']}; część różnic może wynikać z zapisu, a nie z projektu")
    for k, n in (("wersja_dwg", "wersja formatu"), ("schemat_ifc", "schemat IFC"), ("czytnik", "czytnik"), ("wersja_czytnika", "wersja czytnika")):
        if ra.get(k) != rb.get(k):
            w.append(f"{n}: w A {ra.get(k) or 'brak'}, w B {rb.get(k) or 'brak'}")
    ja, jb = ({k: v for k, v in r["jednostki"].items() if not k.startswith("rozmiar")} for r in (ra, rb))
    if ja != jb:
        w.append("RÓŻNE JEDNOSTKI: " + "; ".join(f"{k}: w A {ja.get(k)}, w B {jb.get(k)}" for k in dict.fromkeys((*ja, *jb)) if ja.get(k) != jb.get(k)) + ". Liczby porównano bez przeliczania")
    if a["modul"] == "geo" and ra.get("uklady") != rb.get("uklady"):
        w.append("RÓŻNE UKŁADY WSPÓŁRZĘDNYCH: współrzędne porównano bez przeliczania (szczegóły: lista „uklady”)")
    for n, d in (("A", a), ("B", b)):
        if not d["dane"]["bilans"].get("zgodny"):
            w.append(f"odczyt wersji {n} jest niepełny (bilans się nie zgadza): „{USUNIETO}” i „{DODANO}” mogą oznaczać obiekt nieodczytany")
        s = collections.Counter(o["status"] for o in d["dane"]["obiekty"] if o["status"] in ("nieodczytany", "częściowy"))
        if s:
            w.append(f"w wersji {n} są obiekty odczytane nie w całości ({', '.join(f'{k}: {v}' for k, v in s.items())}); porównano tylko to, co z nich odczytano")
    if a["sha256"] != b["sha256"]:
        typy = {o["typ"] for d in (a, b) for o in d["dane"]["obiekty"]}
        w += [t for k, t in SAM_OPIS.items() if k in typy]
    if a["modul"] == "bim" and not ksztalty:
        w.append("położenia i kształtu elementów IFC NIE porównano: folder wyniku ich nie zawiera. Podaj oba pliki .ifc zamiast folderów")
    return w


def _domyslna(typ, pole, a, b):
    """Atrybut DXF obecny tylko w jednej wersji, ale równy wartości domyślnej formatu: programy pomijają go przy zapisie."""
    from ezdxf.entities import factory
    if None not in (a, b) or not pole.startswith("wlasciwosci.") and typ not in TABLICE_CAD.values():
        return False
    klasa = factory.ENTITY_CLASSES.get(typ)
    d = klasa.DXFATTRIBS.get(pole.removeprefix("wlasciwosci.").split("[")[0]) if klasa else None
    if d is None or d.default is None:
        return False
    dom, jest = d.default, b if a is None else a
    return [float(x) for x in dom] == jest if hasattr(dom, "x") else dom == jest


class _Porownanie:
    def __init__(self, tol, tryb, modul="", rozny_zapis=False):
        self.modul, self.rozny_zapis = modul, rozny_zapis
        self.z, self.tol, self.tryb, self.spis = Rewizje("Warsztat rewizje", "1"), tol, tryb, {}
        self.mapa = {}   # adres w A -> adres w B; obiekty idą pierwsze, a listy i metadane też się do nich odwołują

    def lista(self, nazwa, la, lb, adres, etapy=(), slaby=None, uwagi="", tryb="adres"):
        pary, us, dod, opis = dopasuj(_reki(la, adres), _reki(lb, adres), self.tol, etapy, slaby, tryb)
        self.mapa.update({p.a.adres: p.b.adres for p in pary if p.jedyna and all(r.staly or WIERSZOWY.match(r.adres) for r in (p.a, p.b))})
        mapa, cele = self.mapa, set(self.mapa.values())
        numery = {tuple(x.rpartition(":")[2] for x in p) for p in mapa.items() if p[0] != p[1]} if self.modul == "harmonogram" else frozenset()
        zm = 0
        for p in pary:
            t, zap = roznice(p.a.o, p.b.o, self.tol, mapa, cele, p.po_adresie, numery)
            t, z2 = self._bez_zapisu(t, nazwa == METADANE, (p.a.o.get("typ") if nazwa == "obiekty" else TABLICE_CAD.get(nazwa)) if self.modul == "cad" else None)
            self.zapis(nazwa, p.a.adres, p.b.adres, zap + z2)
            if t:
                t.sort(key=lambda x: x[0].split(".")[0] in ("wlasciwosci", "tekst_surowy", "surowe"))  # najpierw pola ujednolicone
                zm += 1
                self.zmiana(ZMIENIONO, nazwa, p.a, p.b, p.jak, t)
        for r in us:
            self.zmiana(USUNIETO, nazwa, r, None)
        for r in dod:
            self.zmiana(DODANO, nazwa, None, r)
        self.z.listy.append({"lista": nazwa, "a": len(la), "b": len(lb), "bez_zmian": len(pary) - zm, "zmieniono": zm, "usunieto": len(us), "dodano": len(dod), "uwagi": uwagi})
        self.spis[f"{nazwa} A"], self.spis[f"{nazwa} B"] = (len(la), len(pary) + len(us)), (len(lb), len(pary) + len(dod))
        return opis

    @staticmethod
    def _bez_zapisu(t, metadane, typ_cad=None):
        zap = [x for x in t if metadane and x[0].split(".")[-1] in ZAPIS or typ_cad and _domyslna(typ_cad, *x)]
        return [x for x in t if x not in zap], zap

    def zapis(self, lista, a, b, zmiany):
        self.z.zmiany_zapisu += [{"lista": lista, "adres_a": a, "adres_b": b, "pole": p, "bylo": x, "jest": y} for p, x, y in zmiany]

    def zmiana(self, rodzaj, lista, a, b, jak="", zmiany=()):
        r = b or a
        o = Zmiana(f"Z{len(self.z.obiekty) + 1}", str(r.o.get("typ") or lista), str(r.o.get("warstwa") or ""), str(r.o.get("miejsce") or ""), tekst=r.o.get("tekst") or (r.adres if lista != "obiekty" else None),
                   rodzaj=rodzaj, lista=lista, adres_a=a.adres if a else "", adres_b=b.adres if b else "", dopasowanie=jak, uwagi=list(dict.fromkeys(r.uwagi)),
                   nazwa=str(r.o.get("nazwa") or (r.o.get("geometria") or {}).get("blok_dynamiczny") or (r.o.get("geometria") or {}).get("blok") or ""))
        if zmiany and self.rozny_zapis and all(_szczegol(*x) for x in zmiany):
            o.kategoria = SZCZEGOL
        juz = {}
        for pole, x, y in zmiany:
            wart = tuple(str(float(v)) if dec(v) is not None else repr(do_json(v)) for v in map(_liczba, (x, y)))
            if wart in juz and pole.split(".")[0] != juz[wart]["pole"].split(".")[0]:  # ta sama wartość zapisana w dwóch działach obiektu
                juz[wart]["takze_w"].append(pole)
                continue
            da, db = dec(x), dec(y)
            o.zmiany.append({"pole": pole, "bylo": x, "jest": y, "roznica": db - da if None not in (da, db) else None, "takze_w": []})
            juz.setdefault(wart, o.zmiany[-1])
        self.z.obiekty.append(o)
        if any(u.startswith("niejednoznaczne") for u in o.uwagi):
            o.status = NIEPEWNY
            self.z.zglos("niepewny", f"{rodzaj}, adres {r.adres}: " + "; ".join(u for u in o.uwagi if u.startswith("niejednoznaczne")), o)


def _szczegol(pole, a, b):
    """Różnica, którą przy innym formacie lub czytniku daje sam zapis: pole podane tylko w jednym pliku albo inna wielkość liter."""
    dzial, _, n = pole.partition(".")
    if pole.split(".")[-1] in POLA_FORMATU:
        return True
    if dzial in ("geometria", "tekst", "warstwa", "miejsce", "typ"):
        return False
    return a is None or b is None or isinstance(a, str) and isinstance(b, str) and a.casefold() == b.casefold()


def _liczba(v):
    """„12.5” z listy pozycji i 12.5 z komórki to ta sama liczba (tylko do wykrycia powtórzonej zmiany)."""
    if isinstance(v, str) and re.fullmatch(r"-?\d+(\.\d+)?", v):
        return Decimal(v)
    return v


def _plaskie(modul, r):
    """Pojedyncze pola i słowniki wyniku (nagłówek, metadane, style) jako jeden rekord i osobne listy."""
    pola, listy = {}, {}
    for k, v in r.items():
        if k in POMIJANE or k in POCHODNE:
            continue
        if isinstance(v, list):
            if v and not all(isinstance(x, dict) for x in v):
                pola[k] = v
            continue
        if isinstance(v, dict) and v and all(isinstance(x, list) and all(isinstance(y, dict) for y in x) for x in v.values()):
            listy.update({f"{k}.{n}": x for n, x in v.items() if x})
        else:
            pola[k] = v
    return pola, listy


def porownaj(a, b, tolerancja=Decimal("0.000001"), tryb="auto", ksztalty=False, uwagi=()):
    if wspolne.MODUL in (a["modul"], b["modul"]):
        raise Blad("to wynik zestawienia, a jego pozycje nie mają stałych numerów; do rewizje podaj pliki źródłowe albo foldery ich odczytu")
    if a["modul"] != b["modul"]:
        raise Blad(f"nie do porównania: A to {a['format']} (moduł {a['modul']}), B to {b['format']} (moduł {b['modul']})")
    modul = a["modul"]
    p = _Porownanie(tolerancja, tryb, modul, modul == "cad" and any(a["dane"].get(k) != b["dane"].get(k) for k in ("wersja_dwg", "czytnik")) or a["format"] != b["format"])
    z = p.z
    z.jednostki = {"nazwa": a["dane"]["jednostki"].get("nazwa") if a["dane"]["jednostki"].get("nazwa") == b["dane"]["jednostki"].get("nazwa") else "różne w A i B"}
    z.zastrzezenia = [*_zastrzezenia(a, b, ksztalty), *uwagi]
    (oa, ra, da), (ob, rb, db) = _bez_powtorzen(modul, a["dane"]), _bez_powtorzen(modul, b["dane"])
    pominiete = [sum(o["status"] == STRUKTURA for o in d["dane"]["obiekty"]) for d in (a, b)]
    czesci = [len(d["dane"]["obiekty"]) - s - len(o) for d, s, o in zip((a, b), pominiete, (oa, ob))]
    opis = p.lista("obiekty", oa, ob, lambda o: o["uchwyt"], ETAPY, SLABY, tryb=tryb, uwagi="; ".join(filter(None, (
        f"bez znaczników struktury (A: {pominiete[0]}, B: {pominiete[1]})" if any(pominiete) else "",
        f"wierzchołki porównano w poliliniach (A: {czesci[0]}, B: {czesci[1]})" if any(czesci) else "",
        "razem z listami: " + ", ".join(dict.fromkeys((*da, *db))) if da or db else "", "wartości przejęte z typu porównano przy typie" if modul == "bim" else ""))))
    pa, la = _plaskie(modul, a["dane"])
    pb, lb = _plaskie(modul, b["dane"])
    ra, rb = {**ra, **la}, {**rb, **lb}
    for n in dict.fromkeys((*ra, *rb)):
        x, y = ([{k: v for k, v in o.items() if k not in POCHODNE_POLA} for o in r.get(n, [])] for r in (ra, rb))
        p.lista(n, x, y, _adres_listy)
    # Zmienna nagłówka, której w drugiej wersji nie ma wcale, też jest różnicą.
    p.lista(METADANE, [pa] if pa else [], [pb] if pb else [], lambda o: METADANE)
    for n, powod in POCHODNE.items():
        x, y = (len(d["dane"].get(n) or []) for d in (a, b))
        if x or y:
            z.listy.append({"lista": n, "a": x, "b": y, "bez_zmian": 0, "zmieniono": 0, "usunieto": 0, "dodano": 0, "uwagi": "NIE PORÓWNANO: " + powod})
    if a["sha256"] == b["sha256"]:
        z.te_same_pliki = True
        z.zglos("informacja", "oba pliki są identyczne co do bajtu", typ="PLIK")
    for t in z.zastrzezenia:
        z.zglos("ostrzeżenie", t, typ="A i B")
    z.parametry = {"A": slad(a), "B": slad(b), "tolerancja": str(tolerancja), "dopasowanie": f"{opis['sposób']} ({opis['wybór']}: ten sam adres {opis['niezmienione_z_tym_samym_adresem']}, "
                   f"inny adres {opis['niezmienione_pod_innym_adresem']})", "kształty_ifc": ksztalty if modul == "bim" else "nie dotyczy"}
    z.obiekty.sort(key=lambda o: o.kategoria != TRESC)
    zamknij(z, p.spis, "numer")
    return Wynik(f"{a['plik']} → {b['plik']}", rw.teraz(), f"A: {a['sha256']}, B: {b['sha256']}", z, "REWIZJE")


def z_plikow(pa, pb, tolerancja, tryb):
    """Porównanie dwóch wejść: folderów wyniku albo plików źródłowych."""
    (a, fa), (b, fb) = wspolne.wczytaj(pa), wspolne.wczytaj(pb)
    ksztalty = bool(fa and fb and a["modul"] == b["modul"] == "bim")
    if ksztalty:
        _ksztalty(fa, a)
        _ksztalty(fb, b)
    uwagi = [_wyglad_stron(fa, fb)] if fa and fb and a["modul"] == b["modul"] == "dokumenty" and a["sha256"] != b["sha256"] else []
    return porownaj(a, b, tolerancja, tryb, ksztalty, uwagi)
