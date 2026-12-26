"""Jednostki z pliku IFC. Brak jednostki zostaje brakiem: biblioteka przyjmuje wtedy metry, a tego plik nie mówi."""
import ifcopenshell
from ifcopenshell.util.unit import get_measure_unit_type

PRZEDROSTKI = {"EXA": "E", "PETA": "P", "TERA": "T", "GIGA": "G", "MEGA": "M", "KILO": "k", "HECTO": "h", "DECA": "da", "DECI": "d",
               "CENTI": "c", "MILLI": "m", "MICRO": "µ", "NANO": "n", "PICO": "p", "FEMTO": "f", "ATTO": "a"}
SI = {"METRE": "m", "SQUARE_METRE": "m²", "CUBIC_METRE": "m³", "GRAM": "g", "SECOND": "s", "RADIAN": "rad", "STERADIAN": "sr", "KELVIN": "K",
      "DEGREE_CELSIUS": "°C", "NEWTON": "N", "PASCAL": "Pa", "JOULE": "J", "WATT": "W", "AMPERE": "A", "VOLT": "V", "OHM": "Ω", "HERTZ": "Hz",
      "LUMEN": "lm", "LUX": "lx", "CANDELA": "cd", "MOLE": "mol"}
# Nazwy, których get_measure_unit_type nie odwzorowuje (IfcDerivedUnitEnum; IDS UserManual, units)
INNE_NAZWY = {"IfcThermalConductivityMeasure": "THERMALCONDUCTANCEUNIT", "IfcSectionalAreaIntegralMeasure": "SECTIONAREAINTEGRALUNIT"}
GLOWNE = {"LENGTHUNIT": "długość", "AREAUNIT": "pole", "VOLUMEUNIT": "objętość", "MASSUNIT": "masa"}


def symbol(u):
    """Zapis jednostki wprost z definicji w pliku."""
    if u.is_a("IfcMonetaryUnit"):
        return str(u.Currency)
    if u.is_a("IfcDerivedUnit"):
        def czlon(e):
            s, n = symbol(e.Unit), abs(e.Exponent)
            return s if n == 1 else f"({s})^{n}"
        g = [czlon(e) for e in u.Elements if e.Exponent > 0]
        d = [czlon(e) for e in u.Elements if e.Exponent < 0]
        return ("·".join(g) or "1") + ("/" + ("(" + "·".join(d) + ")" if len(d) > 1 else d[0]) if d else "")
    if u.is_a("IfcSIUnit"):
        return PRZEDROSTKI.get(u.Prefix, u.Prefix or "") + SI.get(u.Name, u.Name)
    return str(u.Name)


def opis(u):
    """Symbol z przelicznikiem, gdy jednostka jest zdefiniowana przez inną (np. FOOT = 0.3048 m)."""
    if u.is_a("IfcConversionBasedUnit") and u.ConversionFactor and u.ConversionFactor.ValueComponent is not None:
        return f"{symbol(u)} = {u.ConversionFactor.ValueComponent.wrappedValue} {symbol(u.ConversionFactor.UnitComponent)}"
    return symbol(u)


def w_metrach(u):
    """Czy długość w tej jednostce da się przeliczyć na metry z definicji w pliku."""
    while u is not None and u.is_a("IfcConversionBasedUnit"):
        u = u.ConversionFactor.UnitComponent if u.ConversionFactor and u.ConversionFactor.ValueComponent is not None else None
    return u is not None and u.is_a("IfcSIUnit") and u.Name == "METRE"


class Jednostki:
    def __init__(self, model, zbior):
        self.z, self.projektu, self.brak, self.sprzeczne = zbior, {}, {}, set()
        s = ifcopenshell.schema_by_name(model.schema_identifier)
        self.znane = {n for e in ("IfcUnitEnum", "IfcDerivedUnitEnum") for n in s.declaration_by_name(e).enumeration_items()} - {"USERDEFINED"}
        # IFC4: jednostki ma IfcContext (też biblioteka); liczą się te z projektu
        for p in model.by_type("IfcProject"):
            for u in (p.UnitsInContext.Units if p.UnitsInContext else None) or ():
                rodzaj = "MONETARYUNIT" if u.is_a("IfcMonetaryUnit") else u.UnitType
                if rodzaj in self.projektu and opis(self.projektu[rodzaj]) != opis(u) and rodzaj != "USERDEFINED":
                    self.sprzeczne.add(rodzaj)
                    zbior.zglos("niepewny", f"plik podaje dwie różne jednostki {rodzaj}: {opis(self.projektu[rodzaj])} i {opis(u)}; przyjęto pierwszą",
                                typ="JEDNOSTKI", uchwyt=f"#{u.id()}")
                self.projektu.setdefault(rodzaj, u)
        zbior.jednostki = {k: opis(u) for k, u in self.projektu.items()}
        nazwa = ", ".join(f"{n}: {zbior.jednostki[k]}" for k, n in GLOWNE.items() if k in self.projektu)
        zbior.jednostki = {"nazwa": nazwa or None, **zbior.jednostki}
        if "LENGTHUNIT" not in self.projektu:
            zbior.zglos("niepewny", "plik nie podaje jednostki długości; wymiarów nie wolno interpretować bez jej ustalenia", typ="JEDNOSTKI")

    def rodzaj(self, miara):
        """IfcPositiveLengthMeasure -> LENGTHUNIT; None, gdy taka wielkość nie ma jednostki (tekst, liczba sztuk, stosunek)."""
        r = INNE_NAZWY.get(miara) or (get_measure_unit_type(miara) if miara else "")
        return r if r in self.znane or r == "MONETARYUNIT" else None

    def dla(self, wlasna, miara):
        """Symbol jednostki wartości: własna, potem projektu. Brak liczony i zgłaszany w podsumuj()."""
        if wlasna:
            return symbol(wlasna)
        r = self.rodzaj(miara)
        if r is None:
            return ""
        if r in self.projektu:
            return symbol(self.projektu[r])
        self.brak[r] = self.brak.get(r, 0) + 1
        return "brak w pliku"

    def podsumuj(self):
        for r, n in self.brak.items():
            self.z.zglos("niepewny", f"plik nie podaje jednostki {r}, a ma wartości, które jej wymagają (liczba: {n})", typ="JEDNOSTKI")
