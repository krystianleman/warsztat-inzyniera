# Licencje

Wtyczka jest na licencji GNU GPL 3 lub nowszej (plik `LICENSE`). Nie zawiera programów binarnych.

Instalator z GitHuba zawiera programy `dwg2dxf` i `dwgread` z LibreDWG 0.15 (GNU GPL 3 lub nowsza), uruchamiane jako osobne programy, bez zmian w kodzie i bez gwarancji. Tekst licencji jest obok nich, w `COPYING.txt`. Kod źródłowy: https://github.com/LibreDWG/libredwg/releases/tag/0.15 oraz https://ftp.gnu.org/gnu/libredwg/

ODA File Converter to bezpłatny, zamknięty program Open Design Alliance z własnymi warunkami (https://www.opendesign.com/guestfiles/oda_file_converter). Wtyczka go nie zawiera: instalator pobiera go ze strony producenta, sprawdza podpis i rozpakowuje bez instalowania w systemie.

Java (Eclipse Temurin JRE 21, GPL-2.0 z wyjątkiem Classpath) nie jest zawarta we wtyczce: instalator pobiera ją z oficjalnego wydania Adoptium i sprawdza sumę kontrolną. Jej licencje są w folderze `java/legal`.

Python pochodzi z python.org (licencja PSF). Poniższych bibliotek wtyczka nie zawiera: instalator pobiera je z PyPI. Licencje przepisano z metadanych pakietów.

| Biblioteka | Wersja | Licencja |
|---|---|---|
| affine | 3.0.1 | BSD-3-Clause |
| asttokens | 3.0.2 | Apache 2.0 |
| attrs | 26.1.0 | MIT |
| bcf-client | 0.9.0 | GNU General Public License v3 (GPLv3) |
| blinker | 1.9.0 | MIT License |
| certifi | 2026.11.20 | Mozilla Public License 2.0 (MPL 2.0) |
| cffi | 2.1.1 | MIT-0 |
| charset-normalizer | 3.5.3 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| colorama | 0.4.6 | BSD License |
| comm | 0.2.3 | BSD License |
| contourpy | 1.4.0 | BSD-3-Clause |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| cycler | 0.12.1 | BSD License |
| cytriangle | 3.0.2 | GNU Lesser General Public License v3 (LGPLv3) |
| defusedxml | 0.7.1 | Python Software Foundation License |
| elementpath | 5.1.4 | MIT |
| et_xmlfile | 2.0.0 | MIT License |
| executing | 2.3.0 | MIT License |
| ezdxf | 1.4.5 | MIT License |
| Flask | 3.1.3 | BSD-3-Clause |
| fonttools | 4.69.1 | MIT |
| idna | 3.22 | BSD-3-Clause |
| ifcopenshell | 0.9.0.post1 | LGPL-3.0-or-later |
| ifctester | 0.9.0 | GNU Lesser General Public License v3 or later (LGPLv3+) |
| ipython | 9.19.1 | BSD-3-Clause |
| ipython_pygments_lexers | 1.2.0 | BSD-3-Clause |
| ipywidgets | 8.1.9 | BSD License |
| isodate | 0.7.2 | BSD License |
| itsdangerous | 2.2.0 | BSD License |
| jedi | 0.20.2 | MIT License |
| Jinja2 | 3.1.6 | BSD License |
| jpype1 | 1.8.1 | Apache-2.0 |
| jupyterlab_widgets | 3.0.17 | BSD License |
| kiwisolver | 1.5.1 | BSD License |
| lark | 1.3.1 | MIT License |
| laspy | 2.7.0 | BSD-2-Clause |
| lxml | 6.2.1 | BSD-3-Clause |
| markdown-it-py | 4.4.0 | MIT License |
| MarkupSafe | 3.0.4 | BSD-3-Clause |
| matplotlib | 3.11.2 | Python Software Foundation License |
| matplotlib-inline | 0.2.2 | BSD-3-Clause |
| mdurl | 0.1.2 | MIT License |
| more-itertools | 11.2.1 | MIT |
| mpxj | 16.12.2 | LGPL-2.0-or-later |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| odfpy | 1.4.1 | Apache Software License |
| openpyxl | 3.1.5 | MIT License |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| parso | 0.8.8 | MIT License |
| pdfminer.six | 20260107 | MIT |
| pdfplumber | 0.11.11 | MIT License |
| pillow | 13.0.0 | MIT-CMU |
| prettytable | 3.19.0 | BSD-3-Clause |
| prompt_toolkit | 3.0.53 | BSD License |
| psutil | 7.2.2 | BSD-3-Clause |
| pure_eval | 0.2.4 | MIT License |
| pycparser | 3.12 | BSD-3-Clause |
| Pygments | 2.21.1 | BSD-2-Clause |
| PyNiteFEA | 3.4.0 | MIT |
| pyparsing | 3.3.4 | MIT |
| pypdfium2 | 5.16.0 | BSD-3-Clause, Apache-2.0, dependency licenses |
| pyproj | 3.8.0 | MIT |
| pystache | 0.6.8 | MIT License |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| python-docx | 1.2.0 | MIT License |
| quantiphy | 2.23 | MIT License |
| rasterio | 1.5.2 | BSD-3-Clause |
| requests | 2.34.2 | Apache Software License |
| rich | 15.0.0 | MIT License |
| scipy | 1.18.1 | BSD License |
| sectionproperties | 3.10.2 | MIT License |
| shapely | 2.2.0 | BSD-3-Clause |
| stack-data | 0.6.3 | MIT License |
| traitlets | 5.16.1 | BSD License |
| typing_extensions | 4.16.0 | PSF-2.0 |
| tzdata | 2026.6 | Apache-2.0 |
| urllib3 | 2.8.1 | MIT |
| wcwidth | 0.9.6 | MIT License |
| Werkzeug | 3.1.9 | BSD-3-Clause |
| widgetsnbextension | 4.0.16 | BSD License |
| xlsxwriter | 3.3.7 | BSD-2-Clause |
| xmlschema | 4.3.2 | MIT |
| xsdata | 26.12 | MIT |
