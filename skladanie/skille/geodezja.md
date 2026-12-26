---
name: geodezja
description: "Dane geodezyjne: GML, pliki tekstowe z punktami, LAS i LAZ, GeoTIFF, układy PL-2000 i PL-1992, przeliczanie współrzędnych, układy wysokości, objętość wykopu i nasypu. Użyj przy mapach, pomiarach i robotach ziemnych."
---

# Geodezja

{{ZASADY}}

## Geodezja

Listy: `punkty`, `klasy`, `pasma`, `masy`, `uklady`, `raport`.

- Układ, którego plik nie podaje, podaje użytkownik: `--uklad-epsg KOD` (2176–2179 = PL-2000 strefy 5–8, 2180 = PL-1992), `--uklad-wysokosci`. Nie zgaduj go z wyglądu współrzędnych.
- Plik tekstowy bez nagłówka: `--kolumny-punktow nr,n,e,h,kod` (n = północ, e = wschód).
- Przeliczenie: `--na-epsg KOD`. Wysokości między PL-KRON86-NH i PL-EVRF2007-NH program nie przelicza; różnica układów wysokości musi być w odpowiedzi.
- Roboty ziemne: `warsztat TEREN --rzedna H` albo `--powierzchnia PROJEKT`. Razem z wynikiem podaj metodę i założenia z listy `masy`, zwłaszcza to, że teren wklęsły jest wypełniany do otoczki.
