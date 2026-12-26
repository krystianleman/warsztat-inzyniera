"""Wzorce PDF tworzone w chwili testu: reportlab (opis, tabela, skan) i ręcznie złożone obiekty (warstwy, obrót, uszkodzenia).
Czcionkę bierze z Windows; plików PDF ani czcionek nie zapisuje się w projekcie."""
import io
import zlib

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import pdfencrypt
from reportlab.lib.colors import black
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

ARIAL = r"C:\Windows\Fonts\arial.ttf"
MM = 72 / 25.4
OPIS = ["Opis techniczny – ściany żelbetowe, zażółć gęślą jaźń", "Beton C30/37, stal B500SP, otulina 35 mm", "Skala 1:100"]
TABELA = [["Poz.", "Opis", "Ilość", "Jedn."], ["1", "Ława żelbetowa", "12,50", "m³"], ["2", "Ściana gr. 24 cm", "148,3", "m²"], ["3", "Śruba M16", "96", "szt."]]
SKAN = ["ŚCIANA NOŚNA", "Beton C30/37", "Otulina 35 mm"]


def _plotno(plik, rozmiar=A4, **k):
    if "Arial" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("Arial", ARIAL))
    return canvas.Canvas(str(plik), pagesize=rozmiar, invariant=1, **k)


def opis(plik, haslo=None, wlasciciel=None):
    """2 strony: A4 z opisem i tabelą, A3 poziomo z rysunkiem i napisem obróconym o 90°."""
    szyfr = pdfencrypt.StandardEncryption(haslo or "", wlasciciel, canPrint=0, canCopy=0, canModify=1, canAnnotate=1, strength=128) if haslo or wlasciciel else None
    c = _plotno(plik, encrypt=szyfr)
    c.setTitle("Opis próbny")
    c.setFont("Arial", 11)
    for i, t in enumerate(OPIS):
        c.drawString(20 * MM, (297 - 20 - 8 * i) * MM, t)
    t = Table(TABELA, colWidths=[15 * MM, 60 * MM, 25 * MM, 20 * MM], rowHeights=8 * MM)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, black), ("FONT", (0, 0), (-1, -1), "Arial", 10)]))
    t.wrapOn(c, 0, 0)
    t.drawOn(c, 20 * MM, 200 * MM)
    c.linkURL("https://example.com/norma", (20 * MM, 100 * MM, 40 * MM, 105 * MM))
    c.bookmarkPage("a")
    c.addOutlineEntry("Rozdział żelbet", "a")
    c.showPage()
    c.setPageSize((420 * MM, 297 * MM))
    c.setFont("Arial", 10)
    c.line(50 * MM, 50 * MM, 150 * MM, 50 * MM)
    c.line(50 * MM, 50 * MM, 50 * MM, 120 * MM)
    c.drawString(90 * MM, 52 * MM, "5400")
    c.drawString(200 * MM, 52 * MM, "OSOBNY NAPIS")
    c.saveState()
    c.translate(48 * MM, 80 * MM)
    c.rotate(90)
    c.drawString(0, 0, "Oś łącznika")
    c.restoreState()
    c.showPage()
    c.save()


def obraz_skanu():
    o = Image.new("L", (1240, 1754), 255)
    r = ImageDraw.Draw(o)
    for i, t in enumerate(SKAN):
        r.text((150, 200 + 140 * i), t, 0, ImageFont.truetype(ARIAL, 48))
    b = io.BytesIO()
    o.save(b, "PNG")
    b.seek(0)
    return ImageReader(b)


def skan(plik, dopisek="", warstwa=""):
    """Strona A4 z samym obrazem 150 dpi; dopisek = widoczny napis na skanie, warstwa = niewidoczny tekst jak z OCR."""
    c = _plotno(plik)
    c.drawImage(obraz_skanu(), 0, 0, *A4)
    if dopisek:
        c.setFont("Arial", 9)
        c.drawString(20 * MM, 15 * MM, dopisek)
    if warstwa:
        t = c.beginText(25 * MM, 250 * MM)
        t.setFont("Arial", 12)
        t.setTextRenderMode(3)
        t.textLine(warstwa)
        c.drawText(t)
    c.showPage()
    c.save()


def strumien(tresc, slownik=""):
    d = tresc.encode("latin-1") if isinstance(tresc, str) else tresc
    return f"<< {slownik} /Length {len(d)} >> stream\n".encode("latin-1") + d + b"\nendstream"


def flate(tresc, slownik=""):
    return strumien(zlib.compress(tresc.encode("latin-1") if isinstance(tresc, str) else tresc), slownik + " /Filter /FlateDecode")


def zloz(plik, obiekty, korzen=1):
    """PDF z gotowych obiektów {numer: treść}; tablica xref liczona z prawdziwych położeń."""
    w, polozenia = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"), {}
    for n, t in obiekty.items():
        polozenia[n] = len(w)
        w += f"{n} 0 obj\n".encode() + (t.encode("latin-1") if isinstance(t, str) else t) + b"\nendobj\n"
    x, ile = len(w), max(obiekty) + 1
    w += f"xref\n0 {ile}\n0000000000 65535 f \n".encode()
    for n in range(1, ile):
        w += f"{polozenia[n]:010d} 00000 n \n".encode() if n in polozenia else b"0000000000 00000 f \n"
    w += f"trailer << /Size {ile} /Root {korzen} 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    plik.write_bytes(w)
    return plik


HELV = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"


def jedna(tresc, strona="", katalog="", dodatkowe=None, zasoby="/Font << /F1 5 0 R >>", ramka="0 0 600 400"):
    """Obiekty PDF z jedną stroną: 1 katalog, 2 drzewo, 3 strona, 4 treść, 5 Helvetica."""
    return {1: f"<< /Type /Catalog /Pages 2 0 R {katalog} >>", 2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: f"<< /Type /Page /Parent 2 0 R /MediaBox [{ramka}] /Contents 4 0 R /Resources << {zasoby} >> {strona} >>",
            4: tresc if isinstance(tresc, bytes) else strumien(tresc), 5: HELV, **(dodatkowe or {})}


def tekst(x, y, t, rozmiar=10):
    return f"BT /F1 {rozmiar} Tf {x} {y} Td ({t}) Tj ET\n"


def siatka(x, y, szer, wys, kol, wier):
    """Linie siatki tabeli: lewy dolny róg, wymiary pola, liczba kolumn i wierszy."""
    pion = "".join(f"{x + i * szer} {y} m {x + i * szer} {y + wier * wys} l S\n" for i in range(kol + 1))
    return pion + "".join(f"{x} {y + i * wys} m {x + kol * szer} {y + i * wys} l S\n" for i in range(wier + 1))
