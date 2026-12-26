"""Polecenia zestawień: rewizje, przedmiar, zgodnosc."""
import argparse
from decimal import Decimal

from rdzen.narzedzia import BladCzytnika
from rdzen.policz import liczba
from zestawienia import przedmiar as pm
from zestawienia import rewizje as rew
from zestawienia import wspolne
from zestawienia import zgodnosc as zg
from zestawienia.wspolne import Blad, tekst, zapisz


def _liczba(t):
    v = liczba(t)
    if v is None or v < 0:
        raise argparse.ArgumentTypeError(f"to nie jest liczba nieujemna: {t}")
    return v


def _dodatnia(t):
    v = _liczba(t)
    if not v:
        raise argparse.ArgumentTypeError("wartość musi być większa od zera")
    return v


def _opcje_przedmiaru(p):
    p.add_argument("--uklad", help="CAD: układ zamiast modelu")
    p.add_argument("--jednostka", action="append", default=[], help="gdy plik jej nie podaje: CAD „mm”, IFC „długość=mm” (można powtórzyć)")
    p.add_argument("--skala", type=_dodatnia, help="CAD: ile jednostek rzeczywistych ma jedna jednostka rysunku; dla układu wydruku obowiązkowa")
    p.add_argument("--z-ukrytymi", dest="ukryte", action="store_true", help="CAD: licz też obiekty ukryte i na wyłączonych warstwach")


def _parser():
    a = argparse.ArgumentParser(prog="zestawienia", description="Porównanie rewizji, przedmiar i zgodność z kosztorysem; wejściem jest folder wyniku albo plik źródłowy")
    s = a.add_subparsers(dest="polecenie", required=True)
    p = s.add_parser("rewizje", help="co dodano, usunięto i zmieniono między wersją A i B")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("--tolerancja", type=_liczba, default=Decimal("0.000001"), help="różnica liczb traktowana jak zero, w jednostkach pliku (domyślnie 0,000001)")
    p.add_argument("--dopasuj", choices=("auto", "adres", "tresc"), default="auto", help="auto: po adresie, chyba że plik zapisano od nowa z innymi adresami")
    q = s.add_parser("przedmiar", help="sztuki, długości, pola (CAD) i ilości z pliku (IFC)")
    q.add_argument("plik")
    _opcje_przedmiaru(q)
    q.add_argument("--tolerancja", type=_dodatnia, default=Decimal("0.001"), help="CAD: tolerancja szukania nałożonych obiektów, w metrach (domyślnie 0,001)")
    z = s.add_parser("zgodnosc", help="przedmiar względem kosztorysu według pliku mapy")
    z.add_argument("przedmiar", help="folder wyniku polecenia przedmiar albo rysunek lub model")
    z.add_argument("kosztorys")
    z.add_argument("--mapa", help="plik .xlsx albo .json z powiązaniami")
    z.add_argument("--wzor-mapy", dest="wzor", metavar="PLIK", help="zapisz pusty wzór mapy z listą pozycji (.xlsx albo .json) i skończ")
    _opcje_przedmiaru(z)
    z.add_argument("--tolerancja", type=_liczba, default=Decimal(0), metavar="%", help="dopuszczalna różnica w procentach przedmiaru (domyślnie 0)")
    z.add_argument("--miejsca", type=int, choices=range(7), default=2, metavar="0-6", help="porównuj po zaokrągleniu do tylu miejsc (domyślnie 2)")
    for x in (p, q, z):
        x.add_argument("--wynik", help="folder na wyniki (domyślnie obok pierwszego wejścia)")
        x.add_argument("--pokaz", type=int, default=40, help="ile pozycji wypisać (domyślnie 40; w plikach jest wszystko)")
    return a


def _lista(pisz, wiersze, n):
    for w in wiersze[:max(0, n)]:
        pisz("  " + w)
    pisz(f"  # pokazano {min(len(wiersze), max(0, n))} z {len(wiersze)}")


def _krotko(v):
    t = "–" if v is None else str(v)
    return t if len(t) <= 60 else t[:57] + "…"


