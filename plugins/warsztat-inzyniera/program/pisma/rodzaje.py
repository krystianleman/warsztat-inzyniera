"""Rodzaje dokumentów: pola, układ i podstawa. Żaden sprawdzony przepis nie narzuca wzoru tych dokumentów, więc
„wymagane” znaczy: potrzebne w praktyce. Przepisy wymagają czynności (odbioru, sprawdzenia); są wypisane w PODSTAWY."""
from typing import NamedTuple


class Pole(NamedTuple):
    klucz: str
    etykieta: str
    opis: str = ""
    wymagane: bool = True
    typ: str = "tekst"     # tekst | data | kwota | liczba | dlugi | tabela | podpisy
    kolumny: tuple = ()    # dla tabeli: ((Pole, szerokość cm), …), razem 16 cm z kolumną Lp.


class Rodzaj(NamedTuple):
    tytul: str
    sekcje: tuple          # ((nagłówek, (Pole, …)), …)
    podpisy: tuple
    podstawy: tuple


# (rodzaj podstawy, treść, źródło); wszystkie strony otwarte 2026-12-26
PB = "Prawo budowlane, Dz.U. 2026 poz. 524, "
DOKUMENTACJA = ("przepis", PB + "art. 3 pkt 13: protokoły odbiorów częściowych i końcowych należą do dokumentacji budowy", "https://lexlege.pl/prawo-budowlane/art-3/")
ODBIOR = ("praktyka", "elementy protokołu odbioru: uczestnicy i pełnomocnictwa, data, zakres, ocena jakości, wady i termin ich usunięcia",
          "https://inzynierbudownictwa.pl/jak-sporzadzac-protokol-odbioru-robot-budowlanych/ ; https://muratordom.pl/prawo/formalnosci-budowlane/wzor-protokol-koncowy-odbior-robot-budowlanych-aa-edgJ-MQVf-R1hs.html")
KC = "https://arslege.pl/kodeks-cywilny/k9/s2017/"

NAGLOWEK = (Pole("numer", "Numer", "numer dokumentu"), Pole("data", "Data", "data sporządzenia, RRRR-MM-DD", typ="data"),
            Pole("miejsce", "Miejsce", "miejscowość lub miejsce sporządzenia"))
UMOWA = (Pole("inwestycja", "Nazwa zadania", "nazwa zadania lub inwestycji"), Pole("adres", "Adres budowy", "adres albo opis położenia"),
         Pole("umowa", "Umowa", "numer i data umowy"), Pole("zamawiajacy", "Zamawiający / inwestor", "nazwa i adres"),
         Pole("wykonawca", "Wykonawca", "nazwa i adres"))
DANE = ("", (*NAGLOWEK, *UMOWA))


def tabela(klucz, etykieta, opis, *kolumny, wymagane=True):
    return Pole(klucz, etykieta, opis, wymagane, "tabela", kolumny)


def osoby(klucz="uczestnicy", etykieta="Uczestnicy"):
    return tabela(klucz, etykieta, "osoby obecne", (Pole("osoba", "Imię i nazwisko"), 6), (Pole("funkcja", "Funkcja"), 5), (Pole("strona", "Strona", "kogo reprezentuje, ewentualnie pełnomocnictwo"), 5))


ROBOTY = tabela("roboty", "Zakres odbieranych robót", "pozycje objęte odbiorem", (Pole("opis", "Opis robót"), 8.1),
                (Pole("ilosc", "Ilość", "liczba albo odwołanie do wyniku skryptu", typ="liczba"), 3.2), (Pole("jm", "Jm", "jednostka miary"), 1.5),
                (Pole("uwagi", "Uwagi", wymagane=False), 3.2))
WADY = tabela("wady", "Stwierdzone wady i usterki", "lista albo tekst „nie stwierdzono”", (Pole("opis", "Wada lub usterka"), 9.6),
              (Pole("termin", "Termin usunięcia", typ="data"), 3), (Pole("odpowiedzialny", "Odpowiedzialny"), 3.4))
