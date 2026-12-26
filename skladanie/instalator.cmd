@echo off
rem Warsztat inzyniera: instalator w jednym pliku. Uruchom dwuklikiem. Odinstalowanie: ten sam plik z parametrem /odinstaluj
setlocal
chcp 65001 >nul
set "WARSZTAT_PLIK=%~f0"
set "WARSZTAT_ARGI=%*"
powershell -NoProfile -Command "$t=[IO.File]::ReadAllText($env:WARSZTAT_PLIK,[Text.Encoding]::UTF8); $a=$t.IndexOf('#PS_'+'START'); $b=$t.IndexOf('#PS_'+'KONIEC'); if($a -lt 0 -or $b -lt 0){'Plik instalatora jest uszkodzony. Pobierz go ponownie.'; exit 2}; & ([scriptblock]::Create($t.Substring($a,$b-$a)))"
set "KOD=%ERRORLEVEL%"
if not defined WARSZTAT_BEZ_PAUZY pause
exit /b %KOD%
#PS_START
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$WERSJA = '@WERSJA@'
$SUMA = '@SUMA@'
$RYNEK = 'warsztat-lokalny'
$WTYCZKA = "warsztat-inzyniera@$RYNEK"
$DOM = if ($env:WARSZTAT_DANE) { $env:WARSZTAT_DANE } else { Join-Path $env:USERPROFILE '.warsztat-inzyniera' }
$LOG = Join-Path $DOM 'instalacja.log'

function Pisz($t, $kolor = 'Gray') { Write-Host $t -ForegroundColor $kolor; if (Test-Path -LiteralPath $DOM) { Add-Content -LiteralPath $LOG -Value "$(Get-Date -Format s) $t" -Encoding UTF8 } }

# Program zewnętrzny: wynik do logu; w PowerShell 5.1 sam komunikat na stderr nie może przerwać instalacji.
function Uruchom($program, [string[]]$argi, [switch]$pokaz) {
    $ErrorActionPreference = 'Continue'
    $w = & $program @argi 2>&1 | ForEach-Object { if ($pokaz -and "$_" -match '\S') { Write-Host "      $_" }; "$_" }
    $script:kod = $LASTEXITCODE
    if ($w) { Add-Content -LiteralPath $LOG -Value $w -Encoding UTF8 }
    return ($w -join "`n")
}