def _rewizje(a, pisz):
    w = rew.z_plikow(a.a, a.b, a.tolerancja, a.dopasuj)
    cel = zapisz(w, a.a, a.wynik, "rewizje")

    def opis(o):
        nazwa = f" „{o.nazwa}”" if o.nazwa else ""
        z = o.zmiany[0] if o.zmiany else None
        return f"{o.uchwyt} {o.rodzaj} {o.typ}{nazwa} [{o.adres_a or o.adres_b}] {o.warstwa}" + (f": {z['pole']}: {_krotko(z['bylo'])} → {_krotko(z['jest'])}" + (f" (i pól: {len(o.zmiany) - 1})" if len(o.zmiany) > 1 else "") if z else f" {_krotko(o.tekst)}" if o.tekst else "")
    return w, cel, [opis(o) for o in w.dane.obiekty if o.kategoria == rew.TRESC] + ([f"… i szczegółów zapisu: {w.szczegoly()} (pytaj WYNIK obiekty --kategoria \"{rew.SZCZEGOL}\")"] if w.szczegoly() else [])


def _przedmiar(a, pisz):
    d, _ = wspolne.wczytaj(a.plik)
    w = pm.przedmiar(d, a.uklad, a.jednostka, a.skala, a.ukryte, a.tolerancja)
    par = w.dane.parametry
    pisz("  Jednostki: " + str(par.get("jednostka") or par.get("jednostki_pliku")) + (f". Skala: {par['skala']}" if "skala" in par else "") + "".join(f"; podane przez użytkownika: {k}={v}" for k, v in par.get("jednostki_podane_przez_użytkownika", {}).items()))
    return w, zapisz(w, a.plik, a.wynik, "przedmiar"), [f"{o.uchwyt} {o.wielkosc} {o.nazwa} [{o.warstwa}] {o.typ} {o.miejsce}: {tekst(o.ilosc)} {o.jednostka} (obiektów {o.obiektow})" for o in w.dane.obiekty]


def _zgodnosc(a, pisz):
    if a.mapa and a.wzor:
        raise Blad("--mapa i --wzor-mapy wykluczają się")
    zrodla, poz, skad, reszta = zg.wczytaj_przedmiar(a.przedmiar, uklad=a.uklad, jednostka=a.jednostka, skala=a.skala, ukryte=a.ukryte)
    pozycje, koszt = zg.wczytaj_kosztorys(a.kosztorys)
    if a.wzor:
        n, m = zg.wzor_mapy(a.wzor, pozycje, poz)
        pisz(f"Wzór mapy: {a.wzor}\n  Pozycji kosztorysu: {n}. Propozycji (niepotwierdzonych, nieużywanych): {m}. Uzupełnij wielkość i warunki, potem podaj plik przez --mapa.")
        return None
    w = zg.porownaj(zrodla, poz, skad, reszta, pozycje, koszt, zg.wczytaj_mape(a.mapa) if a.mapa else [], a.mapa, a.tolerancja, a.miejsca)

    def opis(o):
        k, p = (None if x is None else tekst(x) for x in (o.kosztorys, o.przedmiar))
        return f"{o.uchwyt} {o.wynik}: lp. {o.lp or '–'} {_krotko(o.tekst)}: kosztorys {k or '–'}, przedmiar {p or '–'} {o.jednostka}" + (
            f", różnica {tekst(o.roznica)}" + (f" ({tekst(o.procent)}%)" if o.procent is not None else "") if o.wynik == zg.ROZNICA else "") + (f" – {_krotko(o.uwagi[0])}" if o.uwagi else "")
    kolej = [zg.ROZNICA, zg.NIE, zg.BRAK_P, zg.BRAK_K, zg.BEZ_MAPY, zg.ZGODNE]
    return w, zapisz(w, a.przedmiar, a.wynik, "zgodnosc"), [opis(o) for o in sorted(w.dane.obiekty, key=lambda o: kolej.index(o.wynik))]


def main(argi, pisz=print):
    """Kod wyjścia: 0 zgodne, 1 wykonane z brakami lub różnicami, 2 błąd użycia."""
    try:
        a = _parser().parse_args(argi)
    except SystemExit as e:
        return e.code or 0
    try:
        r = {"rewizje": _rewizje, "przedmiar": _przedmiar, "zgodnosc": _zgodnosc}[a.polecenie](a, pisz)
        if r is None:
            return 0
        w, cel, wiersze = r
        pisz(f"{w.nazwa}\n  " + "\n  ".join(w.wnioski()))
        _lista(pisz, wiersze, a.pokaz)
        pisz(f"  Wyniki: {cel}")
        return w.kod()
    except BladCzytnika as e:
        pisz(f"BŁĄD: {e}")
    except OSError as e:
        pisz(f"BŁĄD zapisu lub odczytu: {e}")
    except Exception as e:  # np. ręcznie zmieniony dane.json; kod 1 znaczyłby „wykonane z brakami”
        pisz(f"BŁĄD: polecenia nie wykonano: {type(e).__name__}: {e}")
    return 2