ZALACZNIKI = tabela("zalaczniki", "Załączniki", "dokumenty dołączone; gdy ich nie ma: „brak”", (Pole("nazwa", "Nazwa dokumentu"), 16), wymagane=False)
USTALENIA = Pole("ustalenia", "Inne ustalenia", "gdy ich nie ma: „brak”", False, "dlugi")
STRONY = ("Zamawiający", "Wykonawca", "Inspektor nadzoru inwestorskiego", "Kierownik budowy")


def wynik(opis):
    return Pole("wynik", "Wynik odbioru", opis, typ="dlugi")


RODZAJE = {
    "odbior_czesciowy": Rodzaj("Protokół częściowego odbioru robót", (
        DANE, ("Podstawa i okres", (Pole("okres_od", "Roboty wykonane od", typ="data"), Pole("okres_do", "Roboty wykonane do", typ="data"),
                                    Pole("zgloszenie", "Zgłoszenie do odbioru", "data i sposób zgłoszenia", False))),
        ("", (osoby(),)), ("", (ROBOTY,)),
        ("Wartość robót", (Pole("wartosc", "Wartość odebranych robót", "kwota z walutą i dopiskiem netto lub brutto", typ="kwota"),
                           Pole("wartosc_narastajaco", "Wartość narastająco", "od początku umowy", False, "kwota"))),
        ("", (Pole("ocena", "Ocena jakości robót", "zgodność z umową, projektem i specyfikacją", typ="dlugi"),)), ("", (WADY,)),
        ("", (wynik("np. odebrano bez zastrzeżeń, odebrano z zastrzeżeniami, odmówiono odbioru z powodem"), USTALENIA)), ("", (ZALACZNIKI,))), STRONY,
        (("przepis", "Kodeks cywilny art. 654: bez odmiennego postanowienia umowy inwestor na żądanie wykonawcy przyjmuje roboty częściowo, za zapłatą części wynagrodzenia", KC), DOKUMENTACJA, ODBIOR)),
    "odbior_koncowy": Rodzaj("Protokół końcowego odbioru robót", (
        DANE, ("Podstawa odbioru", (Pole("zgloszenie", "Zgłoszenie do odbioru", "data wpisu do dziennika budowy lub pisma"),
                                    Pole("data_zakonczenia", "Data zakończenia robót", typ="data"), Pole("termin_umowny", "Termin umowny zakończenia", typ="data"))),
        ("", (osoby("uczestnicy", "Komisja odbiorowa"),)), ("", (ROBOTY,)),
        ("Wartość robót", (Pole("wartosc", "Wartość wykonanych robót", "kwota z walutą i dopiskiem netto lub brutto", typ="kwota"),)),
        ("", (Pole("ocena", "Ocena jakości robót", "zgodność z umową, projektem i specyfikacją", typ="dlugi"),)), ("", (WADY,)),
        ("", (tabela("dokumenty", "Przekazane dokumenty", "np. dokumentacja powykonawcza, deklaracje, protokoły prób", (Pole("nazwa", "Nazwa dokumentu"), 16)),)),
        ("", (wynik("np. odebrano bez zastrzeżeń, odebrano z zastrzeżeniami, odmówiono odbioru z powodem"),
              Pole("gwarancja", "Gwarancja i rękojmia", "początek i długość według umowy", False, "dlugi"), USTALENIA)), ("", (ZALACZNIKI,))), STRONY,
        (("przepis", "Kodeks cywilny art. 647: inwestor odbiera obiekt i płaci umówione wynagrodzenie", KC),
         ("przepis", PB + "art. 22 pkt 8 i 9: kierownik budowy przygotowuje dokumentację powykonawczą i zgłasza obiekt do odbioru wpisem do dziennika budowy", "https://lexlege.pl/prawo-budowlane/art-22/"), DOKUMENTACJA, ODBIOR)),
    "odbior_zanikajacych": Rodzaj("Protokół odbioru robót zanikających i ulegających zakryciu", (
        DANE, ("Podstawa odbioru", (Pole("zgloszenie", "Zgłoszenie do odbioru", "data wpisu do dziennika budowy lub pisma"),
                                    Pole("lokalizacja", "Położenie elementu", "osie, kondygnacja, rzędne"), Pole("dokumentacja", "Dokumentacja odniesienia", "numery rysunków i specyfikacji"))),
        ("", (osoby(),)), ("", (ROBOTY,)),
        ("", (Pole("badania", "Badania i pomiary", "wyniki i numery protokołów albo „nie wykonywano”", typ="dlugi"),
              Pole("ocena", "Ocena jakości robót", "zgodność z projektem i specyfikacją", typ="dlugi"))), ("", (WADY,)),
        ("", (wynik("odebrano albo nie odebrano, z powodem"), Pole("zgoda_na_zakrycie", "Zgoda na zakrycie robót", "tak albo nie, ewentualne warunki", typ="dlugi"), USTALENIA)),
        ("", (ZALACZNIKI,))), STRONY,
        (("przepis", PB + "art. 22 pkt 7: kierownik budowy zgłasza inwestorowi do sprawdzenia lub odbioru roboty ulegające zakryciu bądź zanikające", "https://lexlege.pl/prawo-budowlane/art-22/"),
         ("przepis", PB + "art. 25 pkt 3: inspektor nadzoru sprawdza i odbiera roboty ulegające zakryciu lub zanikające", "https://lexlege.pl/prawo-budowlane/art-25/"),
         ("praktyka", "wzory zamawiających: skład komisji, przedmiot odbioru, dokumenty, ocena, wady, wynik", "https://katowice.stat.gov.pl/files/gfx/katowice/pl/zamowieniapubliczne/783/1/1/zalacznik_nr_6_do_umowy_-_odbior_robot_zanikajacych_2.pdf ; załącznik nr 4 do umowy, Zarząd Zasobu Komunalnego we Wrocławiu (2019)"))),
    "narada": Rodzaj("Protokół z narady", (
        ("", (*NAGLOWEK, UMOWA[0], Pole("temat", "Temat narady"), Pole("prowadzacy", "Prowadzący"), Pole("protokolant", "Protokolant", "", False))),
        ("", (osoby(),)), ("", (Pole("omowiono", "Omówione sprawy", "przebieg narady", False, "dlugi"),)),
        ("", (tabela("ustalenia", "Ustalenia", "decyzje i zadania", (Pole("tresc", "Ustalenie"), 9), (Pole("odpowiedzialny", "Odpowiedzialny"), 4), (Pole("termin", "Termin", "data albo np. „na bieżąco”"), 3)),)),
        ("", (Pole("nastepna", "Następna narada", "data i miejsce", False, "dlugi"),)), ("", (ZALACZNIKI,))), ("Prowadzący", "Protokolant"),
        (("praktyka", "numer, data, uczestnicy z funkcją, ustalenia z osobą odpowiedzialną i terminem, załączniki; urzędowego wzoru nie znaleziono", "https://budarium.pl/zarzadzanie-budowa/protokoly-uzgodnienia-i-korespondencja/ (znana tylko ze streszczenia wyszukiwarki)"),)),
    "koniecznosc": Rodzaj("Protokół konieczności", (
        DANE, ("", (osoby("uczestnicy", "Skład komisji"),)),
        ("", (Pole("przyczyna", "Przyczyna konieczności", "okoliczności i kiedy je stwierdzono", typ="dlugi"),)),
        ("", (tabela("roboty", "Zakres robót", "roboty dodatkowe, zamienne lub zaniechane", (Pole("opis", "Opis robót"), 8.1), (Pole("rodzaj", "Rodzaj", "dodatkowe, zamienne albo zaniechane"), 3),
                     (Pole("ilosc", "Ilość", "liczba albo odwołanie do wyniku skryptu", typ="liczba"), 3.2), (Pole("jm", "Jm", "jednostka miary"), 1.7)),)),
        ("Wycena i skutki", (Pole("dokumentacja", "Powiązanie z dokumentacją", "rysunki, opis, stanowisko projektanta"), Pole("wartosc", "Szacunkowa wartość", "kwota z walutą i dopiskiem netto lub brutto", typ="kwota"),
                             Pole("podstawa_wyceny", "Podstawa wyceny", "kosztorys, ceny umowne"), Pole("wplyw_na_termin", "Wpływ na termin", "nowy termin albo „bez wpływu”"),
                             Pole("podstawa_zmiany", "Podstawa zmiany umowy", "paragraf umowy, a w zamówieniu publicznym także przepis"))),
        ("", (Pole("decyzja", "Wniosek komisji", typ="dlugi"), USTALENIA)), ("", (ZALACZNIKI,))), ("Zamawiający", "Wykonawca", "Inspektor nadzoru inwestorskiego", "Projektant"),
        (("przepis", "Prawo zamówień publicznych (Dz.U. 2026 poz. 793) art. 455: kiedy wolno zmienić umowę bez nowego postępowania; tylko zamówienia publiczne. Protokołu konieczności przepis nie wymienia", "https://lexlege.pl/zamow-publ/art-455/"),
         ("praktyka", "skład komisji, przyczyna, zakres, dokumentacja, wartość, wpływ na termin, decyzja; protokół sam nie zmienia umowy", "https://forms-legal.com/pl/polska/real-estate/property/protokol-koniecznosci-robot-dodatkowych"))),
    "material": Rodzaj("Wniosek o zatwierdzenie materiału", (
        DANE, ("Materiał", (Pole("material", "Materiał / urządzenie", "nazwa, typ, odmiana"), Pole("producent", "Producent"), Pole("dostawca", "Dostawca", "", False),
                            Pole("kraj", "Kraj pochodzenia", "", False), Pole("ilosc", "Ilość", "z jednostką", typ="kwota"), Pole("przeznaczenie", "Miejsce wbudowania"),
                            Pole("wymagania", "Wymagania projektu", "punkt projektu lub specyfikacji"), Pole("zgodnosc", "Dokument dopuszczający", "deklaracja właściwości użytkowych: numer i data; znak CE lub B"))),
        ("", (Pole("roznice", "Różnice względem projektu", "różnice materiału zamiennego albo „brak”", typ="dlugi"), Pole("uwagi", "Uwagi wykonawcy", "", False, "dlugi"))), ("", (ZALACZNIKI,)),
        ("Decyzja (wypełnia zamawiający)", ())), ("Wykonawca", "Inspektor nadzoru inwestorskiego", "Zamawiający"),
        (("przepis", PB + "art. 10: wolno stosować tylko wyroby wprowadzone do obrotu lub udostępnione zgodnie z przepisami", "https://lexlege.pl/prawo-budowlane/art-10/"),
         ("przepis", PB + "art. 25 pkt 2: inspektor sprawdza stosowanie wyrobów zgodnie z art. 10; samego wniosku przepis nie wymienia", "https://lexlege.pl/prawo-budowlane/art-25/"),
         ("praktyka", "wzór zamawiającego: materiał, producent lub dostawca, ilość, kraj, wymagania projektu, załączniki, status zatwierdzenia", "http://bip-lomza.pl/upload/32.3112.pdf"))),
    "obmiar": Rodzaj("Obmiar robót", (
        DANE, ("Podstawa obmiaru", (Pole("okres_od", "Okres od", typ="data"), Pole("okres_do", "Okres do", typ="data"), Pole("data_pomiaru", "Data pomiaru", typ="data"),
                                    Pole("dokumentacja", "Dokumentacja odniesienia", "rysunki, specyfikacja, kosztorys"),
                                    Pole("miejsca", "Miejsca po przecinku", "do ilu miejsc zaokrąglać wynik każdego działania, 0-6", typ="liczba"))),
        ("", (tabela("pozycje", "Obmiar", "pozycje obmiaru", (Pole("podstawa", "Podstawa", "numer pozycji kosztorysu lub specyfikacji"), 0), (Pole("opis", "Opis robót"), 0), (Pole("jm", "Jm", "jednostka miary"), 0),
                     (Pole("wiersze", "Działania", "lista: opis (gdzie) i dzialanie, np. „2*12,5*0,6”, „-0,9*2” albo odwołanie do wyniku skryptu"), 0)),)),
        ("", (Pole("uwagi", "Uwagi", "", False, "dlugi"),))), ("Sporządził", "Kierownik budowy", "Inspektor nadzoru inwestorskiego"),
        (("przepis", PB + "art. 3 pkt 13: książka obmiarów należy do dokumentacji budowy; układu tabeli przepis nie podaje", "https://lexlege.pl/prawo-budowlane/art-3/"),
         ("praktyka", "tabela: lp., podstawa, opis, jednostka, sposób obliczenia, ilość; nagłówek z umową, okresem i datą pomiaru", "https://mimira.eu/przetargi/wiki/obmiar-robot-budowlanych-wzor"))),
    "notatka": Rodzaj("Notatka służbowa", (
        ("", (*NAGLOWEK, Pole("sporzadzil", "Sporządził", "imię, nazwisko, stanowisko"), Pole("adresat", "Adresat", "", False), Pole("dotyczy", "Dotyczy"))),
        ("", (Pole("tresc", "Treść", "opis zdarzenia lub sprawy", typ="dlugi"), Pole("wnioski", "Wnioski i dalsze działania", "", False, "dlugi"))), ("", (ZALACZNIKI,))), ("Sporządził",),
        (("praktyka", "dokument wewnętrzny; przepisu ani wzoru źródłowego nie szukano", ""),)),
}


