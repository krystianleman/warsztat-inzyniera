"""Tworzy szablon.docx ze znacznikami w trudnych miejscach. Uruchomienie tylko przy zmianie wzorca."""
import io
import zipfile
from pathlib import Path

import docx
from docx.oxml import parse_xml
from docx.shared import RGBColor

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
PRZYPISY = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes {W}><w:footnote w:id="1"><w:p><w:r><w:t>Przypis: {{{{numer}}}}</w:t></w:r></w:p></w:footnote></w:footnotes>'


def szablon():
    d = docx.Document()
    p = d.add_paragraph("Umowa ")
    for t, b, i in (("{", True, False), ("{nu", True, True), ("mer}", False, True), ("} z dnia ", False, False)):
        r = p.add_run(t)
        r.bold, r.italic = b, i
        if t == "{":
            r.font.color.rgb = RGBColor(0xC0, 0, 0)
    p.add_run("{{ data }}, kwota {{kwota}}.").underline = True
    d.add_paragraph("Nieznane: {{czego_nie_ma}}; uszkodzone: {{urwane")
    d.add_paragraph("Inwestor: {{inwestor.nazwa}}")
    t = d.add_table(2, 3, "Table Grid")
    for k, x in zip(t.rows[0].cells, ("Lp.", "Opis", "Ilość")):
        k.text = x
    for k, x in zip(t.rows[1].cells, ("{{roboty.lp}}", "{{roboty.opis}}", "")):
        k.text = x
    p = t.rows[1].cells[2].paragraphs[0]
    p.add_run("{{roboty.").bold = True
    p.add_run("ilosc}} {{roboty.jm}}")
    t.rows[1].cells[2].paragraphs[0].alignment = 2
    d.add_paragraph("Pod tabelą {{numer}}")
    s = d.sections[0]
    s.header.paragraphs[0].text = "Nagłówek {{numer}}"
    s.footer.paragraphs[0].text = "Stopka {{data}}"
    ramka = parse_xml(f'<w:r {W} xmlns:v="urn:schemas-microsoft-com:vml"><w:pict><v:shape style="width:200pt;height:40pt"><v:textbox><w:txbxContent><w:p><w:r><w:t>Ramka {{{{numer}}}}</w:t></w:r></w:p></w:txbxContent></v:textbox></v:shape></w:pict></w:r>')
    d.add_paragraph("Akapit z ramką {{data}} ")._p.append(ramka)
    b = io.BytesIO()
    d.save(b)
    wynik = io.BytesIO()
    with zipfile.ZipFile(b) as z, zipfile.ZipFile(wynik, "w", zipfile.ZIP_DEFLATED) as n:
        for i in z.namelist():
            x = z.read(i)
            if i == "[Content_Types].xml":
                x = x.replace(b"</Types>", b'<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/></Types>')
            elif i == "word/_rels/document.xml.rels":
                x = x.replace(b"</Relationships>", b'<Relationship Id="rId900" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/></Relationships>')
            n.writestr(i, x)
        n.writestr("word/footnotes.xml", PRZYPISY)
    return wynik.getvalue()


if __name__ == "__main__":
    (Path(__file__).parent / "szablon.docx").write_bytes(szablon())
