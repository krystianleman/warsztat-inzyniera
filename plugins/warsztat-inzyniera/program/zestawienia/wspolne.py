"""Wspólne dla zestawień: wczytanie wyniku lub pliku źródłowego, liczby, jednostki, zapis."""
import datetime
import decimal
from decimal import Decimal
from pathlib import Path

from rdzen import rejestr
from rdzen import wynik as rw
from rdzen.narzedzia import BladCzytnika
from rdzen.policz import mnoznik
from rdzen.pytaj import wczytaj as wczytaj_wynik
from rdzen.zapis import do_json, nowy_folder, zapisz_excel, zapisz_html, zapisz_json

MODUL = "zestawienia"
_CTX = decimal.Context(prec=60, rounding=decimal.ROUND_HALF_UP)


class Blad(BladCzytnika):
    """Błąd użycia: polecenia nie da się wykonać z podanymi parametrami."""


class _Zglos:
    """Zastępuje parser w rdzen.pytaj.wczytaj, który błąd zgłasza metodą error."""
    @staticmethod
    def error(t):
        raise Blad(t)


def wczytaj(sciezka):
    """(słownik jak w dane.json, plik źródłowy albo None). Folder wyniku i jego .json są tylko czytane; inny plik najpierw czyta rejestr."""
    p = Path(sciezka)
    if not p.exists():
        raise Blad(f"nie ma pliku ani folderu: {p}")
    if p.is_dir() or p.suffix.lower() == ".json":
        try:
            return wczytaj_wynik(p, _Zglos), None
        except Blad:
            if p.is_dir():
                raise  # .json, który nie jest wynikiem, może być plikiem źródłowym (np. obliczeń)
    return do_json(rejestr.odczytaj(p).slownik()), p


def dec(v):
    """Decimal z liczby JSON albo None."""
    if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
        return None
    d = Decimal(str(v))
    return d if d.is_finite() else None


def tekst(d, miejsca=6):
    """Zapis liczby do wydruku: najwyżej tyle miejsc, bez zbędnych zer."""
    q = zaokr(d, miejsca)
    return format(q.normalize() if q else Decimal(0), "f")


def zaokr(d, miejsca):
    return d.quantize(Decimal(1).scaleb(-miejsca), context=_CTX)


def przelicz(d, z, na):
    """Wartość w innej jednostce albo None, gdy to inne wielkości lub nieznana jednostka."""
    if z == na:
        return d
    try:
        return _CTX.multiply(d, _CTX.create_decimal(mnoznik(z, na)))
    except (ValueError, AttributeError):
        return None


class Wynik(rw.Wynik):
    MODUL = MODUL
    ADRES = "Nr"
    POLECENIE = ""

    def w_kopercie(self):
        return {"polecenie": self.POLECENIE, "parametry": self.dane.parametry}

    def kod(self):
        """0 zgodne, 1 z brakami lub uwagami; informacje nie są brakiem."""
        return int(not self.dane.bilans["zgodny"] or any(p.kategoria != "informacja" for p in self.dane.problemy))


def zapisz(wynik, wejscie, folder, rodzaj):
    """Nowy folder z dane.json, plikiem Excel i raportem; domyślnie obok wejścia."""
    wejscie = Path(wejscie).resolve()
    if folder and Path(folder).exists() and not Path(folder).is_dir():
        raise Blad(f"--wynik to nie jest folder: {folder}")
    cel = nowy_folder(folder or wejscie.parent, f"{wejscie.stem}_{rodzaj}_{datetime.datetime.now():%Y-%m-%d_%H%M%S}")
    zapisz_json(wynik, cel / "dane.json")
    zapisz_excel(wynik, cel / f"{rodzaj}.xlsx")
    zapisz_html(wynik, cel / "raport.html")
    return cel


def slad(d):
    """Skąd pochodzą dane: do parametrów zestawienia."""
    return {"plik": d.get("plik"), "sha256": d.get("sha256"), "format": d.get("format"), "odczyt": d.get("data"), "modul": d.get("modul")}
