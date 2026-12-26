---
name: harmonogramy
description: "Harmonogramy robót: Primavera P6 (XER), MS Project (XML i MPP): zadania, terminy, powiązania, zapasy, ścieżka krytyczna, opóźnienia. Użyj przy pytaniach o terminy, kolejność robót i harmonogram."
---

# Harmonogramy

{{ZASADY}}

## Harmonogramy

Listy: `zadania`, `krytyczne` (według pliku), `krytyczne_policzone` (kontrola CPM programu), `powiazania`, `kalendarze`, `zasoby`, `przydzialy`, `wbs`, `raport`.

- Najpierw podaj daty i ścieżkę krytyczną z pliku, a różnice wobec kontroli CPM osobno, z powodem.
- Czas trwania ma jednostkę z pliku (zwykle godziny pracy). Na dni przelicza kalendarz zadania, nie Ty.
- `dni` liczy dni kalendarzowe, bez kalendarza pracy; powiedz to przy odpowiedzi.
- Skutek opóźnienia zadania: `warsztat opoznienie PLIK ZADANIE --dni N` (plik harmonogramu, nie folder wyniku; ZADANIE to adres, numer albo nazwa). Dni są robocze, według kalendarza zadania; `--godziny N` to godziny pracy. Domyślnie zadanie zaczyna się później, `--sposob czas` je wydłuża. Podaj nową datę końca, przesunięte zadania i wiersze `UWAGA`.
- Innych zmian planu (kilka opóźnień naraz, skrócenie, zmiana kolejności) program nie liczy. Nowych dat nie wyznaczaj sam: napisz „nie policzono” i odeślij do programu do harmonogramów.
