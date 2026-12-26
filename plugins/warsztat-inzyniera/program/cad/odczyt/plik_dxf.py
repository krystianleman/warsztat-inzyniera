"""Przygotowanie kopii roboczej DXF: binarny -> tekstowy, brakujące i powtórzone uchwyty, wskazane kodowanie.
Dzięki temu spis surowy i ezdxf czytają ten sam plik i obiekty da się rozliczyć po uchwytach."""
import codecs
import struct

from ezdxf.tools.codepage import codepage_to_encoding

from cad.formaty import BINARNY_DXF, BOM
from cad.odczyt.surowy import SurowyDXF, norm
from rdzen.narzedzia import BladCzytnika

# Rodzaj wartości w binarnym DXF według kodu grupy (dokumentacja DXF: Group Code Value Types).
_ZAKRESY = (
    (10, 59, "<d"), (60, 79, "<h"), (90, 99, "<i"), (110, 149, "<d"), (160, 169, "<q"), (170, 179, "<h"),
    (210, 239, "<d"), (270, 289, "<h"), (290, 299, "<B"), (310, 319, "blok"), (370, 389, "<h"), (400, 409, "<h"),
    (420, 429, "<i"), (440, 459, "<i"), (460, 469, "<d"), (1004, 1004, "blok"), (1010, 1059, "<d"),
    (1060, 1070, "<h"), (1071, 1071, "<i"))
_RODZAJ = {k: r for od, do, r in _ZAKRESY for k in range(od, do + 1)}


# Strony kodowe DOS, ISO i Mac: ezdxf ich nie zna i po cichu bierze cp1252.
_INNE_STRONY = {**{f"{p}{n}": f"cp{n}" for p in ("dos", "") for n in (437, 850, 852, 855, 857, 860, 861, 863, 864, 865, 866, 869)},
                **{f"iso8859{s}{n}": f"iso8859_{n}" for s in "-_" for n in range(1, 16) if n != 12}, "macroman": "mac_roman", "mac-roman": "mac_roman"}


def _na_tekst(d):
    """Binarny DXF -> wiersze tekstowego. R12 ma jednobajtowe kody grup, nowsze dwubajtowe."""
    i, wy = len(BINARNY_DXF), []
    jeden = d[i:i + 2] != b"\0\0"  # pierwszy znacznik to „0 SECTION”
    try:
        while i < len(d):
            if not jeden:
                kod, i = struct.unpack_from("<H", d, i)[0], i + 2
            elif d[i] == 255:
                kod, i = struct.unpack_from("<H", d, i + 1)[0], i + 3
            else:
                kod, i = d[i], i + 1
            r = _RODZAJ.get(kod)
            if r is None:
                k = d.index(b"\0", i)
                v, i = d[i:k].replace(b"\r", b" ").replace(b"\n", b" "), k + 1
            elif r == "blok":
                n = d[i]
                if i + 1 + n > len(d):
                    raise IndexError
                v, i = d[i + 1:i + 1 + n].hex().upper().encode(), i + 1 + n
            else:
                v, i = repr(struct.unpack_from(r, d, i)[0]).encode(), i + struct.calcsize(r)
            wy += [b"%3d" % kod, v]
            if kod == 0 and v == b"EOF":
                break
    except (struct.error, ValueError, IndexError):
        pass  # urwany plik: brak znacznika EOF zgłosi odczyt
    return wy + [b""]


def _przekoduj(linie, z, na):
    def zapas(e):
        return "".join(f"\\U+{ord(c):04X}" for c in e.object[e.start:e.end]), e.end
    codecs.register_error("warsztat_dxf", zapas)
    try:
        return [x if x.isascii() else x.decode(z).encode(na, "warsztat_dxf") for x in linie]
    except UnicodeDecodeError as e:
        raise BladCzytnika(f"tekstu w pliku nie da się odczytać w kodowaniu {z}: {e.reason}") from e


