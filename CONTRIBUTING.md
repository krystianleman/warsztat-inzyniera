# Rozwój Warsztatu inżyniera

Repozytorium zawiera **pełne źródła**: kod programu, skille, skrypt składający wtyczkę i instalator oraz testy z plikami wzorcowymi. Poniżej wszystko, czego trzeba, żeby uruchomić testy, zbudować instalator i rozwijać projekt. Działa na Windows 10/11 x64; program i raporty są po polsku.

## Układ repozytorium
- `plugins/warsztat-inzyniera/program` — kod programu. Wejście: `warsztat.py` (uruchamia w środowisku instalatora) i `main.py` (polecenia). Moduły: `rdzen` (wspólne narzędzia, `WERSJA`), `cad` (DWG/DXF), `bim` (IFC/IDS), `dokumenty` (PDF/Word/Excel), `kosztorys`, `geo`, `harmonogram`, `obliczenia`, `pisma`, `zestawienia`, `indeks`.
- `plugins/warsztat-inzyniera/skills` — skille wtyczki (po jednym na obszar).
- `plugins/warsztat-inzyniera/program/wersje.txt` — przypięte wersje bibliotek Pythona.
- `skladanie` — `zloz.py` (składa wtyczkę i jednoplikowy instalator do `wydanie/`), `doinstaluj.py` (część instalatora, która pobiera biblioteki, LibreDWG, ODA i Javę), `zasady.md` (reguły pracy wtyczki), `README_wtyczki.md`.
- `testy` — `seria.py` (uruchamia wszystkie `test_*.py`), testy oraz `wzorce*/` (pliki wzorcowe: rysunki DWG/DXF z LibreDWG na GPL, pozostałe własne; IFC generowane).
- `.claude-plugin/marketplace.json` — manifest marketplace wtyczki.

`wydanie/`, `.venv/` i `__pycache__/` są poza repozytorium (`.gitignore`).

## Czego potrzebujesz
- **Python 3.12+**.
- **Biblioteki** z `plugins/warsztat-inzyniera/program/wersje.txt`.
- **LibreDWG 0.15** (`dwg2dxf.exe`, `dwgread.exe`) — odczyt DWG.
- **ODA File Converter** — druga, niezależna kontrola DWG (tryb „z ODA"). Bez niej LibreDWG działa, a brak drugiej kontroli trafia do raportu.
- **Java** (Adoptium) — tylko pliki `.mpp` (harmonogramy).

### Najszybciej: środowisko z instalatora (zalecane)
Pobierz i uruchom `Zainstaluj_Warsztat_inzyniera.cmd` z [wydania](https://github.com/krystianleman/warsztat-inzyniera/releases/latest). Instalator tworzy `%USERPROFILE%\.warsztat-inzyniera` z:
- `srodowisko\Scripts\python.exe` — Python 3.12 ze wszystkimi bibliotekami,
- `libredwg\` — LibreDWG, `oda\ODAFileConverter <wersja>\` — ODA, `java.txt` — ścieżka do Javy.

Masz wtedy wszystkie zależności bez ręcznej instalacji. Co jest, a czego brakuje, sprawdzisz poleceniem:
```powershell
python plugins\warsztat-inzyniera\program\warsztat.py stan
```

### Albo ręcznie
```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r plugins\warsztat-inzyniera\program\wersje.txt
```
LibreDWG 0.15 rozpakuj do dowolnego folderu, ODA zainstaluj, Javę wskaż zmienną `WARSZTAT_JAVA` (gdy testujesz `.mpp`).

## Zmienne środowiskowe
- `RELEASE_FOLDER_WERSJI` — folder `program`, z którego testy i `zloz.py` biorą kod. Ustaw na `...\plugins\warsztat-inzyniera\program`.
- `WARSZTAT_DANE` — folder danych (jak wyżej, domyślnie `~/.warsztat-inzyniera`). Program i testy szukają w nim `libredwg\` i `oda\`. ODA znajdywana jest też w `C:\Program Files\ODA\...` i w PATH; LibreDWG też w PATH.
- `WARSZTAT_LIBREDWG` — folder z `dwg2dxf.exe` i `dwgread.exe`; **potrzebny przy składaniu** (`zloz.py` wkłada LibreDWG do instalatora).
- `WARSZTAT_JAVA` — `java.exe` do `.mpp`.

## Testy
Cała seria (równolegle, domyślnie 3 moduły naraz):
```powershell
$env:RELEASE_FOLDER_WERSJI = "$PWD\plugins\warsztat-inzyniera\program"
$env:WARSZTAT_DANE = "$env:USERPROFILE\.warsztat-inzyniera"   # daje LibreDWG i ODA
python testy\seria.py
```
Pojedynczy moduł: `python testy\seria.py 1 test_cad_dwg`. Pojedynczy test: `python -m unittest testy.test_cad_dwg` (w folderze `testy`). Bez ODA część testów DWG użyje tylko LibreDWG.

## Budowa instalatora
```powershell
$env:RELEASE_FOLDER_WERSJI = "$PWD\plugins\warsztat-inzyniera\program"
$env:WARSZTAT_LIBREDWG = "<folder z dwg2dxf.exe i dwgread.exe>"
python skladanie\zloz.py
```
Wynik: `wydanie\wtyczka\` (katalog wtyczek Claude) i `wydanie\Zainstaluj Warsztat inżyniera.cmd`. Skrypt niczego nie wysyła.

Numer wersji jest w jednym miejscu: `plugins/warsztat-inzyniera/program/rdzen/__init__.py` (`WERSJA`).

## Zasada nadrzędna kodu
Twarde dane (liczby, sumy, jednostki, daty, kwoty, zaokrąglenia, porównania, numery i cytaty z pliku) tworzy **skrypt, nie model językowy**. Czego nie ma w wyniku — tego nie wiesz: brak i niepewność trafiają do raportu, a nie są zgadywane. Każda wartość ma ślad (plik, adres obiektu, a przy wyniku policzonym też działanie). Pełne reguły: [`skladanie/zasady.md`](skladanie/zasady.md). Nowy kod i testy trzymaj się tej zasady.

## Zgłoszenia i zmiany
- Błędy i propozycje: https://github.com/krystianleman/warsztat-inzyniera/issues. Nie dołączaj poufnych plików — repozytorium jest publiczne.
- Zmiany przez pull request. Przed wysłaniem uruchom pełną serię testów (`testy\seria.py`) i, jeśli ruszasz wydanie, sprawdź, że `zloz.py` składa instalator.
- Licencja: GPL-3.0-or-later (plik [`LICENSE`](LICENSE)).
