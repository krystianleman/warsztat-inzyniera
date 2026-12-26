---
name: zestawienia
description: "Porównanie dwóch wersji pliku (co dodano, usunięto, zmieniono), przedmiar ilości z rysunku DWG/DXF lub modelu IFC do Excela oraz zgodność przedmiaru z kosztorysem. Użyj przy „co się zmieniło”, „zrób przedmiar”, „ile metrów”, „czy kosztorys zgadza się z rysunkiem”."
---

# Zestawienia

{{ZASADY}}

## Porównanie wersji

`warsztat rewizje STARY NOWY [--tolerancja LICZBA] [--wynik FOLDER]`. Kod 0 = brak różnic, 1 = różnice albo zastrzeżenie. „Bez różnic” mów tylko przy kodzie 0.

- Wymień użytkownikowi każdą zmianę treści, także zmienione teksty i opisy; to one niosą klasy betonu, numery rewizji i uwagi. Gdy podgląd kończy się na „pokazano N z M”, resztę podaje `--pokaz M`.
- Kategorii „szczegół zapisu” nie wymieniaj, podaj samą ich liczbę. Zastrzeżenia o różnych formatach i czytnikach przekaż.
- Żadnej zmiany treści nie nazywaj „szumem”, jeśli nie sprawdzisz jej pól (`pytaj WYNIK obiekty --uchwyt Z5`).

## Przedmiar

`warsztat przedmiar PLIK [--jednostka mm] [--uklad NAZWA --skala N] [--z-ukrytymi] [--wynik FOLDER]` tworzy XLSX, w którym każda pozycja ma numery obiektów. Potem `pytaj` i `policz` na folderze wyniku: listy `obiekty` (pozycje, pole `ilosc`), `zrodla` (wartość każdego obiektu osobno, już w m lub m2), `pominiete`, `podwojne`.

- Jednostkę, której rysunek nie ma, podaje użytkownik.
- Powiedz, ile obiektów pominięto i dlaczego oraz ile jest możliwych podwójnych policzeń. Program niczego nie odejmuje.
- To ilości z rysunku, a nie przedmiar według reguł KNR: potrąceń otworów i naddatków nie ma.

## Zgodność z kosztorysem

1. `warsztat zgodnosc PRZEDMIAR KOSZTORYS --wzor-mapy mapa.xlsx` tworzy listę pozycji do powiązania.
2. Powiązania ustala użytkownik. Propozycje z pliku pokaż jako propozycje i poproś o potwierdzenie.
3. `warsztat zgodnosc PRZEDMIAR KOSZTORYS --mapa mapa.xlsx [--tolerancja PROCENT]`.

Pozycja „zgodne” ze statusem niepewnym nie jest potwierdzona.
