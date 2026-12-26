"""Cały przebieg CAD: kopia -> czytniki -> model -> kontrola -> porównanie. Zapis robi rdzen.zapis."""
from dataclasses import dataclass, field
from pathlib import Path

import ezdxf

from cad import widok
from cad.czytniki import libredwg, oda
from cad.formaty import WERSJE, rozpoznaj, wersja_dwg
from cad.kontrola import bilans, jednostki, porownanie
from cad.odczyt import odczytaj, plik_dxf
from rdzen import wynik as rw
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk
from rdzen.zapis import zapisz  # noqa: F401 – silnik.zapisz używają okno i testy

# Sprawdzone 2026-12-25 na 26 plikach: od wersji 2000 dokładniejszy jest ODA; w R13/R14 ODA rozbija
# nowsze obiekty (wymiar łuku, tabela) na zwykłe bloki, a LibreDWG zachowuje je bez zmian.
STARE = ("AC1009", "AC1012", "AC1014")
FORMATY = {"DWG": "*.dwg", "DXF": "*.dxf"}
Z_KODOWANIEM = ("DXF",)  # formaty, dla których okno przekazuje wybrane kodowanie
ZBADANE = ("AC1012", "AC1014", "AC1015", "AC1018", "AC1021", "AC1024", "AC1027", "AC1032")
EZDXF = "ezdxf"
# Sprawdzone 2026-12-26 na 16 wzorcowych DXF: w R12 i R13 ODA tworzy bloki wymiarów od nowa, więc porównanie daje same pozorne różnice.
DXF_BEZ_ODA = ("AC1009", "AC1012")


def domyslny(kod):
    return libredwg.NAZWA if kod in STARE else oda.NAZWA


@dataclass
class Wynik(rw.Wynik):
    porownanie: dict | None = None
    niedostepne: list = field(default_factory=list)
    drugi: str = ""  # czytnik użyty tylko do porównania

    MODUL = "cad"
    ADRES, GRUPA, MIEJSCE = "Uchwyt", "Warstwa", "Układ lub blok"

    @property
    def rysunek(self):
        return self.dane

    def poza_wynikiem(self, p):
        """Uwagi, które ma tylko drugi czytnik, liczone są osobno."""
        return bool(self.drugi) and p.zrodlo in (self.drugi, self.drugi + " JSON/DXF")

    def do_sprawdzenia(self):
        kat = {p.kategoria for p in self.dane.problemy}
        return bool(kat & {"niepewny", "różnica", "częściowy"}) or not self.porownanie

    def wstep(self):
        if self.porownanie:
            p = self.porownanie
            return [f"Weryfikacja krzyżowa: porównano {p['porównane']} obiektów, zgodnych {p['zgodne']}, wpisów o różnicach {p['różnice']}."]
        return ["Wynik bez weryfikacji krzyżowej: zadziałał tylko jeden czytnik."]

    def uzupelnienie(self):
        w = []
        d = sum(1 for p in self.dane.problemy if self.poza_wynikiem(p) and p.kategoria in ("nieodczytany", "niepewny", "częściowy"))
        if d:
            w.append(f"Kolejnych {d} wpisów dotyczy tylko czytnika porównawczego ({self.drugi}), nie wyniku.")
        if self.liczba("pomocniczy"):
            w.append(f"Dodatkowo {self.liczba('pomocniczy')} wpisów o obiektach niegraficznych (np. ustawienia innych programów), których nie odczytano.")
        if not self.dane.jednostki.get("kod"):
            w.append("Jednostki rysunku nie są ustawione. Potwierdź je, zanim użyjesz wymiarów.")
        return w

    def podsumowanie(self):
        r, b = self.dane, self.dane.bilans
        roz = r.jednostki.get("rozmiar_modelu_w_jednostkach")
        dxf = self.format == "DXF"
        w_dwg = b.get("w_dwg") if b.get("w_dwg") is not None else "brak spisu"
        return [
            (f"Wersja pliku {self.format}", r.wersja_dwg), ("Czytnik główny", f"{r.czytnik} {r.wersja_czytnika}"),
            ("Weryfikacja krzyżowa", self.porownanie["czytniki"] if self.porownanie else "brak: " + "; ".join(self.niedostepne)),
            ("Jednostki zapisane w pliku", f"{r.jednostki.get('nazwa')} (niepotwierdzone)"),
            ("Układ miar", r.jednostki.get("układ_miar")),
            ("Rozmiar modelu (szacunek, bez wnętrza bloków)", " × ".join(f"{x:.3f}" for x in roz) + " jednostek" if roz else "brak danych"),
            ("Obiekty: w DXF / w wyniku", f"{b.get('w_dxf')} / {b.get('w_wyniku')}") if dxf else
            ("Obiekty: w DWG / w DXF / w wyniku", f"{w_dwg} / {b.get('w_dxf')} / {b.get('w_wyniku')}"),
            ("Statusy obiektów", ", ".join(f"{k}: {v}" for k, v in b.get("wg_statusu", {}).items())),
            ("Warstwy", f"{len(r.warstwy)}, w tym wyłączonych {sum(w['wyłączona'] for w in r.warstwy)}, zamrożonych {sum(w['zamrożona'] for w in r.warstwy)}"),
            ("Bloki", str(len(r.bloki))), ("Pliki zewnętrzne", f"{len(r.xref)}, brakujących {sum(x['stan'] == 'BRAK' for x in r.xref)}"),
            ("Odcisk pliku (SHA-256)", self.sha256)]

    def arkusze(self):
        return widok.arkusze(self.dane)

    def sekcje(self):
        return widok.sekcje(self.dane)

    def w_kopercie(self):
        return {"weryfikacja_krzyżowa": self.porownanie, "czytniki_niedostępne": self.niedostepne}


