"""Dokumenty wzorcowe budowane z surowego XML: treść i adresy widać tutaj, bez udziału sprawdzanego kodu."""
import io
import struct
import zipfile

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ' \
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" ' \
    'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" ' \
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
X = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def spakuj(czesci):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, t in czesci.items():
            z.writestr(n, t)
    return b.getvalue()


def powiazania(lista):
    """[(id, rodzaj, cel)]; cel z „://” jest zewnętrzny."""
    return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
        f'<Relationship Id="{i}" Type="{REL}{t}" Target="{c}"{" TargetMode=\"External\"" if "://" in c else ""}/>' for i, t, c in lista) + "</Relationships>")


def p(tresc, ppr=""):
    return f"<w:p>{f'<w:pPr>{ppr}</w:pPr>' if ppr else ''}{tresc}</w:p>"


def r(t, rpr=""):
    return f'<w:r>{f"<w:rPr>{rpr}</w:rPr>" if rpr else ""}<w:t xml:space="preserve">{t}</w:t></w:r>'


def docx(cialo, inne=None, rel=(), style="", surowe=False):
    czesci = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/word/document.xml" '
                               'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        "_rels/.rels": powiazania([("r1", "officeDocument", "word/document.xml")]),
        "word/document.xml": f"<w:document {W}><w:body>{cialo}</w:body></w:document>",
        "word/styles.xml": f'<w:styles {W}><w:style w:type="paragraph" w:default="1" w:styleId="N"><w:name w:val="Normal"/></w:style>'
                           f'<w:style w:type="paragraph" w:styleId="Nag1"><w:name w:val="heading 1"/><w:basedOn w:val="N"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
                           f'<w:style w:type="paragraph" w:styleId="Moj"><w:name w:val="Rozdział"/><w:basedOn w:val="Nag1"/></w:style>'
                           f'<w:style w:type="character" w:styleId="Skryty"><w:name w:val="Skryty"/><w:rPr><w:vanish/></w:rPr></w:style>{style}</w:styles>',
        "word/_rels/document.xml.rels": powiazania([("s", "styles", "styles.xml"), *rel]), **(inne or {})}
    return czesci if surowe else spakuj(czesci)


def pelny_docx():
    """Dokument ze wszystkim, co moduł ma rozróżnić."""
    autor = 'w:author="Jan Żak" w:date="2026-03-02T10:00:00Z"'
    ramka = f"<w:txbxContent>{p(r('Uwaga w ramce'))}</w:txbxContent>"
    cialo = (
        p(r("Zakres robót"), '<w:pStyle w:val="Moj"/>')                                                                       # ak. 1
        + p(r("Beton ") + r("C25/30") + "<w:r><w:tab/></w:r>" + r("wg") + '<w:r><w:footnoteReference w:id="2"/></w:r>')         # ak. 2
        + p("")                                                                                                                # ak. 3
        + "<w:tbl><w:tblPr/><w:tblGrid/>"
          f'<w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>{p(r("Nagłówek tabeli"))}</w:tc><w:tc>{p(r("Ilość"))}</w:tc></w:tr>'
          f'<w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr>{p(r("Ława"))}</w:tc><w:tc>{p(r("oś A"))}{p(r("oś B"))}</w:tc><w:tc>{p(r("12,5"))}</w:tc></w:tr>'
          f'<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr>{p("")}</w:tc><w:tc>{p("")}</w:tc><w:tc>{p(r("7"))}</w:tc></w:tr></w:tbl>'
        + p(r("Termin: ") + f'<w:del w:id="1" {autor}><w:r><w:delText>14 dni</w:delText></w:r></w:del><w:ins w:id="2" {autor}>{r("21")}{r(" dni")}</w:ins>' + r(" od odbioru"))  # ak. 4
        + p("<w:r><mc:AlternateContent><mc:Choice Requires=\"wps\"><w:drawing><wp:docPr id=\"1\" name=\"x\"/><wps:txbx>" + ramka + "</wps:txbx></w:drawing></mc:Choice><mc:Fallback><w:pict><v:textbox>"
            + ramka + "</v:textbox></w:pict></mc:Fallback></mc:AlternateContent></w:r>")                                       # ak. 5
        + p(r("Jawny ") + r("tajny", '<w:rStyle w:val="Skryty"/>') + '<w:r><w:commentReference w:id="0"/></w:r>')              # ak. 6
        + p('<w:r><w:drawing><wp:docPr id="2" name="o" descr="Skan protokołu"/><a:blip r:embed="obr"/></w:drawing></w:r>')     # ak. 7
        + p("<m:oMath><m:f><m:num><m:r><m:t>a</m:t></m:r></m:num><m:den><m:r><m:t>b</m:t></m:r></m:den></m:f></m:oMath>")      # ak. 8
        + p('<w:r><w:sym w:font="Wingdings" w:char="F0FE"/></w:r>' + r(" tak"))                                                 # ak. 9
        + p(r("punkt listy"), '<w:numPr><w:ilvl w:val="1"/><w:numId w:val="3"/></w:numPr>')                                     # ak. 10
        + '<w:sectPr><w:headerReference w:type="default" r:id="h"/><w:footerReference w:type="first" r:id="f"/></w:sectPr>')
    return docx(cialo, {
        "word/header1.xml": f"<w:hdr {W}>{p(r('Budowa Żółwin'))}</w:hdr>", "word/footer1.xml": f"<w:ftr {W}>{p(r('Strona tytułowa'))}</w:ftr>",
        "word/footnotes.xml": f'<w:footnotes {W}><w:footnote w:type="separator" w:id="0">{p("<w:r><w:separator/></w:r>")}</w:footnote><w:footnote w:id="2">{p("<w:r><w:footnoteRef/></w:r>" + r("PN-EN 206"))}</w:footnote></w:footnotes>',
        "word/comments.xml": f'<w:comments {W}><w:comment w:id="0" w:author="Anna Kos" w:date="2026-03-03T08:00:00Z">{p(r("Sprawdzić"))}</w:comment></w:comments>',
        "word/media/image1.png": b"\x89PNG"},
        [("h", "header", "header1.xml"), ("f", "footer", "footer1.xml"), ("n", "footnotes", "footnotes.xml"), ("k", "comments", "comments.xml"), ("obr", "image", "media/image1.png")])