def _ustaw_strone(linie, strona):
    """Wpisuje stronę kodową do nagłówka; gdy go nie ma, dodaje najprostszy nagłówek R12."""
    for i in range(0, len(linie) - 3, 2):  # nagłówek nie musi być pierwszą sekcją
        if linie[i].strip() == b"9" and linie[i + 1].strip() == b"$DWGCODEPAGE":
            return linie[:i + 3] + [strona] + linie[i + 4:]
    wpis = [b"  9", b"$DWGCODEPAGE", b"  3", strona]
    for i in range(0, len(linie) - 3, 2):
        if linie[i].strip() == b"9" and linie[i + 1].strip() == b"$ACADVER":
            return linie[:i + 4] + wpis + linie[i + 4:]
    return [b"  0", b"SECTION", b"  2", b"HEADER", b"  9", b"$ACADVER", b"  1", b"AC1009", *wpis, b"  0", b"ENDSEC"] + linie


def przygotuj(kopia, kat, kodowanie=None):
    """Zwraca (ścieżka DXF do czytania, uwagi); uwaga = (kategoria, powód, uchwyt)."""
    dane, uwagi = kopia.read_bytes(), []
    zmiana = False
    if dane.startswith(BINARNY_DXF):
        linie, zmiana = _na_tekst(dane), True
        uwagi.append(("informacja", "binarny DXF zamieniono w kopii roboczej na tekstowy", ""))
    else:
        if dane.startswith(BOM):
            dane, zmiana = dane.removeprefix(BOM), True
        if b"\r\r\n" in dane:
            zmiana = True
        if b"\n" not in dane:
            dane, zmiana = dane.replace(b"\r", b"\n"), True
        czyste = dane.lstrip(b" \t\r\n")
        if b"\n" in dane[:len(dane) - len(czyste)]:  # puste wiersze przed pierwszym znacznikiem
            dane, zmiana = czyste, True
        linie = [x.rstrip(b"\r") for x in dane.split(b"\n")]
    sur = SurowyDXF(linie=linie)
    if kodowanie:
        try:
            codecs.lookup(kodowanie)
        except LookupError as e:
            raise BladCzytnika(f"nieznane kodowanie: {kodowanie}") from e
        nowe = sur.wersja >= "AC1021"
        linie, zmiana = _przekoduj(linie, kodowanie, "utf-8" if nowe else "cp1250"), True
        if not nowe:
            linie = _ustaw_strone(linie, b"ANSI_1250")
        uwagi.append(("ostrzeżenie", f"teksty odczytano w kodowaniu wskazanym przez użytkownika: {kodowanie}", ""))
        sur = SurowyDXF(linie=linie)
    elif sur.wersja < "AC1021":
        obce = [x for x in linie if not x.isascii()]
        inna, znana = _INNE_STRONY.get(sur.strona.lower()), sur.strona.lower() in {"ansi_" + k for k in codepage_to_encoding}
        if obce and inna:  # plik sam podaje stronę, więc to nie jest zgadywanie
            try:
                linie, zmiana = _ustaw_strone(_przekoduj(linie, inna, "cp1250"), b"ANSI_1250"), True
                uwagi.append(("informacja", f"teksty przekodowano ze strony podanej w pliku: {sur.strona}", ""))
                sur, obce = SurowyDXF(linie=linie), []
            except BladCzytnika:
                znana = False
        if obce and _to_utf8(obce):
            uwagi.append(("niepewny", f"teksty wyglądają na UTF-8, a plik deklaruje {sur.strona or 'brak strony kodowej'}; "
                          "polskie znaki mogą być błędne. Sprawdź je i w razie potrzeby odczytaj plik z opcją --kodowanie utf-8", ""))
        elif obce and sur.strona and not znana:
            uwagi.append(("niepewny", f"nieobsługiwana albo błędna strona kodowa „{sur.strona}”, przyjęto cp1252; polskie znaki mogą być błędne. "
                          "Sprawdź je i w razie potrzeby odczytaj plik z opcją --kodowanie (np. cp1250, cp852)", ""))
        elif obce and not sur.strona:
            uwagi.append(("niepewny", "plik nie podaje strony kodowej, przyjęto cp1252; polskie znaki mogą być błędne. "
                          "Sprawdź je i w razie potrzeby odczytaj plik z opcją --kodowanie (np. cp1250, cp852)", ""))

    # Uchwyty: brakujące i powtórzone dostają w kopii numery spoza zakresu pliku.
    uzyte = {r.uchwyt for r in sur.rekordy if r.uchwyt}
    wolny = max((int(u, 16) for u in uzyte if _hex(u) and int(u, 16) < 1 << 60), default=0) + 1
    # ezdxf nadaje własne uchwyty od $HANDSEED w górę, więc zostawiamy mu ten zakres.
    wolny = max(wolny, 1 << 32)
    widziane, bez, zmiany = set(), 0, []  # zmiana = (od wiersza, do wiersza, nowe wiersze)
    for poz, r in _bez_seqend(sur):
        nowy = f"{wolny:X}"
        wolny += 1
        zmiany.append((poz, poz, [b"  0", b"SEQEND", b"  5", nowy.encode(), b"  8", r.warstwa.encode(sur.kodowanie, "replace")]))
        uwagi.append(("niepewny", f"obiekt {r.typ} {r.uchwyt} nie ma w pliku zakończenia (SEQEND); dopisano je w kopii roboczej, "
                      "część wierzchołków lub atrybutów może być zgubiona", nowy))
    for r in sur.rekordy:
        graficzny = r.sekcja in ("ENTITIES", "BLOCKS")
        if graficzny and (not _hex(r.uchwyt) or int(r.uchwyt, 16) == 0 or r.uchwyt in widziane):
            nowy = f"{wolny:X}"
            wolny += 1
            if not r.uchwyt:
                bez += 1
            else:
                uwagi.append(("niepewny", f"uchwyt „{r.uchwyt}” jest błędny albo powtórzony; w wyniku obiekt {r.typ} ma tymczasowy numer {nowy}", nowy))
            u = r.linia_uchwytu
            zmiany.append((r.od + 2, r.od + 2, [b"  5", nowy.encode()]) if u is None else (u + 1, u + 2, [nowy.encode()]))
        elif r.uchwyt:
            widziane.add(r.uchwyt)
    if zmiany:
        zmiana, nowe_linie, poz = True, [], 0
        for od, do, nowe in sorted(zmiany):
            nowe_linie += linie[poz:od] + nowe
            poz = do
        linie = nowe_linie + linie[poz:]
    if bez:
        uwagi.append(("ostrzeżenie", f"{bez} obiektów nie ma w pliku uchwytu; dostały tymczasowe numery (od {1 << 32:X}) według kolejności w pliku. "
                      "Przy kolejnej wersji rysunku te numery mogą wskazywać inne obiekty", ""))
    if not zmiana:
        return kopia, uwagi
    wynik = kat / "roboczy.dxf"
    wynik.write_bytes(b"\r\n".join(linie))
    return wynik, uwagi


def _bez_seqend(sur):
    """Obiekty z podobiektami bez znacznika końca: ezdxf odrzuca przez nie cały plik. Daje (wiersz wstawienia, obiekt)."""
    otwarty = poprzedni = None
    for r in [*sur.rekordy, None]:
        if otwarty and not (r and r.sekcja == otwarty.sekcja and r.typ in ("VERTEX", "ATTRIB")):
            if not (r and r.typ == "SEQEND"):
                yield poprzedni.do, otwarty
            otwarty = None
        if r and r.sekcja in ("ENTITIES", "BLOCKS") and (r.typ == "POLYLINE" or r.typ == "INSERT" and any(
                sur.linie[i].strip() == b"66" and sur.linie[i + 1].strip() == b"1" for i in range(r.od, r.do - 1, 2))):
            otwarty = r
        poprzedni = r


def _hex(u):
    try:
        return int(u, 16) >= 0 and u == norm(u)
    except ValueError:
        return False


def _to_utf8(wiersze):
    try:
        for x in wiersze:
            x.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False
