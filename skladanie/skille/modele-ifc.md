---
name: modele-ifc
description: "Odczyt modeli BIM w formacie IFC: elementy, kondygnacje, materiały, właściwości, ilości (Qto) oraz kontrola wymagań IDS. Użyj przy plikach .ifc, .ifczip i .ids."
---

# Modele IFC

{{ZASADY}}

## Modele

Listy: `elementy`, `bez_ilosci`, `struktura`, `kondygnacje`, `typy`, `ilosci`, `wlasciwosci`, `ids`, `ids_wymagania`, `raport`. Typ to klasa IFC (`--typ IfcWall`), miejsce to kondygnacja.

- Ilości: `policz WYNIK ilosci --pole wartosc --nazwa NetVolume --wg typ`. Netto i brutto to różne wielkości; zawsze mów, której używasz.
- Elementy z listy `bez_ilosci` nie weszły do sumy. Podaj ich liczbę. Odczyt z `--licz-ilosci` liczy brakujące z bryły pod nazwami „objętość bryły” i „pole powierzchni bryły” (nie `NetVolume`), a element dostaje pole `ilosci_policzone`. To cała bryła bez otworów, ze wszystkimi warstwami ściany, więc podaj ją osobno i nie nazywaj objętością samego betonu.
- Kontrola wymagań: `warsztat MODEL.ifc --ids WYMAGANIA.ids`, potem listy `ids_wymagania` i `ids`. Wynik „niepewne” to nie „spełnia”: trzeba go sprawdzić ręcznie.
- Położenia i kształtu elementów wynik nie podaje.
