"""Tworzy wzorce/syntetyczny_2000.dwg (ezdxf -> DXF -> dxf2dwg). Użycie: generuj_wzorzec.py ŚCIEŻKA_DO_dxf2dwg.exe"""
import subprocess
import sys
import tempfile
from pathlib import Path

import ezdxf

CEL = Path(__file__).parent / "wzorce" / "syntetyczny_2000.dwg"
doc = ezdxf.new("R2000", setup=True)
doc.encoding = "cp1250"
doc.header["$DWGCODEPAGE"] = "ANSI_1250"
doc.header["$INSUNITS"] = 0
for n in ("ŚCIANY", "UKRYTA", "ZAMROŻONA", "ZABLOKOWANA"):
    doc.layers.add(n)
doc.layers.get("UKRYTA").off()
doc.layers.get("ZAMROŻONA").freeze()
doc.layers.get("ZABLOKOWANA").lock()
m = doc.modelspace()
m.add_line((0, 0), (4000, 3000), dxfattribs={"layer": "ŚCIANY"})
m.add_line((0, 0), (1, 1), dxfattribs={"layer": "UKRYTA"})
m.add_circle((5, 5), 2, dxfattribs={"layer": "ZAMROŻONA"})
m.add_circle((10, 20, 0), 3, dxfattribs={"extrusion": (0, 0, -1)})
m.add_text("Łazienka %%c50 zażółć gęślą jaźń", dxfattribs={"height": 10, "layer": "ŚCIANY"}).set_placement((100, 200))
m.add_text("=1+1", dxfattribs={"height": 10}).set_placement((1, 2))
klamka = doc.blocks.new("KLAMKA")
klamka.add_circle((0, 0), 1)
drzwi = doc.blocks.new("DRZWI")
drzwi.add_line((0, 0), (90, 0))
drzwi.add_attdef("NUMER", (0, 10), dxfattribs={"height": 5})
drzwi.add_blockref("KLAMKA", (80, 0))
m.add_blockref("DRZWI", (1000, 0), dxfattribs={"rotation": 90}).add_auto_attribs({"NUMER": "D-01"})
m.add_blockref("DRZWI", (2000, 0)).add_auto_attribs({"NUMER": "D-02"})
m.add_linear_dim(base=(0, -50), p1=(0, 0), p2=(500, 0)).render()
m.add_linear_dim(base=(0, -90), p1=(0, 0), p2=(500, 0), text="999").render()
doc.saveas(t := Path(tempfile.mkdtemp()) / "w.dxf")
print(subprocess.run([sys.argv[1], "-y", "-o", str(CEL), str(t)], capture_output=True, text=True, errors="replace").stderr[-600:])
