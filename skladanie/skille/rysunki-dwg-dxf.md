---
name: rysunki-dwg-dxf
description: "Dokładny odczyt rysunków CAD DWG i DXF: wymiary, teksty, warstwy, bloki i ich liczba, tabliczki, tabele, układy, jednostki. Także zamiana DWG na DXF, DXF na DWG i zapis do starszej wersji AutoCAD. Użyj przy każdym zadaniu z plikiem .dwg lub .dxf."
---

# Rysunki DWG i DXF

{{ZASADY}}

## Rysunki

Listy: `wymiary`, `teksty`, `wstawienia` (bloki), `zagniezdzone`, `warstwy`, `bloki`, `uklady`, `tabele`, `xref`, `obiekty`, `raport`.

- `--miejsce Model` to model, inne miejsca to arkusze, a `blok: NAZWA` to definicja bloku. Sztuki licz z `wstawienia`, z `--miejsce Model`, a nie z obiektów w definicjach.
- W wymiarach rozróżniaj wartość zmierzoną z geometrii i tekst wpisany ręcznie. Gdy się różnią, podaj obie.
- Bloki dynamiczne mają nazwę w `geometria.blok_dynamiczny`, a atrybuty w `geometria.atrybuty`.
- Jednostkę podaje `podsumowanie`. Przy „nieustawiona” albo sprzecznej zapytaj użytkownika.
- `--niewidoczne` pokazuje obiekty z warstw wyłączonych i zamrożonych. Powiedz, gdy odpowiedź ich dotyczy.
- Pliki DXF ze złymi polskimi znakami: odczyt z `--kodowanie cp1250` lub `cp852`.
- Odnośniki (`xref`) to osobne pliki; ich treści w tym rysunku nie ma.

## Zamiana formatu lub wersji

`warsztat zamien PLIK_LUB_FOLDER --na DWG|DXF|DXB [--wersja 2018|2013|2010|2007|2004|2000|14|13|R12] [--podfoldery] [--napraw] [--wynik FOLDER]`

- Wyniki trafiają do folderu `zamienione`; oryginały zostają, a istniejących plików program nie nadpisuje. Zapisuje ODA, bez jego okna.
- Nowszy AutoCAD (2019 i dalej) używa wersji 2018. DXB to binarny DXF, z rozszerzeniem `.dxf`.
- Podaj z podsumowania, ile plików zamieniono, a ile nie, i przekaż każdą `UWAGA`. Czy treść jest ta sama, sprawdza `warsztat rewizje STARY NOWY`.
- `--napraw` włączaj tylko na prośbę albo gdy zwykła zamiana się nie udała: zmienia treść bez wykazu zmian.

Długości, pola i liczba elementów na całym rysunku: skill `zestawienia`, polecenie `przedmiar`.
