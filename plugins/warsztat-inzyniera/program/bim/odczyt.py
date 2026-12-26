"""Model ifcopenshell -> Zbior: obiekty, struktura, typy, materiały, właściwości i ilości wprost z pliku."""
import collections
import re

import ifcopenshell

from bim.jednostki import Jednostki
from bim.model import Element, Zbior
from rdzen.model import CZESCIOWY, NIEODCZYTANY, NIEPEWNY, ODCZYTANY

GUID = re.compile(r"[0-3][0-9A-Za-z_$]{21}")
PLIK = "plik"
# Atrybuty oddane w innych polach albo niebędące treścią pozycji
POMIJANE = {"GlobalId", "OwnerHistory", "Name", "ObjectPlacement", "Representation", "RepresentationMaps", "RepresentationContexts",
            "UnitsInContext", "HasPropertySets"}
# (relacja, pole wskazujące, pole wskazywanych)
RELACJE = {
    "typ": ("IfcRelDefinesByType", "RelatingType", "RelatedObjects"),
    "zestawy": ("IfcRelDefinesByProperties", "RelatingPropertyDefinition", "RelatedObjects"),
    "przestrzen": ("IfcRelContainedInSpatialStructure", "RelatingStructure", "RelatedElements"),
    "wzmianka": ("IfcRelReferencedInSpatialStructure", "RelatingStructure", "RelatedElements"),
    "calosc": ("IfcRelAggregates", "RelatingObject", "RelatedObjects"),
    "gniazdo": ("IfcRelNests", "RelatingObject", "RelatedObjects"),
    "przebity": ("IfcRelVoidsElement", "RelatingBuildingElement", "RelatedOpeningElement"),
    "otwor": ("IfcRelFillsElement", "RelatingOpeningElement", "RelatedBuildingElement"),
    "material": ("IfcRelAssociatesMaterial", "RelatingMaterial", "RelatedObjects"),
    "klasyfikacja": ("IfcRelAssociatesClassification", "RelatingClassification", "RelatedObjects"),
    "grupa": ("IfcRelAssignsToGroup", "RelatingGroup", "RelatedObjects")}
NADRZEDNE = ("calosc", "gniazdo", "otwor", "przebity")


def lista(v):
    return [x for x in v if x is not None] if isinstance(v, (tuple, list)) else [] if v is None else [v]


def zwykla(v):
    """Wartość w typach Pythona; wskazanie na rekord zostaje wskazaniem („#12 IfcTable”)."""
    if isinstance(v, ifcopenshell.entity_instance):
        return f"#{v.id()} {v.is_a()}" if v.id() else zwykla(v.wrappedValue)
    if isinstance(v, (tuple, list)):
        return [zwykla(x) for x in v]
    return v


def miara(e, i):
    """Nazwa typu atrybutu ze schematu, np. IfcPositiveLengthMeasure."""
    t = e.declaration.as_entity().attribute_by_index(i).type_of_attribute()
    try:
        return t.declared_type().name()
    except AttributeError:
        return ""


def podklasy(schemat):
    """{KLASA: zbiór klas nadrzędnych razem z nią samą}"""
    w = {}
    for e in ifcopenshell.schema_by_name(schemat).entities():
        s, x = set(), e
        while x:
            s.add(x.name())
            x = x.supertype()
        w[e.name().upper()] = (e.name(), s)
    return w


