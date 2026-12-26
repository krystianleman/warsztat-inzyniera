---
name: warsztat
description: "Start pracy z materiałami budowlanymi: cały folder projektu lub wiele plików naraz, wyszukiwanie w dokumentacji (PDF, Word, Excel, CAD, IFC), rachunki i zamiana jednostek, stan instalacji Warsztatu. Użyj, gdy użytkownik wskazuje folder budowy, pyta „gdzie jest…”, „w którym dokumencie…”, „policz”, „przelicz” albo nie wiadomo, który moduł wybrać."
---

# Warsztat inżyniera

{{ZASADY}}

## Folder z wieloma plikami

Od kilku plików wzwyż pracuj na indeksie, a nie plik po pliku.

- `warsztat indeks FOLDER` czyta wszystko równolegle, za drugim razem tylko pliki nowe i zmienione. Duży folder uruchom w tle i powiedz o tym użytkownikowi.
- `warsztat indeks szukaj FOLDER SŁOWA` szuka fragmentów słów; `--fraza` dokładny ciąg, `--cale` całe słowa (numery typu K-12), `--modul M`, `--plik FRAGMENT`, `--policz plik`.
- `warsztat indeks stan FOLDER` rozlicza pliki: przeczytane, częściowo, nieodczytane, pominięte. Z `--plik NAZWA` podaje ścieżkę wyniku dla `pytaj` i `policz`.

„Nie znaleziono” jest pewne tylko wtedy, gdy kod wyjścia to 0. Przy kodzie 1 podaj, ilu plików nie dało się przeszukać (skany, archiwa, uszkodzone). Szukaj też innych form i skrótów tego samego określenia, zanim powiesz, że czegoś nie ma.

## Który skill dalej

| Materiał lub zadanie | Skill |
|---|---|
| DWG, DXF | rysunki-dwg-dxf |
| IFC, IDS | modele-ifc |
| PDF, Word, Excel | dokumenty-pdf-office |
| kosztorys, przedmiar w ATH lub XLSX | kosztorysy |
| GML, punkty, LAS, GeoTIFF, roboty ziemne | geodezja |
| XER, MS Project | harmonogramy |
| belki, ramy, przekroje, żelbet | obliczenia-konstrukcji |
| porównanie wersji, przedmiar z rysunku, zgodność z kosztorysem | zestawienia |
| protokół, wniosek materiałowy, obmiar, notatka | pisma-budowy |

## Szybsza powłoka (opcjonalnie)

Jeśli w sesji jest narzędzie `fastsh`, wolno nim: znaleźć pliki po nazwie i rozszerzeniu, uruchamiać polecenia `warsztat` równolegle, przeszukiwać pliki tekstowe. Nie wolno nim: szukać treści w PDF, DOCX, XLSX, DWG i IFC (brak trafień nic tam nie znaczy, od tego jest `indeks szukaj`), liczyć przez `awk`, ani brać uciętej odpowiedzi za całość. Bez fastsh działa zwykła powłoka.

`warsztat stan` pokazuje, co jest zainstalowane, a czego brakuje. Braki uzupełnia instalator, który uruchamia użytkownik.
