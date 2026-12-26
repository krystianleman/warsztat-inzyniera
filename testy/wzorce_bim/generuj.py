"""Tworzy wzorce IFC przez ifcopenshell. Wartości są dobrane do rachunku ręcznego; oczekiwania zapisane są w test_bim.py, nie tutaj.
Ściana 4,0 × 0,3 × 2,5 m = 3,0 m³ brutto; otwór 1,0 × 0,3 × 2,0 m = 0,6 m³; netto 2,4 m³."""
from pathlib import Path

import ifcopenshell

TU = Path(__file__).resolve().parent
NR = iter(range(1, 10_000))


def guid():
    """Stałe GUID-y, żeby plik był zawsze ten sam."""
    return f"0WzorzecBIM{next(NR):011d}"


def buduj(schemat, m):
    """m: ile jednostek długości ma metr (1000 = plik w mm)."""
    global NR
    NR = iter(range(1, 10_000))
    f = ifcopenshell.file(schema=schemat)
    stary = schemat == "IFC2X3"
    hist = None
    if stary:  # w IFC2X3 OwnerHistory jest wymagane
        org = f.create_entity("IfcOrganization", Name="Test")
        kto = f.create_entity("IfcPersonAndOrganization", f.create_entity("IfcPerson", FamilyName="Test"), org)
        hist = f.create_entity("IfcOwnerHistory", kto, f.create_entity("IfcApplication", org, "1", "Wzorzec", "W"), None, "ADDED", None, None, None, 0)

    def r(klasa, nazwa=None, **k):
        return f.create_entity(klasa, GlobalId=guid(), OwnerHistory=hist, Name=nazwa, **k)

    def w(typ, v):
        return f.create_entity(typ, v)

    def pkt(*x):
        return f.create_entity("IfcCartesianPoint", tuple(float(a) for a in x))

    def bryla(x, y, z, dx=0.0):
        os = f.create_entity("IfcAxis2Placement3D", pkt(0, 0, 0))
        prof = f.create_entity("IfcRectangleProfileDef", "AREA", None, f.create_entity("IfcAxis2Placement2D", pkt(dx * m, 0)), x * m, y * m)
        s = f.create_entity("IfcExtrudedAreaSolid", prof, os, f.create_entity("IfcDirection", (0., 0., 1.)), z * m)
        return {"ObjectPlacement": f.create_entity("IfcLocalPlacement", None, os),
                "Representation": f.create_entity("IfcProductDefinitionShape", None, None, [f.create_entity("IfcShapeRepresentation", ctx, "Body", "SweptSolid", [s])])}
    si = [f.create_entity("IfcSIUnit", None, *u) for u in (("LENGTHUNIT", "MILLI" if m == 1000 else None, "METRE"), ("AREAUNIT", None, "SQUARE_METRE"),
                                                          ("VOLUMEUNIT", None, "CUBIC_METRE"), ("MASSUNIT", "KILO", "GRAM"), ("POWERUNIT", None, "WATT"),
                                                          ("THERMODYNAMICTEMPERATUREUNIT", None, "KELVIN"))]
    u = f.create_entity("IfcDerivedUnit", [f.create_entity("IfcDerivedUnitElement", si[i], n) for i, n in ((4, 1), (1, -1), (5, -1))], "THERMALTRANSMITTANCEUNIT")
    ctx = f.create_entity("IfcGeometricRepresentationContext", None, "Model", 3, 1e-5, f.create_entity("IfcAxis2Placement3D", pkt(0, 0, 0)))
    proj = r("IfcProject", "Dom", RepresentationContexts=[ctx], UnitsInContext=f.create_entity("IfcUnitAssignment", si + [u]))
    dzialka, bud = r("IfcSite", "Działka", CompositionType="ELEMENT"), r("IfcBuilding", "Budynek A", CompositionType="ELEMENT")
    parter = r("IfcBuildingStorey", "Parter", CompositionType="ELEMENT", Elevation=0.0)
    pietro = r("IfcBuildingStorey", "Piętro", CompositionType="ELEMENT", Elevation=2.8 * m)
    for a, b in ((proj, [dzialka]), (dzialka, [bud]), (bud, [parter, pietro])):
        r("IfcRelAggregates", RelatingObject=a, RelatedObjects=b)
    sciana = "IfcWallStandardCase"
    s1, s2 = r(sciana, "Ściana S1", Tag="101", **bryla(4, .3, 2.5)), r(sciana, "Ściana S2", Tag="102", **bryla(4, .3, 2.5))
    otwor, drzwi = r("IfcOpeningElement", "Otwór", **bryla(1, .3, 2, .5)), r("IfcDoor", "Drzwi D1", OverallHeight=2.0 * m, OverallWidth=1.0 * m)
    schody, bieg = r("IfcStair", "Schody"), r("IfcStairFlight", "Bieg 1")
    sala = r("IfcSpace", "1.01", LongName="Sala", CompositionType="ELEMENT")
    luzem = r("IfcBuildingElementProxy", "Bez miejsca")
    r("IfcRelContainedInSpatialStructure", RelatedElements=[s1, schody], RelatingStructure=parter)
    r("IfcRelContainedInSpatialStructure", RelatedElements=[s2], RelatingStructure=pietro)
    r("IfcRelAggregates", RelatingObject=parter, RelatedObjects=[sala])
    r("IfcRelAggregates", RelatingObject=schody, RelatedObjects=[bieg])
    r("IfcRelVoidsElement", RelatingBuildingElement=s1, RelatedOpeningElement=otwor)
    r("IfcRelFillsElement", RelatingOpeningElement=otwor, RelatedBuildingElement=drzwi)

    def zestaw(nazwa, wl):
        return r("IfcPropertySet", nazwa, HasProperties=wl)

    def wl(n, v, **k):
        return f.create_entity("IfcPropertySingleValue", n, None, v, **k)
    p_typ = zestaw("Pset_WallCommon", [wl("FireRating", w("IfcLabel", "REI 120")), wl("IsExternal", w("IfcBoolean", False))])
    typ = r("IfcWallType", "Ściana 30", PredefinedType="STANDARD", HasPropertySets=[p_typ])
    r("IfcRelDefinesByType", RelatedObjects=[s1, s2], RelatingType=typ)
    warstwy = [f.create_entity("IfcMaterialLayer", f.create_entity("IfcMaterial", n), g * m) for n, g in (("Beton C25/30", .2), ("Wełna", .1))]
    r("IfcRelAssociatesMaterial", RelatedObjects=[typ], RelatingMaterial=f.create_entity("IfcMaterialLayerSet", warstwy, "SW1"))
    r("IfcRelAssociatesMaterial", RelatedObjects=[drzwi], RelatingMaterial=f.create_entity("IfcMaterial", "Drewno"))
    p_s1 = zestaw("Pset_WallCommon", [
        wl("IsExternal", w("IfcBoolean", True)), wl("ThermalTransmittance", w("IfcThermalTransmittanceMeasure", .2)), wl("Reference", None),
        f.create_entity("IfcPropertyEnumeratedValue", "Status", None, [w("IfcLabel", "NEW"), w("IfcLabel", "TEMPORARY")], None),
        f.create_entity("IfcPropertyBoundedValue", "Zakres", None, w("IfcReal", 4.), w("IfcReal", 2.)),
        f.create_entity("IfcComplexProperty", "Farba", None, "kolor", [wl("Kolor", w("IfcLabel", "biały"))])])
    r("IfcRelDefinesByProperties", RelatedObjects=[s1], RelatingPropertyDefinition=p_s1)
    q = r("IfcElementQuantity", "Qto_WallBaseQuantities", MethodOfMeasurement="BaseQuantities", Quantities=[
        f.create_entity("IfcQuantityLength", "Length", None, None, 4.0 * m), f.create_entity("IfcQuantityVolume", "GrossVolume", None, None, 3.0),
        f.create_entity("IfcQuantityVolume", "NetVolume", None, None, 2.4), f.create_entity("IfcQuantityWeight", "NetWeight", None, None, 6000.0)])
    r("IfcRelDefinesByProperties", RelatedObjects=[s1], RelatingPropertyDefinition=q)
    r("IfcRelDefinesByProperties", RelatedObjects=[sala], RelatingPropertyDefinition=r("IfcElementQuantity", "Qto_SpaceBaseQuantities", Quantities=[
        f.create_entity("IfcQuantityArea", "NetFloorArea", None, None, 21.5)]))
    zestaw("Zestaw luźny", [wl("Uwaga", w("IfcLabel", "nikogo"))])
    system = f.create_entity("IfcClassification", Name="KNR", Source="x", Edition="1")
    odn = f.create_entity("IfcClassificationReference", **{"ItemReference" if stary else "Identification": "2-02", "Name": "Ściany", "ReferencedSource": system})
    r("IfcRelAssociatesClassification", RelatedObjects=[s1], RelatingClassification=odn)
    r("IfcRelAssignsToGroup", RelatedObjects=[s1, luzem], RelatingGroup=r("IfcGroup", "Etap I"))
    f.header.file_name.name = f"dom_{schemat.lower()}.ifc"
    f.header.file_name.time_stamp = "2026-12-26T00:00:00"
    f.header.file_name.originating_system = "Wzorzec testowy"
    return f


if __name__ == "__main__":
    for s, m in (("IFC2X3", 1), ("IFC4", 1000)):
        buduj(s, m).write(str(TU / f"dom_{s.lower()}.ifc"))
