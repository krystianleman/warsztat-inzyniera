# Licencje

Wtyczka jest na licencji GNU GPL 3 lub nowszej (plik `LICENSE`). Nie zawiera programów binarnych.

Instalator z GitHuba zawiera programy `dwg2dxf` i `dwgread` z LibreDWG 0.15 (GNU GPL 3 lub nowsza), uruchamiane jako osobne programy, bez zmian w kodzie i bez gwarancji. Tekst licencji jest obok nich, w `COPYING.txt`. Kod źródłowy: https://github.com/LibreDWG/libredwg/releases/tag/0.15 oraz https://ftp.gnu.org/gnu/libredwg/

ODA File Converter to bezpłatny, zamknięty program Open Design Alliance z własnymi warunkami (https://www.opendesign.com/guestfiles/oda_file_converter). Wtyczka go nie zawiera: instalator pobiera go ze strony producenta, sprawdza podpis i rozpakowuje bez instalowania w systemie.

Java (Eclipse Temurin JRE 21, GPL-2.0 z wyjątkiem Classpath) nie jest zawarta we wtyczce: instalator pobiera ją z oficjalnego wydania Adoptium i sprawdza sumę kontrolną. Jej licencje są w folderze `java/legal`.

Python pochodzi z python.org (licencja PSF). Poniższych bibliotek wtyczka nie zawiera: instalator pobiera je z PyPI. Licencje przepisano z metadanych pakietów.
