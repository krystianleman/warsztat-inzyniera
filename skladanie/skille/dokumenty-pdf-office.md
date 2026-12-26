---
name: dokumenty-pdf-office
description: "Odczyt dokumentów PDF, Word (DOCX) i Excel (XLSX): opisy techniczne, specyfikacje, umowy, tabele, zmiany śledzone, komentarze, skany przez OCR. Użyj przy pytaniach o treść dokumentacji opisowej oraz rysunków w PDF."
---

# PDF, Word, Excel

{{ZASADY}}

## PDF

Listy: `strony`, `teksty`, `tabele`, `skale`, `adnotacje`, `zalaczniki`, `obrazy`, `ocr`, `zakladki`, `raport`. Miejsce to strona.

- Strona bez tekstu to skan i jest zgłoszona jako nieodczytana. Odczyt z `--ocr` czyta ją, ale wynik zawsze jest niepewny: ważne liczby każ sprawdzić na obrazie strony.
- Długości z PDF nie wyliczaj ze skali. Podaj tylko wymiary wypisane na rysunku.
- Hasło podaje użytkownik: `--haslo`.

## Word i Excel

Listy: `akapity`, `naglowki`, `tabele`, `przypisy`, `zmiany`, `komentarze`, `arkusze`, `komorki`, `formuly`, `nazwy`.

- Komórka: `pytaj WYNIK komorki --uchwyt "Arkusz!C2"`. Suma kolumny: `policz WYNIK komorki --warstwa ARKUSZ --miejsce C --pole wartość`; w dużym arkuszu `--pole komórki.C`.
- Pole `NIEZATWIERDZONA ZMIANA` przy akapicie: podaj obie wartości, poprzednią i nową, oraz to, że zmiany nikt jeszcze nie zatwierdził. Która obowiązuje, rozstrzyga użytkownik.
- Numerów nadawanych przez Worda („§ 3”, „1.2”) w wyniku nie ma. Wskaż miejsce nagłówkiem i cytatem.
- DOC i XLS trzeba najpierw zapisać jako DOCX i XLSX.

XLSX, który jest kosztorysem, czyta skill `kosztorysy`.
