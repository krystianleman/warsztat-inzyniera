"""OCR wbudowany w Windows (Windows.Media.Ocr) przez PowerShell 5.1; PowerShell 7 nie wczytuje typów WinRT.
API: learn.microsoft.com/uwp/api/windows.media.ocr.ocrengine. Silnik nie podaje pewności odczytu."""
import json
import os
from pathlib import Path

from rdzen.narzedzia import BladCzytnika, uruchom

JEZYK = "pl"
DPI = 300
MAX_PIKSELI = 10000  # OcrEngine.MaxImageDimension, odczytane w Windows 11 (26100)

# Bez cudzysłowów podwójnych: tekst idzie jako argument -Command. Moduły 5.1 wskazane wprost, bo PowerShell 7 podstawia swoje.
SKRYPT = r"""
$ErrorActionPreference = 'Stop'
$env:PSModulePath = $PSHOME + '\Modules'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$zadanie = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
function Czekaj($op, $typ) { $t = $zadanie.MakeGenericMethod($typ).Invoke($null, @($op)); $t.Wait(); $t.Result }
$kat = (Get-Location).ProviderPath
$wynik = @{ jezyki = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag }); linie = $null }
$silnik = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('%s'))
if ($silnik) {
  $plik = Czekaj ([Windows.Storage.StorageFile]::GetFileFromPathAsync($kat + '\strona.png')) ([Windows.Storage.StorageFile])
  $strumien = Czekaj ($plik.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  $dekoder = Czekaj ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($strumien)) ([Windows.Graphics.Imaging.BitmapDecoder])
  $obraz = Czekaj ($dekoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $odczyt = Czekaj ($silnik.RecognizeAsync($obraz)) ([Windows.Media.Ocr.OcrResult])
  $wynik.kat = $odczyt.TextAngle
  $wynik.linie = @($odczyt.Lines | ForEach-Object { @{ tekst = $_.Text; slowa = @($_.Words | ForEach-Object {
    $r = $_.BoundingRect; ,@($r.X, $r.Y, $r.Width, $r.Height) }) } })
  $strumien.Dispose()
}
[IO.File]::WriteAllText($kat + '\ocr.json', (ConvertTo-Json $wynik -Depth 6 -Compress))
"""


def czytaj(folder):
    """Czyta folder/strona.png; zwraca ([(tekst, ramka w pikselach)], kąt obrotu tekstu albo None).
    Przy kącie ramki są w obrazie wyprostowanym wokół środka (OcrResult.TextAngle); na stronę przenosi je silnik."""
    ps = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    wy = Path(folder) / "ocr.json"
    wy.unlink(missing_ok=True)
    kod, kom = uruchom([ps, "-NoProfile", "-NonInteractive", "-Command", SKRYPT % JEZYK], folder)
    if kod or not wy.is_file():
        raise BladCzytnika(f"OCR Windows nie zadziałał: {' '.join(kom.split())[:300] or f'kod {kod}'}")
    d = json.loads(wy.read_text("utf-8"))
    if d["linie"] is None:
        raise BladCzytnika(f"OCR Windows nie ma języka „{JEZYK}” (zainstalowane: {', '.join(d['jezyki']) or 'żaden'}); "
                           "dodaj polski w Ustawieniach Windows: Czas i język, Język i region")
    linie = []
    for w in d["linie"]:
        x, y, s, h = zip(*w["slowa"])
        linie.append((w["tekst"], (min(x), min(y), max(a + b for a, b in zip(x, s)), max(a + b for a, b in zip(y, h)))))
    return linie, d.get("kat")
