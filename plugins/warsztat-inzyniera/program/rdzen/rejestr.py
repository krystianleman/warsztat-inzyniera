"""Moduły formatów. Biblioteki instaluje się osobno dla każdego modułu, więc brak biblioteki wyłącza tylko jego (patrz BRAKI).

Moduł to pakiet z plikiem silnik.py:
  FORMATY        {nazwa: rozszerzenia}, np. {"DWG": "*.dwg"}; do pomocy
  rozpoznaj(plik) -> nazwa formatu albo None, tylko po treści pliku
  przetworz(plik, postep=..., **opcje) -> rdzen.wynik.Wynik; bilans przez rdzen.bilans.zamknij
  parametry(parser)  własne opcje wiersza poleceń, bez podawania default; wspólne (--kodowanie) są w main.py
  stan() -> str     opcjonalnie: jakie programy pomocnicze znaleziono
oraz opcjonalnie pytania.py: LISTY, SKROTY, skrot, podsumowanie, niewidoczny, adres (patrz rdzen.pytaj)."""
import importlib
import importlib.util
import inspect
from pathlib import Path

from rdzen import INSTALATOR
from rdzen.narzedzia import BladCzytnika

# Kolejność ma znaczenie: „kosztorys” wybiera swoje XLSX przed „biuro”, a „geo” rozpoznaje też zwykły tekst z punktami, więc pyta się go na końcu.
MODULY = ("cad", "bim", "harmonogram", "dokumenty", "kosztorys", "biuro", "obliczenia", "geo")
BEZ_SILNIKA = ("zestawienia",)  # tworzą wyniki, ale nie czytają plików
BRAKI = {}  # moduł -> biblioteka, której nie zainstalowano; wypełnia silniki()


def silniki():
    for n in MODULY:
        try:
            s = importlib.import_module(n + ".silnik")
        except ModuleNotFoundError as e:
            if e.name in (n, n + ".silnik"):  # modułu nie dołączono
                continue
            if e.name.split(".")[0] in (*MODULY, "rdzen"):  # błąd w naszym kodzie, a nie brak biblioteki
                raise
            BRAKI[n] = e.name
            continue
        BRAKI.pop(n, None)
        yield n, s


def braki():
    """Zdanie o modułach bez bibliotek; bez niego „nieznany format” byłby fałszywą odpowiedzią."""
    list(silniki())
    return "".join(f" Moduł „{n}” jest wyłączony, bo brakuje biblioteki {b}; pobiera ją instalator ze strony {INSTALATOR}." for n, b in BRAKI.items())


def formaty():
    return {f: r for _, s in silniki() for f, r in s.FORMATY.items()}


def dla_pliku(plik):
    """Silnik wybierany po treści pliku, nie po rozszerzeniu."""
    if not Path(plik).is_file():
        raise BladCzytnika(f"nie ma pliku: {plik}")
    for _, s in silniki():
        if s.rozpoznaj(plik):
            return s
    raise BladCzytnika(f"nieznany format pliku. Ten program czyta: {', '.join(formaty()) or 'nic (brak modułów)'}; format rozpoznaje po treści, nie po rozszerzeniu.{braki()}")


def odczytaj(plik, postep=lambda t: None, **opcje):
    """Odczyt pliku właściwym modułem; opcja innego formatu to błąd, a nie cicho pominięte życzenie."""
    s = dla_pliku(plik)
    obce = [k for k in opcje if k not in inspect.signature(s.przetworz).parameters]
    if obce:
        raise BladCzytnika(f"opcja --{', --'.join(obce)} nie dotyczy formatu {s.rozpoznaj(plik)}")
    return s.przetworz(plik, postep=postep, **opcje)


def pytania(modul):
    """Dodatki modułu dla `pytaj` albo None, gdy moduł ich nie ma."""
    if not jest(modul):
        return None
    try:
        return importlib.import_module(modul + ".pytania")
    except ModuleNotFoundError as e:
        if e.name != modul + ".pytania":
            raise
        return None


def jest(modul):
    return modul in (*MODULY, *BEZ_SILNIKA) and importlib.util.find_spec(modul) is not None
