"""Formaty, których moduł nie czyta: rozpoznanie i rada, jak zapisać plik. Tylko biblioteka standardowa."""
import re
import struct

WORD, EXCEL = "Otwórz go w Wordzie lub LibreOffice i zapisz jako DOCX", "Otwórz go w Excelu lub LibreOffice i zapisz jako XLSX"
RADY = {"DOC": f"to stary format Worda (DOC), którego program nie czyta. {WORD}",
        "XLS": f"to stary format Excela (XLS), którego program nie czyta. {EXCEL}",
        "XLSB": f"to binarny skoroszyt (XLSB), którego program nie czyta. {EXCEL}",
        "RTF": f"to dokument RTF, którego program nie czyta. {WORD}",
        "Word 2003 XML": f"to dokument Word 2003 XML, którego program nie czyta. {WORD}",
        "Excel 2003 XML": f"to arkusz Excel 2003 XML, którego program nie czyta. {EXCEL}",
        "Office z hasłem": "plik Office jest zaszyfrowany hasłem. Otwórz go hasłem i zapisz kopię bez hasła (Plik > Informacje > Chroń)"}


def _wpisy_ole(f):
    """Nazwy wpisów pliku złożonego OLE: łańcuch sektorów katalogu przez tablicę FAT."""
    f.seek(0)
    n = f.read(512)
    if len(n) < 512:
        return set()
    rozm = 1 << min(struct.unpack_from("<H", n, 30)[0], 12)

    def sektor(i):
        f.seek((i + 1) * rozm)
        return f.read(rozm)
    s, d, ile = (struct.unpack_from("<I", n, p)[0] for p in (48, 68, 72))
    difat, wy, byly = list(struct.unpack_from("<109I", n, 76)), set(), set()
    for _ in range(min(ile, 10000)):
        t = sektor(d) if d < 0xFFFFFFFA else b""
        if len(t) < rozm:
            break
        *cz, d = struct.unpack(f"<{rozm // 4}I", t)
        difat += cz
    while s < 0xFFFFFFFA and s not in byly:
        byly.add(s)
        t = sektor(s)
        for i in range(0, len(t) - 127, 128):
            dl = struct.unpack_from("<H", t, i + 64)[0]
            if 2 < dl <= 64:
                wy.add(t[i:i + dl - 2].decode("utf-16-le", "replace"))
        k = s // (rozm // 4)
        fat = sektor(difat[k]) if k < len(difat) and difat[k] < 0xFFFFFFFA else b""
        if len(fat) < rozm:
            break
        s = struct.unpack_from("<I", fat, s % (rozm // 4) * 4)[0]
    return wy


def rozpoznaj(plik):
    with open(plik, "rb") as f:
        p = f.read(2048)
        if p.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            w = _wpisy_ole(f)
            return ("Office z hasłem" if "EncryptedPackage" in w else "DOC" if "WordDocument" in w else "XLS" if w & {"Workbook", "Book"} else None)
    if re.match(rb"\x09[\x00\x02\x04]\x04\x00|\x09[\x00\x02\x04]\x06\x00", p):  # Excel 2–4 bez OLE
        return "XLS"
    if p.startswith((b"\xdb\xa5", b"\x31\xbe\x00\x00")):  # Word 2 i Word dla DOS
        return "DOC"
    if p.startswith(b"{\\rtf"):
        return "RTF"
    m = re.search(rb'<\?mso-application\s+progid="(Word\.Document|Excel\.Sheet)"', p)
    return {b"Word.Document": "Word 2003 XML", b"Excel.Sheet": "Excel 2003 XML"}[m[1]] if m else None