def _opis(e):
    return str(e) if isinstance(e, BladCzytnika) else f"{type(e).__name__}: {e}"


def _jeden(nazwa, kopia, kat, kod, opis, folder, spisy):
    """DWG jednym czytnikiem. spisy: spis obiektów wprost z DWG zrobiony przez LibreDWG; ODA własnego nie daje."""
    obcy = nazwa != libredwg.NAZWA
    if not obcy:
        dxf, spis, kom, uwagi = libredwg.konwertuj(kopia, kat)
        spisy[nazwa] = spis
        wer = libredwg.wersja(libredwg.znajdz())
    else:
        dxf, spis, kom, uwagi = oda.konwertuj(kopia, kat, kod)
        wer = oda.wersja(oda.znajdz())
        if kod not in STARE:  # w R13/R14 ODA nadaje obiektom nowe uchwyty, spisu nie da się przyłożyć
            spis = spisy.get(libredwg.NAZWA)
    rys, sur = odczytaj(dxf, nazwa, folder, f"{kod} ({opis})")
    rys.wersja_czytnika = wer
    for u in uwagi:
        rys.zglos("niepewny", u)
    bilans.sprawdz(rys, sur, spis, "" if obcy else kom, obcy)
    jednostki.sprawdz(rys)
    return rys


def _dxf_wprost(kopia, kat, folder, kodowanie):
    """DXF bez konwersji: spis surowy pliku i ezdxf czytają tę samą kopię. Zwraca (rysunek, kod wersji, plik roboczy)."""
    dxf, uwagi = plik_dxf.przygotuj(kopia, kat, kodowanie)
    try:
        rys, sur = odczytaj(dxf, EZDXF, folder, wprost=True)
    except Exception as e:
        raise BladCzytnika(f"nie udało się odczytać DXF: {_opis(e)}") from e
    rys.wersja_czytnika = ezdxf.__version__
    rys.wersja_dwg = f"{sur.wersja} ({WERSJE.get(sur.wersja, 'nieznana lub starsza niż R11')})"
    po_uchwycie = {o.uchwyt: o for o in rys.obiekty}
    for kat_, powod, u in uwagi:
        rys.zglos(kat_, powod, po_uchwycie.get(u), typ=po_uchwycie[u].typ if u in po_uchwycie else "PLIK")
    niepelny = "uszkodzona struktura w środku" if sur.uwagi else ""
    if not sur.zakonczony:
        niepelny = niepelny or "urwany, brak znacznika końca"
        rys.zglos("nieodczytany", "plik jest urwany (brak znacznika końca EOF): dalszej części rysunku nie ma w pliku", typ="PLIK")
    for r in sur.zle_znaki():
        rys.zglos("niepewny", f"tekst zawiera bajty spoza kodowania pliku ({sur.kodowanie}); część znaków jest błędna",
                  po_uchwycie.get(r.uchwyt), typ=r.typ, uchwyt=r.uchwyt)
    bilans.sprawdz(rys, sur, None, "", z_dxf=True, niepelny=niepelny)
    jednostki.sprawdz(rys)
    return rys, sur.wersja, dxf


def _dxf_przez_oda(dxf, kat, kod, folder):
    """Ten sam DXF przepisany przez ODA: tylko do porównania."""
    if kod in DXF_BEZ_ODA:
        raise BladCzytnika(f"w wersji {kod} ODA tworzy bloki wymiarów od nowa, więc porównanie nie byłoby miarodajne")
    wy, _, _, uwagi = oda.konwertuj(dxf, kat, kod, "dxf")
    rys, sur = odczytaj(wy, oda.NAZWA, folder)
    rys.wersja_czytnika = oda.wersja(oda.znajdz())
    for u in uwagi:
        rys.zglos("niepewny", u)
    bilans.sprawdz(rys, sur, None, "", z_dxf=True)
    return rys