function ZnajdzPythona {
    $proby = @(, @('py', '-3.12')) + @(, @('python')) + @(, @('python3'))
    $proby += @(, @((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe')))
    foreach ($p in $proby) {
        if (-not (Get-Command $p[0] -ErrorAction SilentlyContinue)) { continue }
        $argi = @($p | Select-Object -Skip 1) + @('-c', 'import sys; print(sys._base_executable if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 else 1/0)')
        $w = Uruchom $p[0] $argi
        if ($script:kod -eq 0 -and $w) { $e = ($w -split "`n")[-1].Trim(); if (Test-Path -LiteralPath $e) { return $e } }
    }
    return $null
}

function ZainstalujPythona {
    $url = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe'
    $plik = Join-Path $DOM 'python-instalator.exe'
    Pisz '      Brak Pythona 3.12, pobieram go z python.org (26 MB)...'
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $plik
    $p = Get-AuthenticodeSignature -LiteralPath $plik
    if ($p.Status -ne 'Valid' -or $p.SignerCertificate.Subject -notmatch 'O=Python Software Foundation') {
        Remove-Item -LiteralPath $plik -Force
        throw 'Pobrany instalator Pythona nie ma poprawnego podpisu Python Software Foundation. Przerwano, nic nie zainstalowano.'
    }
    if ($env:WARSZTAT_PROBA -eq 'python') { Pisz '      PRÓBA: podpis poprawny, instalacji nie uruchamiam.'; Remove-Item -LiteralPath $plik -Force; return }
    # Tylko dla bieżącego użytkownika, bez uprawnień administratora i bez zmiany PATH.
    $r = Start-Process -FilePath $plik -ArgumentList '/quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0 Shortcuts=0' -Wait -PassThru
    Remove-Item -LiteralPath $plik -Force
    if ($r.ExitCode -notin 0, 3010) { throw "Instalator Pythona zakończył się błędem $($r.ExitCode)." }
}

function ZnajdzClaude {
    $k = @()
    $c = Get-Command claude.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { $k += $c.Source }
    $k += Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    # Program Claude na pulpit ma własną kopię polecenia; bierzemy najnowszą.
    $wzory = "$env:LOCALAPPDATA\Claude*\claude-code\*\claude.exe", "$env:LOCALAPPDATA\Claude*\*\claude-code\*\claude.exe", "$env:LOCALAPPDATA\Claude*\*\claude-code\*\*\claude.exe",
        "$env:APPDATA\Claude*\claude-code\*\claude.exe", "$env:APPDATA\Claude*\claude-code\*\*\claude.exe",
        "$env:LOCALAPPDATA\Packages\Claude*\LocalCache\*\Claude*\claude-code\*\claude.exe", "$env:LOCALAPPDATA\Packages\Claude*\LocalCache\*\Claude*\claude-code\*\*\claude.exe"
    $k += Get-ChildItem -Path $wzory -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | ForEach-Object FullName
    foreach ($e in $k) { if (Test-Path -LiteralPath $e) { $null = Uruchom $e @('plugin', '--help'); if ($script:kod -eq 0) { return $e } } }
    return $null
}

try {
    if ("$env:WARSZTAT_ARGI" -match '/odinstaluj') {
        Write-Host "Odinstaluję wtyczkę i usunę folder $DOM (biblioteki, indeks i zapisane odczyty)."
        Write-Host 'Pythona i plików projektów nie ruszam.'
        if (-not $env:WARSZTAT_BEZ_PAUZY -and (Read-Host 'Kontynuować? [t/N]') -notmatch '^[tT]') { exit 1 }
        if (-not (Test-Path -LiteralPath (Join-Path $DOM 'wtyczka\.claude-plugin\marketplace.json'))) { throw "W folderze $DOM nie ma Warsztatu. Niczego nie usunięto." }
        $c = ZnajdzClaude
        if ($c) { $null = Uruchom $c @('plugin', 'uninstall', $WTYCZKA, '--scope', 'user'); $null = Uruchom $c @('plugin', 'marketplace', 'remove', $RYNEK) }
        Remove-Item -LiteralPath $DOM -Recurse -Force
        Write-Host 'Odinstalowano.' -ForegroundColor Green
        exit 0
    }

    New-Item -ItemType Directory -Force -Path $DOM | Out-Null
    Pisz "Warsztat inżyniera $WERSJA" 'Cyan'
    Pisz '[1/5] Rozpakowuję wtyczkę...'
    $t = [IO.File]::ReadAllText($env:WARSZTAT_PLIK, [Text.Encoding]::UTF8)
    $znak = '#PACZKA' + '_BASE64'
    $i = $t.IndexOf($znak)
    if ($i -lt 0) { throw 'Plik instalatora jest niepełny. Pobierz go ponownie.' }
    try { $b = [Convert]::FromBase64String(($t.Substring($i + $znak.Length) -replace '\s', '')) } catch { throw 'Plik instalatora jest uszkodzony. Pobierz go ponownie.' }
    $s = [BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($b)).Replace('-', '')
    if ($s -ne $SUMA) { throw 'Plik instalatora jest uszkodzony (zła suma kontrolna). Pobierz go ponownie.' }
    $cel = Join-Path $DOM 'wtyczka'; $nowa = "$cel.nowa"
    if (Test-Path -LiteralPath $nowa) { Remove-Item -LiteralPath $nowa -Recurse -Force }
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    $zip = New-Object IO.Compression.ZipArchive((New-Object IO.MemoryStream(, $b)))
    [IO.Compression.ZipFileExtensions]::ExtractToDirectory($zip, $nowa)
    $zip.Dispose()
    if (Test-Path -LiteralPath $cel) { Remove-Item -LiteralPath $cel -Recurse -Force }
    Move-Item -LiteralPath $nowa -Destination $cel

    Pisz '[2/5] Sprawdzam, co już masz...'
    $program = Join-Path $cel 'warsztat-inzyniera\program'
    $start = Join-Path $program 'warsztat.py'
    $doinst = Join-Path $cel 'instalator\doinstaluj.py'
    $py = ZnajdzPythona
    $claude = ZnajdzClaude
    Pisz ('      Claude                       ' + $(if ($claude) { "jest, podepnę wtyczkę: $claude" } else { 'brak -> resztę przygotuję, a wtyczkę podepniesz po jego instalacji' }))
    Pisz ('      Python 3.12                  ' + $(if ($py) { "jest, użyję go: $py" } else { 'brak -> zainstaluję z python.org' }))
    if ($env:WARSZTAT_PROBA -eq 'python') { ZainstalujPythona }
    if (-not $py) { ZainstalujPythona; $py = ZnajdzPythona }
    if (-not $py) { throw 'Python 3.12 nadal nie działa mimo instalacji.' }
    $w = Uruchom $py @('-X', 'utf8', $doinst, '--program', $program, '--dane', $DOM, 'przeglad')
    if ($script:kod -ne 0) { throw $w }
    $w -split "`n" | ForEach-Object { Pisz "      $_" }

    Pisz '[3/5] Dociągam to, czego brakuje (przy pierwszej instalacji ok. 1 GB na dysku i 5-15 minut, okno może długo stać bez zmian)...'
    $w = Uruchom $py @('-X', 'utf8', $doinst, '--program', $program, '--dane', $DOM, 'przygotuj', 'wszystko') -pokaz
    if ($script:kod -ne 0) { throw "Nie udało się pobrać brakujących części:`n$w" }

    Pisz '[4/5] Próba kontrolna: odczyt przykładowego rysunku...'
    $wyn = Join-Path $DOM 'proba'
    $w = Uruchom $py @('-X', 'utf8', $start, '--dane', $DOM, (Join-Path $program 'probka.dxf'), '--wynik', $wyn)
    if ($script:kod -ne 0 -or $w -notmatch 'Bilans się zgadza') { throw "Próba kontrolna nie powiodła się:`n$w" }
    Remove-Item -LiteralPath $wyn -Recurse -Force

    Pisz '[5/5] Podpinam wtyczkę do Claude...'
    $c = $claude
    if (-not $c) {
        Pisz 'Warsztat jest gotowy, ale nie znalazłam Claude na tym komputerze.' 'Yellow'
        Pisz 'Zainstaluj Claude (claude.com/download), otwórz raz zakładkę Code i uruchom ten plik ponownie.' 'Yellow'
        exit 1
    }
    # Wtyczka z katalogu lub z GitHuba: druga, lokalna kopia dałaby podwójne skille.
    $w = Uruchom $c @('plugin', 'list')
    if ($w -match 'warsztat-inzyniera@(?!warsztat-lokalny)[\w-]+') {
        Pisz "      Masz już wtyczkę $($Matches[0]); zostaje ona, dołożyłam tylko biblioteki i konwertery."
        $null = Uruchom $c @('plugin', 'uninstall', $WTYCZKA, '--scope', 'user')
        $null = Uruchom $c @('plugin', 'marketplace', 'remove', $RYNEK)
        Pisz 'GOTOWE. Otwórz w Claude nową rozmowę (zakładka Code) i wskaż plik albo folder z projektem.' 'Green'
        exit 0
    }
    # Poprzednia instalacja: usunąć i dodać, bo wtyczka w tej samej wersji nie odświeża się sama.
    $null = Uruchom $c @('plugin', 'uninstall', $WTYCZKA, '--scope', 'user')
    $null = Uruchom $c @('plugin', 'marketplace', 'remove', $RYNEK)
    $w = Uruchom $c @('plugin', 'marketplace', 'add', $cel)
    if ($script:kod -ne 0) { throw "Claude nie przyjął wtyczki:`n$w" }
    $w = Uruchom $c @('plugin', 'install', $WTYCZKA, '--scope', 'user')
    if ($script:kod -ne 0) { throw "Claude nie zainstalował wtyczki:`n$w" }
    $w = Uruchom $c @('plugin', 'list')
    if ($w -notmatch 'warsztat-inzyniera') { throw "Wtyczki nie ma na liście Claude:`n$w" }

    Pisz ''
    Pisz 'GOTOWE. Otwórz w Claude nową rozmowę (zakładka Code) i wskaż plik albo folder z projektem.' 'Green'
    exit 0
}
catch {
    Pisz "BŁĄD: $($_.Exception.Message)" 'Red'
    Write-Host "Szczegóły: $LOG"
    exit 2
}
#PS_KONIEC
#PACZKA_BASE64
