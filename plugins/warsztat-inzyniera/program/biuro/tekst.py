"""Zwykłe pliki tekstowe (TXT, CSV, MD): wiersze z numerami, kodowanie ustalone albo zgłoszone jako przyjęte."""
import codecs
import re
from pathlib import Path

from biuro.model import ZbiorBiuro
from biuro.silnik import Wynik
from rdzen import wynik as rw
from rdzen.bilans import zamknij
from rdzen.model import NIEPEWNY
from rdzen.narzedzia import BladCzytnika, kopia_robocza, odcisk

ROZSZERZENIA = (".txt", ".csv", ".md")
LIMIT_WIERSZY = 20_000   # powyżej jeden obiekt to blok wierszy
BLOK = 100
KANDYDACI = ("cp1250", "iso8859-2", "cp852")
_PL = re.compile("[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
_DOPUSZCZALNE = re.compile(r"[\x09\x0a\x0c\x0d\x20-\x7eąćęłńóśźżĄĆĘŁŃÓŚŹŻ°§²³µ±×÷–—„”“’«»…•\xa0€½¼·ØøöüäÖÜÄßéá]")


def dekoduj(b, kodowanie=None):
    """(tekst, kodowanie, czy pewne)."""
    if kodowanie:
        try:
            return b.decode(kodowanie), kodowanie, True
        except (LookupError, UnicodeDecodeError) as e:
            raise BladCzytnika(f"pliku nie da się odczytać w kodowaniu {kodowanie}") from e
    for bom, k in ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if b.startswith(bom):
            try:
                return b.decode(k), k, True
            except UnicodeDecodeError as e:
                raise BladCzytnika(f"plik ma znacznik {k}, ale zawiera błędne bajty") from e
    if b"\0" in b:
        raise BladCzytnika("to nie jest zwykły tekst (zawiera bajty zerowe)")
    try:
        return b.decode("utf-8"), "utf-8", True
    except UnicodeDecodeError:
        pass

    def ocena(k):  # obce znaki obciążają, polskie przemawiają za kodowaniem
        t = b.decode(k, "replace")
        return len(_PL.findall(t)) - 3 * (len(t) - len(_DOPUSZCZALNE.findall(t)))
    k = max(KANDYDACI, key=ocena)
    return b.decode(k, "replace"), k, False


def przetworz(plik, postep=lambda t: None, kodowanie=None):
    plik = Path(plik).resolve()
    with kopia_robocza(plik, "plik.txt") as (_, kopia, skrot):
        postep("Odczyt TEKST…")
        surowe = kopia.read_bytes()
    t, kod, pewne = dekoduj(surowe, kodowanie)
    w = re.split(r"\r\n|\r|\n", t)
    z = ZbiorBiuro("dekoder tekstu", jednostki={"nazwa": None}, metadane={"kodowanie": kod, "kodowanie_pewne": pewne})
    duzy = len(w) > LIMIT_WIERSZY
    z.uklad = f"jeden obiekt to blok {BLOK} wierszy pliku" if duzy else "jeden obiekt to wiersz pliku"
    for i in range(0, len(w), BLOK if duzy else 1):
        blok = w[i:i + BLOK] if duzy else w[i:i + 1]
        if any(x.strip() for x in blok):
            ob = z.dodaj(f"w. {i + 1}–{i + len(blok)}" if duzy else f"w. {i + 1}", "Wiersze" if duzy else "Wiersz", "", "", tekst="\n".join(blok))
            if not pewne and not ob.tekst.isascii():
                z.uwaga(ob, NIEPEWNY, f"plik nie podaje kodowania; przyjęto {kod} po częstości polskich liter")
    if not z.obiekty:
        z.zglos("informacja", "plik nie zawiera tekstu", typ="PLIK")
    z.zakoncz()
    # Spis z bajtów: znaki niebiałe w wyniku i w pliku po usunięciu odstępów
    zrodlo = len(re.sub(r"\s", "", t))
    zamknij(z, {"znaki": (zrodlo, sum(len(re.sub(r"\s", "", o.tekst)) for o in z.obiekty))})
    return Wynik(plik.name, rw.teraz(), skrot, z, "TEKST", odcisk(plik) == skrot)