def _scal(gl, kt):
    """Dopisuje uwagi drugiego czytnika; jednakowe łączy w jeden wpis z oboma źródłami."""
    def klucz(p):
        return p.kategoria, p.powod, p.typ, p.uchwyt, p.warstwa
    znane = {klucz(p): p for p in gl.problemy if p.zrodlo == gl.czytnik}
    for p in kt.problemy:
        s = znane.get(klucz(p)) if p.zrodlo == kt.czytnik else None
        if s is None:
            gl.problemy.append(p)
        elif s.zrodlo == gl.czytnik:
            s.zrodlo, s.ile = f"{gl.czytnik}, {kt.czytnik}", max(s.ile, p.ile)


def przetworz(plik, glowny=None, postep=lambda t: None, kodowanie=None):
    """glowny (tylko DWG): „ODA”, „LibreDWG” albo None = wybór według wersji. kodowanie: tylko DXF."""
    plik = Path(plik).resolve()
    if rozpoznaj(plik) == "DXF":
        if glowny:
            raise BladCzytnika("wybór czytnika głównego dotyczy tylko DWG; DXF jest czytany wprost")
        return _przetworz_dxf(plik, postep, kodowanie)
    kod, opis = wersja_dwg(plik)
    if kodowanie:
        raise BladCzytnika("kodowanie można wskazać tylko dla DXF")
    glowny = glowny or domyslny(kod)
    wyniki, brak, spisy = {}, [], {}
    with kopia_robocza(plik, "rysunek.dwg") as (kat, kopia, skrot):
        for nazwa in (libredwg.NAZWA, oda.NAZWA):
            postep(f"Czytnik {nazwa}…")
            rob = kat / nazwa
            rob.mkdir()
            try:
                wyniki[nazwa] = _jeden(nazwa, kopia, rob, kod, opis, plik.parent, spisy)
            except Exception as e:
                brak.append(f"{nazwa}: {_opis(e)}")
    if not wyniki:
        raise BladCzytnika("żaden czytnik nie odczytał pliku. " + " | ".join(brak))
    gl = wyniki.get(glowny) or next(iter(wyniki.values()))
    if gl.czytnik != glowny:
        gl.zglos("ostrzeżenie", f"czytnik główny {glowny} nie zadziałał; wynik pochodzi z czytnika {gl.czytnik}", typ="CZYTNIKI", zrodlo="program")
    kt = next((r for r in wyniki.values() if r is not gl), None)
    return _zloz(plik, "DWG", skrot, gl, kt, brak, kod, postep)


def _przetworz_dxf(plik, postep, kodowanie):
    kt, brak = None, []
    with kopia_robocza(plik, "rysunek.dxf") as (kat, kopia, skrot):
        postep("Odczyt DXF…")
        gl, kod, dxf = _dxf_wprost(kopia, kat, plik.parent, kodowanie)
        postep(f"Czytnik {oda.NAZWA}…")
        rob = kat / oda.NAZWA
        rob.mkdir()
        try:
            kt = _dxf_przez_oda(dxf, rob, kod, plik.parent)
            # ODA dopisuje do nagłówka zmienne, których w pliku nie było; to nie są różnice odczytu.
            kt.naglowek = {k: v for k, v in kt.naglowek.items() if k in gl.naglowek}
        except Exception as e:
            brak.append(f"{oda.NAZWA}: {_opis(e)}")
    return _zloz(plik, "DXF", skrot, gl, kt, brak, kod, postep)


def _zloz(plik, format, skrot, gl, kt, brak, kod, postep):
    por, drugi = None, ""
    if kt is not None:
        postep("Porównanie czytników…")
        por, drugi = porownanie.porownaj(gl, kt), kt.czytnik
        _scal(gl, kt)
    else:
        gl.zglos("ostrzeżenie", "wynik bez weryfikacji krzyżowej. " + " | ".join(brak), typ="CZYTNIKI", zrodlo="program")
    if kod not in ZBADANE and not (format == "DXF" and kod == "AC1009"):
        gl.zglos("niepewny", f"wersja {kod} jest spoza zakresu sprawdzonego testami", typ="WERSJA", zrodlo="program")
    return Wynik(plik.name, rw.teraz(), skrot, gl, format, odcisk(plik) == skrot, porownanie=por, niedostepne=brak, drugi=drugi)


def parametry(a):
    """Opcje wiersza poleceń właściwe dla CAD."""
    a.add_argument("--glowny", choices=[libredwg.NAZWA, oda.NAZWA],
                   help="DWG: czytnik główny (domyślnie ODA, a dla R13/R14 LibreDWG; gdy go brak – drugi)")


def stan():
    return "Czytniki: " + ", ".join(f"{n}: {'jest' if m.znajdz() else 'brak'}" for n, m in (("LibreDWG", libredwg), ("ODA File Converter", oda)))
