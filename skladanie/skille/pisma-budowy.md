---
name: pisma-budowy
description: "Dokumenty budowy w Wordzie i Excelu: protokół odbioru (częściowy, końcowy, robót zanikających), protokół narady i konieczności, wniosek o zatwierdzenie materiału, obmiar robót, notatka służbowa, wypełnianie własnego szablonu DOCX. Użyj, gdy użytkownik chce przygotować takie pismo."
---

# Dokumenty budowy

{{ZASADY}}

## Tworzenie

1. `warsztat pisma wzor` wypisuje rodzaje, a `warsztat pisma wzor RODZAJ --wynik FOLDER` zapisuje plik danych z opisem pól.
2. Wypełnij go tym, co podał użytkownik lub co jest w jego plikach. Brakujące pola zostaw puste: dokument oznaczy je „DO UZUPEŁNIENIA”. Nie wymyślaj nazwisk, dat, numerów ani ustaleń.
3. `warsztat pisma utworz DANE.json` tworzy DOCX, a dla obmiaru także XLSX. Szablon użytkownika: `warsztat pisma wypelnij SZABLON.docx DANE.json` ze znacznikami `{{pole}}`.
4. Podaj użytkownikowi ścieżkę i listę braków. Kod 1 = są braki.

Liczby wstawia skrypt. W polu z liczbą wpisz odwołanie zamiast wartości:

- z odczytu: `{"z": "FOLDER WYNIKU", "lista": "ilosci", "filtry": {"typ": "IfcWall", "nazwa": "NetVolume"}, "pole": "wartosc", "dzialanie": "suma", "na": "m3", "miejsca": 2}`
- liczba sztuk: `{"z": "FOLDER WYNIKU", "lista": "wstawienia", "filtry": {"warstwa": "SLUPY", "miejsce": "Model"}, "dzialanie": "liczba"}`, bez `pole`
- ze wzoru: `{"wzor": "a*b", "dane": {"a": 2.5, "b": 4}, "jednostka": "m2", "miejsca": 2}`
- podana przez użytkownika: sama liczba albo `{"wartosc": 1250, "jednostka": "mm", "na": "m"}`

W obmiarze działanie zapisujesz tekstem, np. `2*12,5*0,6`; wynik liczy skrypt. Obok dokumentu powstaje plik `_slad.json` z pochodzeniem każdej liczby. Podpisy zostają puste.
