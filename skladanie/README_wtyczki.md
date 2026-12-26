# Warsztat inżyniera

A Claude Code plugin for Windows that reads construction files and turns them into checked reports and site documents. It covers DWG and DXF drawings, IFC models, PDF, Word and Excel files, cost estimates, survey data, schedules, revision comparison, quantity take-offs, auxiliary structural calculations and site paperwork. Every number comes from a script, never from the language model, and anything unread or uncertain is reported. The skills, the program and its reports are in Polish.

## Setup: the plugin alone is not enough

The plugin contains only skills and readable Python source. It does not download or install anything. To work, it needs Python 3.12, Python libraries and converters that you install yourself:

1. Download `Zainstaluj_Warsztat_inzyniera.cmd` from https://github.com/krystianleman/warsztat-inzyniera/releases/latest and compare its SHA-256 with the release page. The file is not code-signed, so Windows may warn you.
2. Run it. It keeps this plugin and adds about 1 GB of libraries in `%USERPROFILE%\.warsztat-inzyniera`.

The installer downloads Python from python.org (only if missing), libraries from PyPI, Java from Adoptium (for MS Project MPP files) and ODA File Converter from opendesign.com. It also contains the LibreDWG programs that read DWG. Without the installer no file can be read; the plugin then says what is missing.

To remove everything, run the installer with `/odinstaluj`.

## Examples

- "Ile okien jest na rzucie `A-01 rew2.dxf`, a ile w kosztorysie hali?" (How many windows are on the plan, and how many in the estimate?)
- "Co się zmieniło między rewizją 1 a 2 tego rysunku?" (What changed between revisions 1 and 2?)
- "Jeśli ławy opóźnią się o 2 dni robocze, kiedy skończy się budowa?" (If the footings slip by 2 working days, when does the project end?)
- "Zrób w Wordzie protokół odbioru zbrojenia słupów; ilość weź z rysunku." (Write the reinforcement acceptance record in Word, with quantities from the drawing.)

## What it runs, writes and sends

- Runs `program/warsztat.py`, which starts the program in the prepared Python environment. The program calls LibreDWG, ODA File Converter, Java and the Windows text recognition (OCR for scans) as local processes, when they are installed and needed.
- Writes results to a new folder, by default next to the file it read, and its search index to `%USERPROFILE%\.warsztat-inzyniera`. Original files are never changed.
- Sends nothing over the network. What Claude reads from the results becomes part of your conversation with Claude.

## Limits

- Windows 10 or 11, x64, in Claude Code only.
- Structural calculations are auxiliary. A licensed engineer must check them before use.
- Real MPP files and ATH files exported from Norma have not been tested yet. RVT is not read; export the model to IFC.

## Help

Run `warsztat stan` through Claude to see what is installed. Report problems at https://github.com/krystianleman/warsztat-inzyniera/issues, without confidential files, because the repository is public.

License: GPL-3.0-or-later. Libraries: `LICENCJE.md`. DWG and AutoCAD are trademarks of Autodesk, Inc. This project is not affiliated with Autodesk, Open Design Alliance or Anthropic.