class Odczyt:
    def __init__(self, model, spis, dziennik):
        self.m, self.spis = model, spis
        self.z = Zbior("ifcopenshell", ifcopenshell.version, schemat_ifc=model.schema_identifier)
        self.klasy = podklasy(model.schema_identifier)
        self.uzyte, self.po_id, self.wadliwe = set(), {}, set()
        self.j = Jednostki(model, self.z)
        self.rel = {k: self._relacja(*r) for k, r in RELACJE.items()}
        self._obiekty()
        self._dziennik(dziennik)
        self._struktura()
        for e in self.obiekty_ifc:
            self._wartosci(e)
        for e in self.obiekty_ifc:
            self._z_typu(e)
        self._luzne()
        self.opisane = collections.Counter()   # rekordy, których biblioteka nie oddała, a są w raporcie
        self._rekordy()
        self._brak_ilosci()
        self.j.podsumuj()

    def po_klasie(self, klasa):
        """Bez powtórzeń: przy powtórzonym numerze rekordu by_type oddaje oba zapisy, choć wskazania prowadzą do pierwszego."""
        return list({e.id(): e for e in reversed(self.m.by_type(klasa))}.values())[::-1] if klasa.upper() in self.klasy else []

    def _relacja(self, klasa, od, do):
        w = collections.defaultdict(list)
        for r in self.po_klasie(klasa):
            self.uzyte.add(r.id())
            cel, zrodla = getattr(r, od), lista(getattr(r, do))
            if cel is None or not zrodla:
                self.z.zglos("niepewny", "relacja nie wskazuje obu stron, więc powiązanie przepadło", typ=r.is_a(), uchwyt=r.GlobalId or f"#{r.id()}")
                continue
            if cel.is_a("IfcPropertySetDefinitionSet"):  # IFC4: kilka zestawów w jednej relacji
                cel = cel.wrappedValue
            for o in zrodla:
                w[o.id()] += [c for c in lista(cel) if c not in w[o.id()]]
        return w

    def zmien(self, o, status):
        """Status tylko się pogarsza."""
        if o.status == ODCZYTANY or status == CZESCIOWY:
            o.status = status

    # --- obiekty ---
    def _obiekty(self):
        self.obiekty_ifc = sorted(self.po_klasie("IfcObjectDefinition"), key=lambda e: e.id())
        for e in self.obiekty_ifc:
            o = Element(e.GlobalId or f"#{e.id()}", e.is_a(), "", "", rekord=f"#{e.id()}", tekst=zwykla(e.Name))
            self.po_id[e.id()] = o
            self.z.obiekty.append(o)
            if o.tekst is not None and not isinstance(o.tekst, str):
                o.tekst = str(o.tekst)
                self.zmien(o, NIEPEWNY)
                self.z.zglos("niepewny", "atrybut Name nie jest zapisany jako tekst", o)
            if not e.GlobalId:
                self.zmien(o, NIEPEWNY)
                self.z.zglos("niepewny", "obiekt nie ma GUID; adresem jest numer rekordu, który zmienia się przy każdym eksporcie", o)
            elif not GUID.fullmatch(e.GlobalId):
                self.zmien(o, NIEPEWNY)
                self.z.zglos("niepewny", "GUID ma niepoprawną budowę (norma: 22 znaki)", o)
        ile = collections.Counter(o.uchwyt for o in self.z.obiekty)
        for o in self.z.obiekty:
            if ile[o.uchwyt] > 1:  # wpis przy każdym z nich; treść jak w rdzen.bilans.powtorzone, więc tam się nie powtórzy
                self.zmien(o, NIEPEWNY)
                self.z.zglos("niepewny", "ten sam GUID występuje więcej niż raz", o)
        inne = collections.Counter(e.GlobalId for e in self.po_klasie("IfcRoot") if e.id() not in self.po_id)
        for g, n in inne.items():
            if g and (n > 1 or g in ile):
                self.z.zglos("niepewny", "ten sam GUID ma relacja lub zestaw właściwości i inny rekord", typ="IfcRoot", uchwyt=g)
        if (n := len(self.po_klasie("IfcProject"))) != 1:
            self.z.zglos("niepewny", f"plik ma {n} obiektów IfcProject, a powinien mieć jeden", typ="IfcProject")

    def _dziennik(self, wpisy):
        """Uwagi czytnika: rekordy z brakującymi danymi. Pomijam te, które program sprawdza sam."""
        for w in wpisy.splitlines():
            if not w.strip() or any(x in w for x in ("non-unique GlobalId", "Overwriting instance", "not found in schema")):
                continue
            tresc = re.sub(r"^(\[[^\]]*\]\s*)+", "", w)
            m = re.search(r"instance #(\d+)", tresc)
            nr = int(m[1]) if m else None
            if nr is None and (m := re.search(r"at offset (\d+)", tresc)):
                r = self.spis.w_miejscu(int(m[1]))
                nr = r.nr if r else None
            self.wadliwe.add(nr)
            o = self.po_id.get(nr)
            if o:
                self.zmien(o, CZESCIOWY)
                self.z.zglos("częściowy", f"czytnik nie odczytał całego rekordu: {tresc}", o)
            else:
                r = self.spis.po_nr.get(nr)
                self.z.zglos("częściowy", f"czytnik nie odczytał całego rekordu: {tresc}", typ=self.klasy.get(r.klasa, (r.klasa,))[0] if r else "PLIK",
                             uchwyt=f"#{nr}" if nr else "")

    # --- struktura przestrzenna, typy, materiały ---
    def _jeden(self, e, rodzaj, nazwa):
        """Pierwsze powiązanie; więcej niż jedno jest sprzeczne z normą."""
        w = self.rel[rodzaj].get(e.id(), [])
        if len(w) > 1:
            o = self.po_id[e.id()]
            self.zmien(o, NIEPEWNY)
            self.z.zglos("niepewny", f"obiekt ma więcej niż jedno powiązanie „{nazwa}”: " + ", ".join(self.etykieta(x) for x in w) + "; przyjęto pierwsze", o)
        return w[0] if w else None

    def etykieta(self, e):
        n = getattr(e, "Name", None)
        return str(n) if n else f"{e.is_a()} {getattr(e, 'GlobalId', None) or f'#{e.id()}'}"

    def _struktura(self):
        self.pietra = {}
        nazwy = collections.Counter(self.etykieta(k) for k in self.po_klasie("IfcBuildingStorey"))
        for k in self.po_klasie("IfcBuildingStorey"):
            n = self.etykieta(k)
            if nazwy[n] > 1:
                self.z.zglos("niepewny", f"kilka kondygnacji ma tę samą nazwę „{n}”; w polu Kondygnacja dopisano GUID", self.po_id[k.id()])
                n = f"{n} ({self.po_id[k.id()].uchwyt})"
            self.pietra[k.id()] = n
        self.nad = {}
        for e in self.obiekty_ifc:
            wsk = [(r, self._jeden(e, r, n)) for r, n in (("przestrzen", "miejsce w strukturze"), ("calosc", "element nadrzędny"),
                                                          ("gniazdo", "element nadrzędny (nests)"), ("otwor", "otwór"), ("przebity", "element z otworem"))]
            self.nad[e.id()] = next(((r, x) for r, x in wsk if x is not None), (None, None))
        for e in self.obiekty_ifc:
            self._umiesc(e)
        ile = collections.Counter(o.miejsce for o in self.z.obiekty if self.jest(o, "IfcElement"))
        for k in self.po_klasie("IfcBuildingStorey"):
            self.z.kondygnacje.append({"uchwyt": self.po_id[k.id()].uchwyt, "nazwa": self.pietra[k.id()], "rzedna": k.Elevation,
                                       "jednostka": self.j.dla(None, "IfcLengthMeasure") if k.Elevation is not None else "",
                                       "elementy": ile[self.pietra[k.id()]]})

    def jest(self, o, klasa):
        return klasa in self.klasy.get(o.typ.upper(), ("", ()))[1]

    def _umiesc(self, e):
        o = self.po_id[e.id()]
        r, x = self.nad[e.id()]
        if x is not None:
            o.rodzic = x.GlobalId or f"#{x.id()}"
        lancuch, byly, zrodlo = [], {e.id()}, "" if r is None else "wprost" if r == "przestrzen" else None
        while x is not None:
            if x.id() in byly:
                self.zmien(o, NIEPEWNY)
                self.z.zglos("niepewny", "struktura modelu zapętla się: obiekt jest pośrednio częścią samego siebie", o)
                break
            byly.add(x.id())
            lancuch.append(x)
            r, y = self.nad.get(x.id(), (None, None))
            if zrodlo is None and r == "przestrzen":
                zrodlo = f"z elementu {x.GlobalId or f'#{x.id()}'}"
            x = y
        przestrzenie = [x for x in lancuch if self.klasy[x.is_a().upper()][1] & {"IfcSpatialElement", "IfcSpatialStructureElement", "IfcProject"}]
        o.struktura = [self.etykieta(x) for x in reversed(przestrzenie)]
        pietro = next((x for x in przestrzenie if x.id() in self.pietra), None)
        o.miejsce = self.pietra[pietro.id()] if pietro else ""
        dod = [self.pietra.get(x.id()) or self.etykieta(x) for x in self.rel["wzmianka"].get(e.id(), [])]
        if dod:
            o.wlasciwosci["dodatkowe kondygnacje"] = dod
        typ = self._jeden(e, "typ", "typ")
        if typ is not None:
            o.warstwa, o.typ_elementu = self.etykieta(typ), typ.GlobalId or f"#{typ.id()}"
        o.grupy = [self.etykieta(x) for x in self.rel["grupa"].get(e.id(), [])]
        o.klasyfikacje = [self._klasyfikacja(k) for k in self.rel["klasyfikacja"].get(e.id(), [])]
        if not self.jest(o, "IfcElement"):
            return
        o.miejsce_z = (zrodlo or "") if pietro else ""
        if not pietro:
            p = przestrzenie[0] if przestrzenie else None
            self.z.zglos("ostrzeżenie", f"element nie należy do kondygnacji; najbliższe miejsce: {p.is_a()} „{self.etykieta(p)}”" if p
                         else "element nie ma miejsca w strukturze przestrzennej", o)

    def _klasyfikacja(self, k):
        self.uzyte.add(k.id())
        if k.is_a("IfcClassification"):
            return {"system": k.Name, "kod": None, "nazwa": None}
        s = k.ReferencedSource
        while s is not None and s.is_a("IfcClassificationReference"):
            s = s.ReferencedSource
        return {"system": getattr(s, "Name", None), "kod": getattr(k, "Identification", None) or getattr(k, "ItemReference", None), "nazwa": k.Name}

    def _materialy(self, e):
        w = []
        for m in self.rel["material"].get(e.id(), []):
            w += self._material(m)
        if len(self.rel["material"].get(e.id(), [])) > 1:
            self.zmien(self.po_id[e.id()], NIEPEWNY)
            self.z.zglos("niepewny", "obiekt ma więcej niż jedno przypisanie materiału; wypisano wszystkie", self.po_id[e.id()])
        return w

    def _material(self, m):
        self.uzyte.add(m.id())
        if m.is_a("IfcMaterial"):
            return [{"material": m.Name, **self._dodatki(m)}]
        if m.is_a("IfcMaterialList"):
            return [x for n in lista(m.Materials) for x in self._material(n)]
        for klasa, pole in (("IfcMaterialLayerSetUsage", "ForLayerSet"), ("IfcMaterialProfileSetUsage", "ForProfileSet")):
            if m.is_a(klasa):
                if getattr(m, pole):
                    return self._material(getattr(m, pole))
                self.z.zglos("niepewny", "przypisanie materiału nie wskazuje warstw ani profili, więc materiał jest nieznany", typ=m.is_a(), uchwyt=f"#{m.id()}")
                return []
        for klasa, pole in (("IfcMaterialLayerSet", "MaterialLayers"), ("IfcMaterialProfileSet", "MaterialProfiles"),
                            ("IfcMaterialConstituentSet", "MaterialConstituents")):
            if m.is_a(klasa):
                n = getattr(m, "LayerSetName", None) or getattr(m, "Name", None)
                return [{**x, "zestaw": n} if n else x for y in lista(getattr(m, pole)) for x in self._material(y)]
        if m.is_a() in ("IfcMaterialLayer", "IfcMaterialLayerWithOffsets", "IfcMaterialProfile", "IfcMaterialProfileWithOffsets", "IfcMaterialConstituent"):
            if m.Material:
                self.uzyte.add(m.Material.id())
            w = {"material": m.Material.Name if m.Material else None, **(self._dodatki(m.Material) if m.Material else {}), **self._dodatki(m)}
            if m.is_a("IfcMaterialLayer"):
                w |= {"grubosc": m.LayerThickness, "jednostka": self.j.dla(None, "IfcLengthMeasure")}
            if m.is_a("IfcMaterialProfile"):
                w["profil"] = getattr(m.Profile, "ProfileName", None)
            if m.is_a("IfcMaterialConstituent"):
                w["udzial"] = m.Fraction
            return [{**w, **({"rola": m.Name} if getattr(m, "Name", None) else {})}]
        self.z.zglos("częściowy", "nieobsługiwany rodzaj materiału", typ=m.is_a(), uchwyt=f"#{m.id()}")
        return [{"material": zwykla(m)}]

    @staticmethod
    def _dodatki(m):
        """Opis i kategoria materiału lub warstwy, gdy plik je podaje."""
        return {k: v for k, n in (("kategoria", "Category"), ("opis", "Description"), ("wentylowana", "IsVentilated")) if (v := getattr(m, n, None)) is not None}

    # --- właściwości i ilości ---
    def _rozwin(self, v, glab=0):
        """Rekord wskazany przez atrybut (adres, terminy zadania) z treścią; obiekty z GUID i geometria zostają wskazaniem."""
        if isinstance(v, (tuple, list)):
            return [self._rozwin(x, glab) for x in v]
        if not isinstance(v, ifcopenshell.entity_instance) or not v.id() or glab > 5 or any(
                v.is_a(k) for k in ("IfcRoot", "IfcRepresentationItem", "IfcObjectPlacement", "IfcProductRepresentation", "IfcRepresentation")):
            return zwykla(v)
        self.uzyte.add(v.id())
        return {"rekord": zwykla(v), **{v.attribute_name(i): self._rozwin(v[i], glab + 1) for i in range(len(v)) if v[i] is not None}}

    def _wada(self, e, nazwa, o):
        """Wartość z rekordu, którego czytnik nie przyjął w całości: brak wartości nie może wyglądać jak puste pole."""
        if e.id() in self.wadliwe:
            self.zmien(o, CZESCIOWY)
            self.z.zglos("częściowy", f"„{nazwa}” pochodzi z rekordu #{e.id()}, którego czytnik nie odczytał w całości", o)

    def _wartosci(self, e):
        o = self.po_id[e.id()]
        o.materialy = self._materialy(e)
        for i in range(len(e)):
            n, v = e.attribute_name(i), e[i]
            if n in POMIJANE or v is None:
                continue
            o.wlasciwosci[n] = self._rozwin(v)
            if isinstance(v, float) and (m := miara(e, i)) and self.j.rodzaj(m):
                self._wiersz_wl(o, "(atrybut)", {"nazwa": n, "wartosc": v, "rodzaj": "atrybut", "typ_wartosci": m, "opis": None, "jednostka": self.j.dla(None, m)})
        for d in self.rel["zestawy"].get(e.id(), []) + (lista(e.HasPropertySets) if e.is_a("IfcTypeObject") else []):
            self._zestaw(d, o)

    def _wiersz_wl(self, o, zestaw, w):
        self.z.wlasciwosci.append({"uchwyt": o.uchwyt, "rekord": o.rekord, "typ": o.typ, "miejsce": o.miejsce, "zestaw": zestaw, **w})

    def _zestaw(self, d, o):
        self.uzyte.add(d.id())
        nazwa = d.Name or f"{d.is_a()} #{d.id()}"
        self._wada(d, nazwa, o)
        if d.is_a("IfcElementQuantity"):
            for w in self._ilosci(d.Quantities, o):
                self._dodaj(o, nazwa, w)
                self.z.ilosci.append({"uchwyt": o.uchwyt, "rekord": o.rekord, "typ": o.typ, "tekst": o.tekst, "warstwa": o.warstwa, "miejsce": o.miejsce,
                                      "zestaw": nazwa, **w, "metoda": d.MethodOfMeasurement, "zrodlo": PLIK})
            self._netto_brutto(o, nazwa)
            return
        if d.is_a("IfcPropertySet"):
            wiersze = self._wlasciwosci(d.HasProperties, o)
        else:  # zestawy stałe, np. IfcDoorLiningProperties: wartości są atrybutami
            wiersze = self._stale(d, o, 4)
        for w in wiersze:
            self._dodaj(o, nazwa, w)
            self._wiersz_wl(o, nazwa, w)

    def _stale(self, d, o, od):
        for i in range(od, len(d)):
            if d[i] is None:
                continue
            m = miara(d, i)
            if isinstance(d[i], ifcopenshell.entity_instance) and d[i].id():
                self.z.zglos("częściowy", f"„{d.attribute_name(i)}” wskazuje rekord {zwykla(d[i])}, którego treści nie odczytano", o)
            yield {"nazwa": d.attribute_name(i), "wartosc": zwykla(d[i]), "rodzaj": d.is_a(), "typ_wartosci": m, "opis": None,
                   "jednostka": self.j.dla(None, m) if isinstance(d[i], float) else ""}

    def _dodaj(self, o, zestaw, w):
        """Dwie wartości o tej samej nazwie: zostają obie, z numerem."""
        k = baza = f"{zestaw}.{w['nazwa']}"
        n = 1
        while k in o.wlasciwosci:
            n += 1
            k = f"{baza} [{n}]"
        if n > 1:
            rozne = o.wlasciwosci[baza] != w["wartosc"]
            self.zmien(o, NIEPEWNY)
            self.z.zglos("niepewny", f"„{baza}” występuje przy obiekcie więcej niż raz, " + (
                f"z różnymi wartościami: {o.wlasciwosci[baza]} i {w['wartosc']}" if rozne else "z tą samą wartością (ryzyko podwójnego zliczenia)"), o)
        o.wlasciwosci[k] = w["wartosc"]

    def _ilosci(self, ilosci, o, prefiks=""):
        for q in lista(ilosci):
            self.uzyte.add(q.id())
            n = prefiks + (q.Name or f"#{q.id()}")
            self._wada(q, n, o)
            if q.is_a("IfcPhysicalComplexQuantity"):
                yield from self._ilosci(q.HasQuantities, o, n + "/")
                continue
            v = zwykla(q[3])
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                self.zmien(o, NIEPEWNY)
                self.z.zglos("niepewny", f"ilość „{n}” " + ("jest pusta" if v is None else f"ma podejrzaną wartość: {v}"), o)
            yield {"nazwa": n, "wartosc": v, "jednostka": self.j.dla(q.Unit, miara(q, 3)), "rodzaj": q.is_a(), "wzor": getattr(q, "Formula", None), "opis": q.Description}

    def _netto_brutto(self, o, zestaw):
        for k, v in list(o.wlasciwosci.items()):
            if k.startswith(f"{zestaw}.Net"):
                b = o.wlasciwosci.get(f"{zestaw}.Gross" + k[len(zestaw) + 4:])
                if isinstance(v, (int, float)) and isinstance(b, (int, float)) and v > b * (1 + 1e-6) + 1e-9:
                    self.zmien(o, NIEPEWNY)
                    self.z.zglos("niepewny", f"sprzeczne ilości: {k} = {v} jest większe niż wartość brutto {b}", o)

    def _typ_wartosci(self, wart, n, o):
        """Typ pierwszej wartości; brak typu lub różne typy w jednej właściwości są zgłaszane."""
        t = [x.is_a() if isinstance(x, ifcopenshell.entity_instance) else "" for x in wart]
        if "" in t or len(set(t)) > 1:
            self.zmien(o, NIEPEWNY)
            self.z.zglos("niepewny", f"właściwość „{n}” ma wartość " + ("bez znanego typu danych, więc nie wiadomo, w jakiej jest jednostce" if "" in t
                         else f"różnych typów ({', '.join(t)}); podana jednostka dotyczy pierwszej"), o)
        return t[0] if t else ""

    def _wlasciwosci(self, wl, o, prefiks=""):
        for p in lista(wl):
            for w in self._wlasciwosc(p, o, prefiks):
                yield {"opis": p.Description if hasattr(p, "Description") else getattr(p, "Specification", None), **w}

    def _wlasciwosc(self, p, o, prefiks):
        self.uzyte.add(p.id())
        n = prefiks + (p.Name or f"#{p.id()}")
        self._wada(p, n, o)
        w, wlasna = None, getattr(p, "Unit", None)
        if p.is_a("IfcComplexProperty"):
            yield from self._wlasciwosci(p.HasProperties, o, n + "/")
            return
        if p.is_a("IfcPropertySingleValue"):
            w = p.NominalValue
        elif p.is_a("IfcPropertyEnumeratedValue"):
            w = p.EnumerationValues
            wlasna = p.EnumerationReference.Unit if p.EnumerationReference else None
        elif p.is_a("IfcPropertyListValue"):
            w = p.ListValues
        elif p.is_a("IfcPropertyBoundedValue"):
            w = {k: x for k, x in (("od", p.LowerBoundValue), ("do", p.UpperBoundValue), ("nastawa", getattr(p, "SetPointValue", None))) if x is not None}
        elif p.is_a("IfcPropertyTableValue"):
            x, y = lista(p.DefiningValues), lista(p.DefinedValues)
            yield {"nazwa": n, "wartosc": {"argumenty": zwykla(x), "wartości": zwykla(y)}, "rodzaj": p.is_a(), "typ_wartosci": self._typ_wartosci(y, n, o),
                   "jednostka": " → ".join(self.j.dla(u, self._typ_wartosci(t, n, o)) for u, t in ((p.DefiningUnit, x), (p.DefinedUnit, y)))}
            return
        else:  # IfcPropertyReferenceValue i przyszłe rodzaje
            self.zmien(o, CZESCIOWY)
            self.z.zglos("częściowy", f"właściwość „{n}” ({p.is_a()}) wskazuje inny rekord, którego treści nie odczytano", o)
            yield {"nazwa": n, "wartosc": zwykla(getattr(p, "PropertyReference", None)), "rodzaj": p.is_a(), "typ_wartosci": "", "jednostka": ""}
            return
        wart = lista(list(w.values()) if isinstance(w, dict) else w)
        t = self._typ_wartosci(wart, n, o)
        yield {"nazwa": n, "wartosc": {k: zwykla(x) for k, x in w.items()} if isinstance(w, dict) else zwykla(w), "rodzaj": p.is_a(), "typ_wartosci": t,
               "jednostka": self.j.dla(wlasna, t) if wart else ""}

    def _z_typu(self, e):
        """Wartość przy elemencie ma pierwszeństwo przed wartością typu (zasada IFC)."""
        for typ in self.rel["typ"].get(e.id(), [])[:1]:
            o, t = self.po_id[e.id()], self.po_id.get(typ.id())
            if t is None:
                continue
            for k, v in t.wlasciwosci.items():
                if "." in k and k not in o.wlasciwosci:
                    o.wlasciwosci[k] = v
                    o.z_typu.append(k)
            if not o.materialy and t.materialy:
                o.materialy = [{**m, "z_typu": True} for m in t.materialy]

    def _luzne(self):
        """Zestawy bez obiektu i właściwości materiałów lub profili: odczytane jako wiersze z adresem rekordu."""
        for d in self.po_klasie("IfcPropertySetDefinition"):
            if d.id() not in self.uzyte:
                o = Element(d.GlobalId or f"#{d.id()}", d.is_a(), "", "", tekst=d.Name, rekord=f"#{d.id()}")
                self._zestaw(d, o)
                self.z.zglos("ostrzeżenie", f"zestaw „{d.Name}” nie jest przypisany do żadnego obiektu; jego wartości są tylko w arkuszach, pod adresem zestawu", o)
        for d in self.po_klasie("IfcExtendedProperties") + self.po_klasie("IfcExtendedMaterialProperties"):
            cel = getattr(d, "Material", None) or getattr(d, "ProfileDefinition", None)
            o = Element(f"#{cel.id()}" if cel else f"#{d.id()}", cel.is_a() if cel else d.is_a(), "", "", rekord=f"#{d.id()}")
            self.uzyte.add(d.id())
            for w in self._wlasciwosci(getattr(d, "Properties", None) or getattr(d, "ExtendedProperties", None), o):
                self._wiersz_wl(o, d.Name or d.is_a(), w)

    # --- rozliczenie rekordów ---
    def _nieodczytany(self, r, powod, adres):
        nazwa, nad = self.klasy.get(r.klasa, (r.klasa or "ZAPIS ZŁOŻONY", ()))
        self.opisane["rekordy"] += 1
        for k, spis in (("IfcProperty", "właściwości"), ("IfcPhysicalQuantity", "ilości")):
            self.opisane[spis] += k in nad
        tekst = self.spis.tekst(r)
        if "IfcObjectDefinition" in nad or not nad:
            m = re.search(r"\(\s*'([^']*)'", tekst)
            guid = m[1] if m and GUID.fullmatch(m[1]) else ""
            o = Element(adres, nazwa, "", "", NIEODCZYTANY, surowe=[tekst], rekord=f"#{r.nr}")
            self.z.obiekty.append(o)
            self.z.zglos("nieodczytany", powod + (f"; GUID w rekordzie: {guid}" if guid else ""), o)
        else:
            self.z.zglos("nieodczytany", f"{powod}: {tekst[:200]}", typ=nazwa, uchwyt=adres)

    def _rekordy(self):
        w_modelu = {e.id(): e for e in self.m}
        for r in self.spis.powtorzone:
            self._nieodczytany(r, f"numer rekordu #{r.nr} jest użyty więcej niż raz; ten zapis pominięto, a wskazania na #{r.nr} są niejednoznaczne",
                               f"#{r.nr} (powtórzony, wiersz {self.spis.wiersz(r.od)})")
            if o := self.po_id.get(r.nr):
                self.zmien(o, NIEPEWNY)
                self.z.zglos("niepewny", f"numer rekordu {o.rekord} jest w pliku użyty więcej niż raz; odczytano jeden z zapisów", o)
        for nr, r in self.spis.po_nr.items():
            if nr not in w_modelu:
                self._nieodczytany(r, "czytnik nie przyjął tego rekordu" + ("" if r.klasa in self.klasy else f": klasy {r.klasa or 'złożonej'} nie ma w schemacie {self.z.schemat_ifc}"), f"#{nr}")
        for nr, e in w_modelu.items():
            if nr not in self.spis.po_nr:  # biblioteka uzupełnia urwany rekord pustymi polami
                o = self.po_id.get(nr)
                if o:
                    self.zmien(o, CZESCIOWY)
                self.z.zglos("częściowy", "rekord jest w pliku urwany lub uszkodzony, także przez brak średnika przed nim; odczyt może być niepełny", o, **({} if o else {"typ": e.is_a(), "uchwyt": f"#{nr}"}))
        for klasa, spis in (("IfcProperty", "właściwości"), ("IfcPhysicalQuantity", "ilości")):
            for e in self.po_klasie(klasa):
                if e.id() not in self.uzyte:
                    self.opisane[spis] += e.id() in self.spis.po_nr
                    self.z.zglos("nieodczytany", f"„{e.Name}” nie należy do żadnego zestawu, więc nie wiadomo, czego dotyczy", typ=e.is_a(), uchwyt=f"#{e.id()}")
        self.odczytane_rekordy = sum(nr in self.spis.po_nr for nr in w_modelu)
        inne = collections.Counter()
        uzyte_kl = collections.Counter(w_modelu[i].is_a() for i in self.uzyte | set(self.po_id) if i in w_modelu)
        for k, n in sorted(self.spis.klasy.items()):
            nazwa, nad = self.klasy.get(k, (k or "zapis złożony", ()))
            self.z.rekordy.append({"klasa": nazwa, "w_pliku": n, "odczytane": min(n, uzyte_kl[nazwa])})
            if n > uzyte_kl[nazwa]:
                if "IfcRelationship" in nad:
                    self.z.zglos("informacja", "powiązania tego rodzaju nie są odczytywane", typ=nazwa, ile=n - uzyte_kl[nazwa])
                elif nad and not nad & {"IfcObjectDefinition", "IfcProperty", "IfcPhysicalQuantity"}:
                    inne[nazwa] += n - uzyte_kl[nazwa]
        if inne:
            self.z.zglos("informacja", "rekordy pomocnicze (geometria, położenie, style, jednostki, autorstwo), których treści program nie oddaje jako pozycji; "
                         "spis klas w arkuszu „Spis rekordów”", typ="REKORDY", ile=sum(inne.values()))

    def _brak_ilosci(self):
        """Ilości oczekuję przy elementach i pomieszczeniach; otwory i elementy wirtualne ich nie potrzebują."""
        maja = {w["rekord"] for w in self.z.ilosci if w["wartosc"] is not None}
        typy = {w["uchwyt"] for w in self.z.ilosci}
        for o in self.z.obiekty:
            if o.status == NIEODCZYTANY or not (self.jest(o, "IfcElement") or o.typ == "IfcSpace") or self.jest(o, "IfcFeatureElement") or o.typ == "IfcVirtualElement":
                continue
            o.ma_ilosci = o.rekord in maja
            if not o.ma_ilosci:
                self.z.zglos("ostrzeżenie", "w pliku nie ma ilości tego elementu (IfcElementQuantity)"
                             + ("; ilości podaje tylko jego typ" if o.typ_elementu in typy else ""), o)


def bilans_spisy(od):
    """Spisy dla rdzen.bilans.zamknij: liczby z surowego tekstu przeciw temu, co odczytane albo opisane."""
    nad = {k: v[1] for k, v in od.klasy.items()}

    def w_pliku(klasa):
        return sum(n for k, n in od.spis.klasy.items() if klasa in nad.get(k, ()))

    def odczytane(klasa):
        return sum(1 for e in od.po_klasie(klasa) if e.id() in od.uzyte and e.id() in od.spis.po_nr)
    return {"rekordy": (len(od.spis.rekordy), od.odczytane_rekordy + od.opisane["rekordy"]),
            "obiekty": (w_pliku("IfcObjectDefinition"), sum(1 for o in od.z.obiekty if od.jest(o, "IfcObjectDefinition") and (o.status == NIEODCZYTANY or int(o.rekord[1:]) in od.spis.po_nr))),
            "właściwości": (w_pliku("IfcProperty"), odczytane("IfcProperty") + od.opisane["właściwości"]),
            "ilości": (w_pliku("IfcPhysicalQuantity"), odczytane("IfcPhysicalQuantity") + od.opisane["ilości"])}