def pola(rodzaj):
    return [p for _, pp in RODZAJE[rodzaj].sekcje for p in pp]


def wzor(rodzaj):
    """Pusty plik danych: pola puste, opisy pod kluczami z podkreśleniem (program ich nie czyta)."""
    r = RODZAJE[rodzaj]

    def opis(p):
        return "; ".join(x for x in (p.opis, "RRRR-MM-DD" if p.typ == "data" and "RRRR" not in p.opis else "", "wymagane" if p.wymagane else "nieobowiązkowe") if x)
    d = {"rodzaj": rodzaj, "_opis": {}, "_zasady": [
        "Puste pole dostaje w dokumencie napis DO UZUPEŁNIENIA. Pole nieobowiązkowe, którego nie ma, wypełnij: nie dotyczy.",
        "Tekst do sprawdzenia: {\"wartosc\": \"...\", \"niepewne\": true}. Liczba z jednostką: {\"wartosc\": 1250.5, \"jednostka\": \"zł netto\", \"miejsca\": 2}, z przeliczeniem: {\"wartosc\": 1250, \"jednostka\": \"mm\", \"na\": \"m\"}.",
        "Liczba z wyniku: {\"z\": \"folder wyniku\", \"lista\": \"obiekty\", \"filtry\": {\"typ\": \"...\"}, \"pole\": \"...\", \"dzialanie\": \"suma|liczba|min|max\", \"jednostka_zrodla\": \"\", \"na\": \"m2\", \"miejsca\": 2}. Liczba sztuk: \"dzialanie\": \"liczba\" bez \"pole\". Folder liczony od pliku danych.",
        "Rachunek: {\"wzor\": \"a*b\", \"dane\": {\"a\": 2.5, \"b\": 4}, \"jednostka\": \"m2\", \"miejsca\": 2}. Liczby w zdaniu: {\"tekst\": \"Wykonano {n} ścian\", \"liczby\": {\"n\": ...}}.",
    ], "_podstawa": [f"{a}: {b}" + (f" [{c}, 2026-12-26]" if c else "") for a, b, c in r.podstawy]}
    for p in pola(rodzaj):
        d["_opis"][p.klucz] = {"": f"{p.etykieta}; {opis(p)}", **{k.klucz: f"{k.etykieta}; {opis(k)}" for k, _ in p.kolumny}} if p.kolumny else f"{p.etykieta}; {opis(p)}"
        d[p.klucz] = [{k.klucz: [{"opis": "", "dzialanie": ""}] if k.klucz == "wiersze" else "" for k, _ in p.kolumny}] if p.kolumny else ""
    d["_opis"]["podpisy"] = "role osób podpisujących; miejsce na podpis zostaje puste"
    d["podpisy"] = list(r.podpisy)
    return d