STYLE_XLSX = (f'<styleSheet {X}><numFmts count="3"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/><numFmt numFmtId="165" formatCode="#,##0.00\\ &quot;zł&quot;"/><numFmt numFmtId="166" formatCode="[h]:mm"/></numFmts>'
              '<cellXfs count="6"><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/><xf numFmtId="166"/><xf numFmtId="20"/><xf numFmtId="55"/></cellXfs></styleSheet>')


def xlsx(arkusze, napisy=(), wb="", inne=None, rel=(), stany=(), surowe=False):
    """arkusze: {nazwa: XML wnętrza <worksheet>}."""
    n = list(arkusze)
    czesci = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Override PartName="/xl/workbook.xml" '
                               'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/></Types>',
        "_rels/.rels": powiazania([("r1", "officeDocument", "xl/workbook.xml")]),
        "xl/workbook.xml": f"<workbook {X}>{wb if wb.startswith('<workbookPr') else ''}<sheets>" + "".join(
            f'<sheet name="{a}" sheetId="{i}" r:id="a{i}"{f" state=\"{stany[i - 1]}\"" if len(stany) >= i and stany[i - 1] else ""}/>' for i, a in enumerate(n, 1)) + f"</sheets>{'' if wb.startswith('<workbookPr') else wb}</workbook>",
        "xl/_rels/workbook.xml.rels": powiazania([("st", "styles", "styles.xml"), ("nap", "sharedStrings", "sharedStrings.xml"), *((f"a{i}", "worksheet", f"worksheets/sheet{i}.xml") for i in range(1, len(n) + 1)), *rel]),
        "xl/styles.xml": STYLE_XLSX,
        "xl/sharedStrings.xml": f"<sst {X}>" + "".join(f"<si>{t if t.startswith('<') else f'<t>{t}</t>'}</si>" for t in napisy) + "</sst>",
        **{f"xl/worksheets/sheet{i}.xml": f"<worksheet {X}>{arkusze[a]}</worksheet>" for i, a in enumerate(n, 1)}, **(inne or {})}
    return czesci if surowe else spakuj(czesci)


def ole(*nazwy):
    """Najmniejszy plik złożony OLE: tablica FAT w sektorze 0, katalog w sektorze 1."""
    n = bytearray(512)
    n[:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", n, 24, 0x3E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<I", n, 44, 1)
    struct.pack_into("<I", n, 48, 1)
    struct.pack_into("<III", n, 60, 0xFFFFFFFE, 0, 0xFFFFFFFE)
    struct.pack_into("<109I", n, 76, 0, *[0xFFFFFFFF] * 108)
    fat = struct.pack("<128I", 0xFFFFFFFD, 0xFFFFFFFE, *[0xFFFFFFFF] * 126)
    kat = b""
    for i, x in enumerate(("Root Entry", *nazwy)):
        t = x.encode("utf-16-le")
        kat += t.ljust(64, b"\0") + struct.pack("<HBB", len(t) + 2, 5 if i == 0 else 2, 1) + struct.pack("<III", 0xFFFFFFFF, 0xFFFFFFFF, 1 if i == 0 else 0xFFFFFFFF) + b"\0" * 48
    return bytes(n) + fat + kat.ljust(512, b"\0")
