---
name: obliczenia-konstrukcji
description: "Pomocnicze obliczenia konstrukcyjne: charakterystyki przekrojów, reakcje, momenty i ugięcia belek i ram płaskich, zginanie przekroju żelbetowego. Użyj, gdy użytkownik chce policzyć belkę, ramę, przekrój lub zbrojenie."
---

# Obliczenia pomocnicze

{{ZASADY}}

## Obliczenia

Dane wpisujesz do pliku JSON i czytasz go poleceniem `warsztat DANE.json`. Wyniki: `pytaj WYNIK wyniki --pelne`, braki: `raport`. W odpowiedzi podawaj pole `zapis` (wartość zaokrąglona przez skrypt) z jednostką z wyniku; ugięcia i przemieszczenia są w mm. Wzory plików leżą w `${CLAUDE_PLUGIN_ROOT}/program/przyklady/`: `przekroje.json`, `belki_i_ramy.json`, `zelbet.json`. Opis pól: początek pliku `${CLAUDE_PLUGIN_ROOT}/program/obliczenia/wejscie.py`. Skopiuj wzór i podmień wartości.

- Do pliku trafiają tylko wartości od użytkownika lub z jego materiałów. O brakujące (klasa betonu, otulina, podpory, współczynniki, kombinacja) pytasz jednym zbiorczym pytaniem. Nie wstawiasz typowych.
- Do każdej odpowiedzi dodaj: „Obliczenie pomocnicze, wymaga sprawdzenia przez osobę z uprawnieniami”, normę z edycją i założenia z wyniku.
- Zakres: przekroje, belki i ramy płaskie liniowe, zginanie prostokątnego przekroju pojedynczo zbrojonego. Ścinania, zarysowania, nośności stali, stateczności, fundamentów i II rzędu program nie sprawdza: powiedz to, zamiast liczyć samodzielnie.
