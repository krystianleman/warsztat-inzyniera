---
name: kosztorysy
description: "Odczyt kosztorysów i przedmiarów z plików ATH (Norma, Athenasoft) i XLSX: pozycje, działy, ceny, wartości, kontrola ilość × cena i sum. Użyj przy pytaniach o kosztorys, przedmiar, KNR, wartość robót."
---

# Kosztorysy

{{ZASADY}}

## Kosztorysy

Listy: `pozycje`, `dzialy`, `sumy`, `kolumny`, `zasoby`, `surowe`, `raport`. Pola pozycji: `lp`, `podstawa`, `opis`, `jm`, `ilosc`, `cena`, `wartosc` (z pliku), `wartosc_wyliczona` (ilość × cena).

- Wartość: `policz WYNIK pozycje --pole wartosc --miejsca 2`, według działów `--wg miejsce`. Gdy suma z pliku i wyliczona się różnią, podaj obie i wskaż pozycje z `raport`.
- ATH nie ma oficjalnego opisu. Pola o nieustalonym znaczeniu są zapisane, ale nieinterpretowane: nie zgaduj ich, a sumę całości każ porównać z wydrukiem z programu kosztorysowego.
- VAT, narzuty i brutto są tylko wypisane, niesprawdzone.
- Kilka arkuszy w pliku to osobne kosztorysy; nie sumuj ich razem bez pytania.

Porównanie kosztorysu z rysunkiem lub modelem: skill `zestawienia`.
