"""Stan norm sprawdzony 2026-12-26 w źródłach PKN. Same oznaczenia i daty, bez treści norm."""
SPRAWDZONO = "2026-12-26"
_KOM = "sklep.pkn.pl; Komunikaty Prezesa PKN nr 10/2026, 11/2026 i 12/2026"
_STR = "pkn.pl, strona „Eurokody” (stan: czerwiec 2026)"
_PRZEJ = ("wycofana i zastąpiona przez {}. NIEPOTWIERDZONE, czy nadal aktualna w ocenie zgodności: Komunikat PKN 10/2026 podawał termin 2028-03-31, "
          "ale w nowszych wykazach (11/2026 i 12/2026) tej normy już nie ma")

# oznaczenie: (generacja, stan, źródło)
NORMY = {
    "PN-EN 1990:2004": (1, "wycofana i zastąpiona przez PN-EN 1990:2025-10; Eurokody 1. edycji mają być wycofane najpóźniej 2028-03-31", "sklep.pkn.pl; " + _STR),
    "PN-EN 1990:2025-10": (2, "opublikowana 2025-10-23 (EN 1990:2023), wersja polska 2026-06-22; załączniki A.3–A.6 dojdą ze zmianą A1", "sklep.pkn.pl"),
    "PN-EN 1992-1-1:2008": (1, _PRZEJ.format("PN-EN 1992-1-1:2024-05"), _KOM),
    "PN-EN 1992-1-1:2024-05": (2, "opublikowana 2024-05-17 (EN 1992-1-1:2023)", "sklep.pkn.pl"),
    "PN-EN 1993-1-1:2006": (1, _PRZEJ.format("PN-EN 1993-1-1:2024-10"), _KOM),
    "PN-EN 1993-1-1:2024-10": (2, "opublikowana 2024-10-10 (EN 1993-1-1:2022)", "sklep.pkn.pl"),
}
UWAGI = [
    ("Mieszanie edycji", "PKN: nie należy mieszać Eurokodów z 1. i 2. edycji; załącznik krajowy 1. edycji stosuje się tylko z nią", _STR),
    ("Załączniki krajowe do 2. edycji", "mają powstać w późniejszym terminie", _STR),
    ("NIEPOTWIERDZONE", "którą edycję wskazują dziś przepisy techniczno-budowlane i umowa: sprawdź przed użyciem", ""),
    ("NIEPOTWIERDZONE", "wartości z załączników krajowych (np. współczynniki częściowe): program ich nie zna, bierze liczby z pliku", ""),
]


def tabela():
    return [[n, f"{g}. edycja", s, z, SPRAWDZONO] for n, (g, s, z) in NORMY.items()] + [[n, "", s, z, SPRAWDZONO] for n, s, z in UWAGI]


def generacja(norma):
    return NORMY[norma][0] if norma in NORMY else None
