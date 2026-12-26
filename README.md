# Warsztat inżyniera

Wtyczka do Claude Code na Windows, która dokładnie czyta pliki budowlane i robi z nich gotowe dokumenty. Liczby tworzy skrypt, nie model językowy. Czego nie udało się odczytać albo co jest niepewne, trafia do raportu.

| Obszar | Pliki i zadania |
|---|---|
| Rysunki | DWG, DXF: warstwy, bloki, wymiary, teksty, tabele; zamiana DWG/DXF między wersjami |
| Modele | IFC, ifcZIP, kontrola wymagań IDS, ilości |
| Dokumenty | PDF (także skany przez OCR Windows), Word, Excel |
| Kosztorysy | ATH, XLSX: pozycje i sprawdzenie sum |
| Geodezja | GML, punkty, LAS/LAZ, GeoTIFF, układy współrzędnych, wykop i nasyp |
| Harmonogramy | Primavera XER, MS Project XML i MPP: ścieżka krytyczna, skutek opóźnienia zadania |
| Obliczenia pomocnicze | przekroje, belki, ramy, żelbet |
| Zestawienia | porównanie rewizji, przedmiar do Excela, zgodność z kosztorysem |
| Pisma | protokoły, obmiary, wnioski materiałowe w Wordzie i Excelu |

## Instalacja
Potrzebne: Windows 10/11 x64 i Claude Code (w programie Claude na komputer: zakładka Code). Nie działa w czacie w przeglądarce ani w telefonie.

**Jednym plikiem:** pobierz `Zainstaluj_Warsztat_inzyniera.cmd` z [wydania](https://github.com/krystianleman/warsztat-inzyniera/releases/latest) i uruchom. Plik nie ma podpisu cyfrowego, więc Windows może ostrzec; sumę SHA-256 podaje strona wydania.

**Z Claude Code** (sama wtyczka, bez bibliotek i konwerterów; do pracy potrzebuje jeszcze powyższego instalatora, który wykryje ją i nie doda drugiej):
```
claude plugin marketplace add krystianleman/warsztat-inzyniera
claude plugin install warsztat-inzyniera@warsztat-inzyniera
```

## Przykłady
- „Ile okien jest na rzucie `A-01 rew2.dxf`, a ile w kosztorysie hali?”
- „Co się zmieniło między rewizją 1 a 2 tego rysunku?”
- „Jeśli ławy opóźnią się o 2 dni robocze, kiedy skończy się budowa?”
- „Zrób w Wordzie protokół odbioru zbrojenia słupów; ilość weź z rysunku.”

## Co pobiera i gdzie pisze
- Pisze w `%USERPROFILE%\.warsztat-inzyniera` (ok. 1 GB: środowisko, biblioteki, indeksy) i w folderach wyników, domyślnie obok czytanego pliku. Oryginałów nie zmienia.
- Sama wtyczka niczego nie pobiera. Robi to instalator uruchomiony przez Ciebie: Pythona 3.12 z python.org (gdy go brak), biblioteki z PyPI, Javę z Adoptium (do MPP) i ODA File Converter z opendesign.com. Podpisy Pythona i ODA oraz suma Javy są sprawdzane. ODA File Converter to osobny program z własnymi warunkami i nie jest tu rozpowszechniany. LibreDWG jest w pliku instalatora.
- Pliki czyta lokalnie i nigdzie ich nie wysyła. To, co Claude przeczyta z wyników, staje się częścią Twojej rozmowy z Claude.
- Odinstalowanie: `Zainstaluj_Warsztat_inzyniera.cmd /odinstaluj`.

## Ograniczenia
- Wersja 0.1.1. Sprawdzona na plikach wzorcowych i próbnych, a nie na dużym zbiorze prawdziwych projektów. Prawdziwych plików MPP i ATH z Normy jeszcze nie sprawdzono.
- Obliczenia są pomocnicze. Nie zastępują projektanta ani sprawdzenia przez osobę z uprawnieniami.
- RVT nie jest czytany; wyeksportuj model do IFC.

Problemy: https://github.com/krystianleman/warsztat-inzyniera/issues. Nie dołączaj poufnych plików, repozytorium jest publiczne.

## Repozytorium
- `plugins/warsztat-inzyniera`: wtyczka; kod programu jest w `program`.
- `testy`: testy i pliki wzorcowe (rysunki DWG/DXF z LibreDWG na GPL, pozostałe własne).
- `skladanie`: źródła skilli, skrypt składający wtyczkę oraz instalator razem z częścią, która pobiera biblioteki (`doinstaluj.py`).

Pełny opis rozwoju (zależności, środowisko, zmienne, testy, budowa) jest w [`CONTRIBUTING.md`](CONTRIBUTING.md). W skrócie (Python 3.12, biblioteki z `plugins/warsztat-inzyniera/program/wersje.txt`, LibreDWG i ODA z folderu danych lub z instalatora):
```
$env:RELEASE_FOLDER_WERSJI = "$PWD\plugins\warsztat-inzyniera\program"
$env:WARSZTAT_DANE = "$env:USERPROFILE\.warsztat-inzyniera"   # LibreDWG i ODA dla testów
python testy/seria.py
$env:WARSZTAT_LIBREDWG = "<folder z dwg2dxf.exe i dwgread.exe>"   # tylko do składania
python skladanie/zloz.py
```

## Licencja
GPL-3.0-or-later. Instalator zawiera niezmienione programy LibreDWG 0.15 (GPL-3.0-or-later); ich źródła są dołączone do wydania. Biblioteki: `plugins/warsztat-inzyniera/LICENCJE.md`. DWG i AutoCAD to znaki towarowe Autodesk, Inc. Projekt nie jest związany z Autodesk, Open Design Alliance ani Anthropic.

## In English
A Claude Code plugin for Windows that reads construction files (DWG, DXF, IFC, PDF, cost estimates, survey data, schedules, Word, Excel), compares revisions, makes quantity take-offs and fills in site documents. Every number comes from a script, never from the language model, and anything unread or uncertain is reported. The program and its reports are in Polish.
