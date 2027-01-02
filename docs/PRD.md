# mimufs — Product Requirements Document

| | |
|---|---|
| **Product** | mimufs — local desktop app for MIM@UF data ETL (and, later, visualization) |
| **Repository** | https://github.com/diogocarapito/mimufs (public, GPL-3.0) |
| **Website** | https://mimufs.com (GitHub Pages) |
| **Owner** | Diogo Carapito |
| **Status** | Draft v0.1 — MVP / proof of concept scope |
| **Date** | 2026-11-24 |

---

## 1. Summary

Family medicine units (USF/UCSP) in Portugal hold a large amount of clinical activity data in **MIM@UF**, but getting a usable, analysis-ready dataset out of it is slow and error-prone: dozens of reports, each with its own filters, some needing one extraction per month or quarter, some needing batches of ICPC codes, all exported as `.xls` files with a metadata block on top and inconsistent column headers.

**mimufs** is an open-source, cross-platform (macOS / Windows / Linux) desktop app that **guides a clinician, step by step, from "I have never used these MIM@UF reports" to a clean, validated, patient-level dataset**, entirely on their own computer. It checks every file the user imports, tells them exactly what is right or wrong with it, assembles all files into one dataset, helps them clean implausible values with transparent and reversible rules, and exports ready-made tables.

**Privacy is the core feature.** Patient data never leaves the machine. The only network call the app ever makes is an optional check for new versions.

## 2. Problem

1. **Knowing what to extract is hard.** The useful reports are spread across MIM@UF menus (P01–P10), each with its own filters. Users with little MIM@UF experience don't know which reports, filters or periods they need.
2. **Some reports need many extractions.** For example, new problems need 12 monthly files, prescriptions need 4 quarterly files, problem lists need several batches of ICPC codes, and biometrics and lab results need one file per data type.
3. **Mistakes go unnoticed.** Common mistakes include a wrong month, the wrong unit, a missing "C/ Med Fam" flag, a forgotten ICPC batch, a file silently truncated at the `.xls` row limit, or the same month imported twice. They only show up (if ever) at analysis time.
4. **Raw values are dirty.** Examples: HbA1c entered as `65` (missing decimal point), as `110` (average glucose in mg/dL), or in IFCC mmol/mol. Height may be in metres, and systolic/diastolic blood pressure may be swapped.
5. **Free-text categories differ per unit and per person.** Appointment types are one example.
6. **Existing workarounds** (Excel macros, ad-hoc Python, cloud tools) either need technical skills or send sensitive data somewhere it shouldn't go.

## 3. Goals and non-goals

### 3.1 Goals (MVP / proof of concept)

- G1. A guided, step-by-step **ETL workflow** with clear status at every step (green / orange / red).
- G2. **Per-report extraction instructions** written for novice MIM@UF users.
- G3. **Automatic validation** of every imported file (metadata *and* structure) with human-readable explanations.
- G4. A **per-report info card** summarising the relevant metadata. Multi-file reports (monthly, quarterly, batches) are merged into a single card.
- G5. **Aggregation** of all validated files into one patient-level dataset, about 30,000 patients × 700–800 columns.
- G6. **Data quality assessment and cleaning** for lab results and biometrics, with rule-based suggestions, user confirmation, original values kept, and a full audit log.
- G7. A **user-defined mapping tool** to standardise appointment types (and, later, other categorical fields).
- G8. **Output tables**: all USF patients; patients per doctor.
- G9. **100% local processing.** No telemetry and no third-party services.
- G10. An **update notifier**: checks whether a new version exists, shows a short changelog and asks whether to download it.
- G11. A **static website** on mimufs.com with downloads, an About page and a changelog.

### 3.2 Non-goals (MVP)

- Data visualization / dashboards (Phase 2).
- Automating MIM@UF itself (clicking through the platform). The earlier `pyautogui` experiment in the repo is retired; the app *guides*, the user *extracts*.
- Multi-user, servers, sync, cloud backups.
- Code signing / notarisation (users will see "unidentified developer" warnings; the website explains how to proceed).
- Languages other than PT-PT in the UI.
- Silent auto-update.

## 4. Users

| Persona | Context | Needs |
|---|---|---|
| **Novice clinician** (family doctor, nurse, intern) | Uses MIM@UF rarely, on an SNS PC managed by SPMS (Windows, usually **no admin rights**) | Exact click-by-click instructions; immediate "is this file right?" feedback; no installation hurdles |
| **Unit coordinator / quality lead** | Prepares annual unit reports, indicator reviews, audits | Complete, reproducible datasets for 1–2 years; per-doctor tables |
| **Analyst clinician** (e.g. Diogo) | Comfortable with Python/R | Clean exports (CSV/Parquet/XLSX), a transparent audit log, reproducible rules |

**Environments:** SPMS-managed Windows 10/11 PCs (no admin, possibly strict antivirus) and personal laptops (macOS Apple Silicon/Intel, Windows, Linux).

**UI language:** PT-PT. Code, docs, specs: English.

## 5. Product principles

1. **Local by design.** Nothing about patients ever leaves the computer. This must be demonstrable, not just promised (see TECH_SPECS §12).
2. **Guide, don't assume.** Every step says what to do, why, and how to know it worked.
3. **Never block silently.** Every orange or red state explains *what* is wrong, *where*, and *how to fix it*.
4. **Never destroy data.** Raw imports are kept as they were. Every correction is reversible and logged.
5. **Reproducible.** The same files plus the same rules and decisions always give the same dataset. Projects can be re-opened and re-run.
6. **Configuration over code.** Report definitions, validation rules and cleaning rules live in versioned data files (YAML), so new reports can be added without touching the app's code.

## 6. Core workflow

The app is a **linear wizard with a persistent step list**. Each step has a status badge, and later steps unlock when earlier ones pass.

**Navigation model (chosen UI direction: "B v2 — console"; mockups in `docs/ui/`).** Each phase below is a big step made of small **sub-steps**. The phases (01–06) sit in a horizontal **step bar** under the title bar, in order, each with its status as icon + colour + label (✓ Concluído green, ⚠ Incompleto amber, ⊗ Com erros red, ○ Por fazer / 🔒 Bloqueado grey); clicking one opens it where it was left (locked phases open as a preview). The **left bar** lists only the current phase's sub-steps, with no project header or phase title above them (the title bar names the project as «doctor · unit · period», the step bar the phase; 2027-01-02). **Extraction and import share one phase, 02 Extração & Importação** (split into two phases on 2026-12-09, merged back on 2026-12-12): the left bar starts with an **"Importar tudo" drop zone** for files, folders and `.zip`/`.7z` archives, every report is one sub-step (the tutorial until it has files, then its files and checks, §6.3), and the phase ends with a "Rever e continuar" sub-step that acts as the gate. A footer has *Anterior / Seguinte* buttons and shows "Sub-passo n de N". The app behaves like a desktop application, not a web page. The window never scrolls as a whole; each pane (navigation, content, validation panel, log) scrolls on its own. A collapsible validation log sits at the bottom. **Dark and light themes** can be switched from the title bar, and the choice is remembered in settings.

```
01 Projeto  →  02 Extração & Importação  →  03 Agregação  →  04 Qualidade dos dados
           →  05 Cálculos (LDL, SCORE2, DRC, IMC)  →  06 Tabelas & Exportação
           →  [Phase 2: 07 Visualização]
```

### 6.1 Step status model

| Status | Icon | Meaning | Can proceed? |
|---|---|---|---|
| **Valid** | 🟢 green check | All checks passed | Yes |
| **Warning** | 🟠 orange triangle | Usable but incomplete or suspicious (e.g. 11 of 12 months, a filter mismatch) | **Missing extractions** (S01 missing slots or months, S02 missing ICPC sets): **yes, without acknowledgement** (decided 2026-12-12); the report page explains why complete files are still recommended. **Any other warning**: yes, **after explicit acknowledgement** ("Continuar mesmo assim"), which is recorded in the project log and covers only those warnings, so importing a missing month doesn't undo it |
| **Error** | 🔴 red danger | Cannot be used (wrong report, wrong unit, truncated, unreadable) | No, until fixed or the file is removed |
| **Pending** | ⚪ grey | Not started | — |
| **Optional/skipped** | ⚪ dashed | Report marked optional and skipped by the user | Yes |

A step's status is the worst status among its items, ignoring skipped optional items.

### 6.2 Landing page and Step 0 — New project

**Landing page ("Projetos")** — what the app shows on start when no project is open (mockup: `docs/ui/mimufs-ui-v2-home-*.png`):
- **Recent projects**: the doctor as the title; unit · year and description below (no doctor: unit · year is the title), folder path, progress ("Passo 02 · 9/18 relatórios", reports done in Extração & Importação, or "Concluído"), last opened. Click opens the project where it was left.
- An **X** on each recent project asks for confirmation ("Remover projeto"). By default the project only leaves the list and its files stay on disk; a checkbox also moves its files to the OS trash (Lixo / Reciclagem), where they can be recovered: the `.mimufs` file, plus `raw/`, `exports/` and `logs/` unless another project shares the folder. A project whose file is missing is greyed out but keeps its X.
- Buttons **"+ Novo projeto"** (primary) and **"Abrir projeto…"** (pick a `.mimufs` file).
- **Dictionaries** card: medication, ICPC-2 and indicators, with counts and a "Gerir dicionários" button (§7.5).
- Clicking the `mimufs` name in the title bar returns to this page from any project.

**"Novo projeto"** first asks **"Como quer começar?"** (a small dialog, decided 2026-12-14):

- **Começar do zero** (the reports are still to be extracted): a short form with only **Unidade(s)**, **Período** and the folder. Médico comes from Settings, the médico orientador is set later (S05 offers the family doctors of P01.01.L01 once it is imported, or 01 Projeto). After "Criar projeto ›" the app opens the **first report's tutorial** in 02 and the user extracts the reports one by one.
- **Abrir pasta com extrações** (the files are already exported): the user picks a folder (subfolders, `.zip`/`.7z` included). The app opens the project screen at once and reads the MIM@UF headers there (`core.discover`, nothing stored), showing the file being read, a progress bar with its percentage and **Cancelar** (back to the landing page), the same card as «Construir dataset» in 03 (decided 2026-12-18); then it opens the full form **filled with what it found**, each field marked "Encontrado nos ficheiros" or "Não encontrado nos ficheiros: preencha à mão": **Unidade** (filter/Páginas; another unit only when it has a set of files of its own), **Médico orientador** (a specific doctor in the `Médico Familia` page, else a doctor page value that is a family doctor in P01.01.L01, else the most frequent doctor page value), **Médico** (the doctor of the work pages, `Médico de Registo`/`Médico Consulta`/`Médico`, preferring one who is not the orientador, else the orientador; Settings only when the files name no doctor, and the note says so: decided 2026-12-14), **Período** (first to last month the files cover, in the year most files cover). A card above the fields says how many exports of how many reports were found, and which files will be refused. "Criar projeto ›" creates the project, **imports the folder** and opens **Rever e continuar**. A folder with nothing to import opens the plain form.

The form sits on the project screen at **01 Projeto › Dados do projeto** (no dialog, decided 2026-12-09; the old mockup is `docs/ui/mimufs-ui-v2-new-project-dark.png`): the step bar shows 01 *Por fazer* and 02–06 *Bloqueado*, the footer has **Cancelar** (back to the landing page, nothing written) and **Criar projeto ›**. Nothing is written to disk until then. Its fields (all of them, except in "Começar do zero"):

| Field | Required | Notes |
|---|---|---|
| **Unidade** | yes | Exactly as it appears in MIM@UF (filter "Unidade Funcional"), e.g. `USF Exemplo`. Used by check V03. **"+ Acrescentar unidade"** adds up to 2 more units (3 in all, decided 2026-12-09): each needs its own extractions (every slot is repeated per unit and the slot grid is grouped by unit), a file may hold only one unit (V03), and joined report tables carry a `Unidade` column. Each extra unit has a checkbox **"Incluir na análise"** (default on): its files are imported and checked either way; the flag is for the later phases |
| **Médico** | yes | Who does the project (e.g. the interno). Pre-filled from Settings (set on first launch); editable per project |
| **Médico orientador** | yes | As it appears in MIM@UF (`NOME: M 00000`). The first one is the main orientador and is checked against the family doctors of P01.01.L01 (S05). **"+ Acrescentar orientador"** adds up to 2 more, each with a checkbox **"Incluir na análise de lista"** (the main one is always included). Projects made before 2026-12-09 have none: S05 then asks for one, offering the doctors of P01.01.L01 |
| **Descrição** | no | Free text, e.g. "Relatório anual da USF" |
| Período | yes (pre-filled) | Start and end date, to the day (the previous calendar year by default). **"+ Acrescentar período (interrupção)"** splits it around a gap, e.g. a doctor's leave; periods can't overlap and may touch at most 2 calendar years. Editable later in phase 01, which re-validates every report (decided 2026-11-28; replaces the year selector) |
| Pasta do projeto | yes (pre-filled) | Default `~/Documentos/mimufs/<Unidade>_<Ano>`; "Escolher…" opens a folder picker |

- Inline validation: empty Unidade, Médico or Médico orientador shows a message under the field and blocks creation ("Começar do zero": only Unidade).
- Warning shown in the dialog: *the folder will contain identifiable clinical data; keep it only on an encrypted disk.*
- **After "Criar projeto ›"**: the project folder and database are created, phase 01 "Projeto" is marked ✓ (its values stay editable there), and the app opens the **first sub-step of phase 02 (Extração & Importação)**, with every report "Por importar" (from a folder: after importing it, at "Rever e continuar").
- After P01.01.L01 is imported, the app checks the main orientador's name against the doctors found in the file (`NOME: M 00000` format). If there's no exact match, it shows 🟠 with the closest names to pick from; in phase 01 the orientador fields suggest those names while typing.
- Phase 01 edits every field (units, médico, orientadores, descrição, períodos) and, folded behind «Definições avançadas ▸», the months tolerance of P06.01.01.L03 (months before the start accepted, last months of the period not required, months after the end accepted with a warning; «Repor predefinições»; decided 2026-12-29); changing units, orientadores or periods re-runs every check of phase 02 on every imported report, with a progress bar, and «Guardado» then says how many reports were re-checked (decided 2026-12-28). Saving with nothing the checks use changed re-runs nothing.
- A project = one folder holding a single project database file (`<name>.mimufs`), a `raw/` copy of every imported file, `exports/`, and `logs/`. Opening a project restores every step's state.

### 6.3 Step 02 Extração & Importação (MVP focus)

Extraction and import were two phases from 2026-12-09 and are **one phase again since 2026-12-12**: each report is a single sub-step whose middle pane follows the report's state, and every error and warning is shown there, next to its file.

The screen has three panes:

- **Left: report checklist**, grouped by source/theme. Each item shows a status icon and a progress counter (e.g. `P04.01.L05 · 9/12 meses`).
- **Centre: the selected report**. Always: the code/source/level line, the title, **why** (one line on what the report is used for), "Relatório opcional · Dispensar" for optional reports, and the **required extractions ("slots")**: a grid of the expected files, e.g. Jan…Dec, T1…T4, ICPC batch 1…n, or one per Tipo Dado, each with its own status (one grid per unit in multi-unit projects). Then:
  - **No file yet**: a line saying so and pointing to "Importar tudo", and the **tutorial**, open: the numbered **"Como extrair"** steps (click-by-click MIM@UF or SClínico instructions with the exact filters; one more step per extra unit; screenshots later), the ICPC copy helper (P04.01.L01), and a card **"O ficheiro exportado deve ter"**: the report name, the filter fields (the parameters MIM@UF asks for), the Páginas fields and the columns (in any order), i.e. what checks V13 and V07 confirm at import.
  - **Files imported**: a red line when files have errors ("corrija-os ou remova-os para poder continuar"), then each file (status · name · slots · rows, **Ver ficheiro ▸**, **Remover**) with **its own errors and warnings right under it** (what, where, how to fix). **"Ver ficheiro ▸"** opens the file in place, under its row (decided 2026-12-12; several can be open to compare, and they stay open while browsing): its **metadata block as in the export** (title, «Filtro do relatório», «Páginas», rebuilt from what was read; the byte copy in `raw/` stays the original), then the **data table** (the first 50 rows, «Mostrar as n linhas» for all; a fixed height, scrolling inside, both ways) and the footer rows removed at import. Then an amber **"Extrações em falta"** card when slots, months or ICPC sets are missing: it says they **don't block** the next phase, why complete files are still recommended (missing months or sets stay empty in the dataset, and counts, means and indicators come out lower with nothing in the final tables to show it), and lists what is missing. Then the report's other warnings (e.g. S05, with the doctor names to pick from) and **"Continuar mesmo assim"** when they need acknowledging. The tutorial folds behind a **"Como extrair ▸"** link (it stays open per report once opened).
  - Files refused by the last import (unreadable, unknown report) are listed at the top, "Recusados na última importação", only on the page that was open when the import ended: moving to another report hides them, so each report shows only its own state (decided 2026-12-12). The gate keeps the full list until the next import, and the validation log keeps them all.
  - There is no drop zone on the report itself (decided 2026-12-08): files go to "Importar tudo".
- **Right: Metadados** only (the info card, §6.3.3). No issues and no table here (decided 2026-12-12: both are in the middle, with their file).
- No status pill above the report: the left bar and the step bar already show each status.
- The validation log at the bottom starts collapsed.

Files are imported in one place: the **"Importar tudo"** drop zone at the top of the left bar (drag & drop, or its "Importar…" button: `.xls`/`.xlsx`, the SClínico `.pdf`/`.csv`, folders, `.zip`/`.7z`). The app **auto-detects** which report and slot each file belongs to from its content, so the user doesn't need to name files, and lists any it couldn't recognise. It also takes **`.zip` and `.7z` archives** (several at once, inside folders, or nested): their files are imported as if dropped one by one. If an archive is **encrypted**, a small window asks for its password ("Arquivo protegido"); a wrong password asks again, "Ignorar este arquivo" skips it (it is then listed as refused, V01), and a password that opened one archive of the drop is tried on the next ones first. Passwords are never saved. Only the extracted report files get a byte copy in `raw/`; the archive itself is not kept. While files import, a progress card above the page shows the file being imported, the percentage and **Cancelar**: the import stops before the next file, the files already imported stay and are validated, and a note says to import only the rest, since a file imported twice is a duplicate (V11) (decided 2026-12-18).

#### 6.3.1 Report catalogue (MVP)

Defaults below assume the project period is the calendar year Y (e.g. 2024). With any other period (§6.2): "Jan Y" means the **first** month of the period and "Dec Y" the **last**; "12 months" means every month the periods touch (months entirely inside an interruption aren't needed); "year Y" means each calendar year touched. MIM@UF exports whole months, so events are filtered to the exact days at aggregation (M2). Every MIM@UF row has a spec in `src/mimufs/core/specs/reports/<code>.yaml`, generated from the real headers in `docs/reference/MIMUF_Header_examples.xlsx` and checked against them column by column.

| # | Data | Source / code | Extractions ("slots") | Level | Required | Notes |
|---|---|---|---|---|---|---|
| 1 | Appointments carried out | SClínico Administrativo (PDF) | 1 per project year | event | no | Read from the PDF with tabula (Diogo's script); CSV fallback (§7.1). Optional since 2027-01-02: without it the dataset has every patient but nothing built from appointments (§6.4) |
| 2 | Registered patients by family doctor | P01.01.L01 Inscritos > Utente | 1 (Dec Y) | patient | yes | The January extraction was dropped (Diogo, 2026-12-11): see the open question on "Saídas da lista" (§12.2) |
| 3 | Patient data | P01.01.L03 Inscritos > Dados dos Utentes | 1 (Dec Y) | patient | yes | Nationality, education, profession, registration type, fee-exemption reason. **Morada, Código Postal and Telefone are dropped at import** |
| 4 | Current registration | P01.01.L04 Inscritos > Contactos Actuais | 1 (Dec Y) | patient | no | Registration date (`Data Inscrição`) and `Local`. **Hidden for now** (`enabled: false`, 2026-12-08) |
| 5 | Families | P01.01.L06 Famílias > Contactos Actuais | 1 (Dec Y) | family | no | Members per family. **No patient ID**: unit-level aggregate only |
| 6 | Unit indicators | P02.01.R01 | 1 (Dec Y, or an earlier month of the period when Dec is not published yet) | unit | yes | ~200 indicators; two header rows (Num., Den., Valor); compared with the indicator dictionary |
| 7 | Indicators by doctor | P02.01.R03 | 1 (as R01) | doctor | yes | Same, per family doctor |
| 8 | Compliant / non-compliant patients | P02.01.R04 | 1 (Dec Y) | doctor | no | Cumpridores, não cumpridores, total per indicator and doctor. **Hidden for now** (`enabled: false`, 2026-12-08) |
| 9 | Problem list by patient | P04.01.L01 Problemas > Utente | **3 ICPC sets**: A01→H99 (205), K01→S73 (251), S74→Z29 (232) | patient | yes | Target = the 688 codes of the MIM@UF sets. The tutorial shows each set with a copy button; the app checks coverage |
| 10 | Top problems | P04.R06 Top Problemas > UF e Médico | 2 (Dec Y): the whole unit (`Médico Familia = Total`) and the médico orientador's list (`Médico Familia = <orientador>`) (decided 2026-12-14) | unit | no | Another doctor's page is V06 🔴 |
| 11 | New problems by patient | P04.01.L05 Novos Problemas > Utente | **12**: one per month | patient-event | yes | |
| 12 | Episodes by ICPC | P05.R01 Episódios > Sexo e Grupo Etário | 1 (year Y): `Ano = Y`, or `Mês` files (one list or several) that cover at least **6 months** of the year (decided 2026-12-14; 6 months since 2027-01-02, adjustable per project) | doctor | no | Consultations per ICPC code; no patient IDs. Section **Doenças** (with P05.01.L02, since 2026-12-11) |
| 13 | Diabetes risk | P05.01.L02 Risco de Diabetes | 1 file listing the months of Y, **at least 6** | patient | no | The filter lists the months; with 6 or more the rest is information only, with fewer 🟠 missing months (2027-01-02, adjustable per project). Section **Doenças** |
| 14 | Medicines prescribed by patient | P06.01.01.L03 | **one per month** (quarter files, the old pattern, still accepted); the files may **start before the period** (a month of the 12 before it stands in for the same month a year later) and **the period's last 3 months are not required** (the newest months are often not published yet); months after the period's end are refused. Each project can change the three numbers in 01 Projeto › «Definições avançadas», e.g. accept up to 3 months after the end with a warning that can be acknowledged (decided 2026-12-29; replaces «9 of 12 months», 2026-12-14) | patient-event | yes | Prescriber and group N3; also classified with the medication dictionary (§7.5) |
| 15 | Medicines by DCI and doctor | P06.01.R02 | 1 (year Y) | doctor | no | Includes costs (PVP, SNS). **Hidden for now** (`enabled: false`, 2026-12-11) |
| 16 | Lab tests prescribed by patient | P07.01.01.L01 | 1 (year Y), `Area MCDT = ANÁLISES CLÍNICAS` | patient-event | yes | **Hidden for now** (`enabled: false`, 2026-12-11; may come back later) |
| 17 | Lab results by patient | P07.03.01.L01 | **one per analysis** (7): total cholesterol, HDL, triglycerides, LDL, HbA1c, creatinine, albuminuria | patient | yes | Filter `{Exame MCDT} = code:name` identifies the slot; last result of the period only. **Total cholesterol has two lab codes in use** (`650410:COLESTEROL TOTAL`, `651029:Colesterol total, s/l`): both files fill its slot (no V11) and are merged later (decided 2026-12-14) |
| 18 | Biometrics by patient | P10.01.L01 | **one per Tipo Dado** (5): weight, height, systolic BP, diastolic BP, DM desde; **optional** (never a missing extraction): Método, `Carga tabágica em UMA`, `Índice de Barthel` (decided 2026-12-14) | patient | yes | Filter `{Tipo Dado} = …` (e.g. `Altura(Cm)`) identifies the slot; **any month of the period** fills it, the last preferred (decided 2026-12-14) |
| D1 | ICPC-2e v4.4 PT dictionary | SDM / ACSS | bundled | — | — | 726 codes with names, criteria, ICD-10 (§7.5) |
| D2 | Medication dictionary | Diogo | bundled, **user-editable** | — | — | Term → group → disease (§7.5) |
| D3 | Indicator dictionary | `datasets_indicadores` | bundled | — | — | Expected and acceptable ranges for 173 indicators (§7.5) |

Optional reports can be skipped (⚪ dashed) without blocking the gate. Expected volume: about **49 files per project** (P01.01.L01 1 + P01.01.L03 1 + P01.01.L06 1 + P02.01.R01 1 + P02.01.R03 1 + P04.01.L01 3 + P04.01.L05 12 + P04.R06 2 + P05.01.L02 1 + P05.R01 1 + P06.01.01.L03 12 + P07.03.01.L01 7 (or 8: two cholesterol codes) + P10.01.L01 5 + the SClínico PDF; the hidden reports are not counted), up to **30,000 distinct patients**.

#### 6.3.2 Validation (per file and per report)

Each imported file is parsed into **metadata** (report code and title, filter expression, "Páginas" key/values) and **table** (header plus rows), then checked:

**File-level checks**

| ID | Check | Fail → |
|---|---|---|
| V01 | File is a readable `.xls`/`.xlsx`; an archive opens (password given and right, not damaged, empty, over 2 GB or nested more than 3 deep) | 🔴 "Ficheiro ilegível ou não é um export do MIM@UF"; archives: "O arquivo está protegido por palavra-passe…", "A palavra-passe não abre este arquivo.", … |
| V02 | Report code recognised (e.g. `P01.01.L01`); if the title cell is damaged, the report is recognised by title text + header signature | 🔴 unknown report, or 🔴 "este ficheiro é o P01.01.L03, não o P01.01.L01" when dropped on the wrong report |
| V03 | Unit is one of the project units, and only one per file. The unit is read from the **filter** (`Unidade Funcional / Polo Hospitalar` or `Unidade Funcional`), because "Páginas" can show `Total`. In a multi-unit project the file fills the slots of its own unit | 🔴 |
| V04 | Period (`Mês`) inside the project year and matching an expected slot (the indicator reports P02.01.R01/R03 accept any month of the period: decided 2026-12-12) | 🔴 outside year · 🟠 unexpected month |
| V05 | Filter expression and "Páginas" agree (e.g. filter `Mês = 2024-01` but page `Mês: 2024-12`). A page value of `Total` where the filter restricts the field is **not** a conflict | 🟠 "Filtro e páginas indicam meses diferentes" |
| V06 | Required filter/page values present (`Flag Médico Família`: `Total`, `Médico Família` or `C/ Med Fam` are all accepted in every report since 2026-12-14; e.g. `Flag Médico Família = Médico Família` (the 2026 label; `C/ Med Fam` in older exports) or `Total` for P01.01.L01, P07.03.01.L01 and P10.01.L01: `Total` accepted too since 2026-12-12; `Tipo Dado` for P10). A spec may list several accepted values. **Doctor pages** (`Médico Familia`, `Médico de Registo`, `Médico Consulta`, `Médico`): `Total` ✓; an orientador or the project's médico ✓ with a note "só os dados de <médico>"; another doctor 🔴 "exportou a página de outro médico" | 🟠 or 🔴, set per report |
| V07 | Every column of the spec is present, found **by its title, in any order** (decided 2026-12-09: a moved column is not an issue, and columns to drop, such as `Morada`, are dropped by title wherever they are). Known untitled columns (e.g. `Nome`, `ICPC_Descricao`) are found by their offset from the titled column beside them and must be blank there; `Métrica` columns are ignored. A spec can accept other header texts for a column (`aliases`, e.g. `Nº Novos Utentes` for `Nº Novos Ut` in P04.01.L05), and mark a column `optional` when MIM@UF moved it to «Páginas» in the 2026 headers (P01.01.L03 `Médico Familia`/`Motivo Isenção`, P02.01.R03 `Médico Familia`, P06.01.01.L03 `Médico`) or added it (P06 GF N2/N4/N5, P10 `Método Contracetivo`) (decided 2026-12-14) | 🔴 missing required · 🟠 unexpected extra column |
| V08 | Row count > 0 | 🟠 "Relatório vazio" |
| V09 | Row count not at the format's row ceiling (1,048,576 for `.xlsx`-type files, which is what MIM@UF exports turned out to be; 65,536 for legacy `.xls`) | 🔴 "Exportação provavelmente truncada; divida a extração" |
| ~~V10~~ | **Removed at import (Diogo, 2026-12-14).** Rows without a valid 9-digit SNS number (NOP fallback, or no ID) are checked and addressed in **04 Qualidade dos dados** (§6.5); the info card still shows the count ("Sem nº SNS") | — |
| V11 | Same file / same slot imported twice | 🟠 duplicate; the user chooses which to keep |
| V12 | Footer row at the bottom of the table: first cell `Total`, empty middle cells, totals in the last columns (e.g. `Total … 23149 · 67.830`) | Removed automatically (status unchanged); its numbers are discarded. The info card shows "Rodapé removido"; the row is kept in the raw copy |
| V13 | **Metadata complete** (decided 2026-12-09): the report name in the first row (code and title as in the spec; a damaged title found by title text or columns is flagged), every field of «Filtro do relatório» the report needs (the prompt answers, e.g. `Mês`, `ICPC`; the unit may be in the filter or only in Páginas, since V03 confirms it either way: decided 2026-12-12), the «Páginas» section and its fields, and no extra filter field, nor an extra Páginas field with a value other than `Total` (they restrict the data); a doctor field the report allows (`doctor_pages`, e.g. `Médico Familia` in P01.01.L03: decided 2026-12-12) is not extra, and V06 checks it is `Total` or the project's doctor; a field the spec lets take any value (`pages_allowed`, e.g. `Motivo Isenção Tx. Moderadora` in P01.01.L03: decided 2026-12-14) is not extra either. A field that often restricts the data on purpose (`pages_tolerated`, by default `Enfermeiro de Família` in every report) with a value other than `Total` is a 🟠 notice that never blocks (`V13.pages_tolerated`, or `V06.value_tolerated` where the spec asks for `Total`; decided 2026-12-29); usually one nurse follows the doctor's list, so the file is probably complete, and «Continuar mesmo assim» accepts it, the report then counting as done (decided 2027-01-02). Doctors match whether written `NOME: M 00000` or `NOME M:00000`. The expected fields come from the real headers (`metadata:` in each spec); the unit key matches with or without `/ Polo Hospitalar`, and alternatives are allowed (`[Mês, Trimestre]`). The info card says "Metadados: completos" or in how many files they are incomplete | 🟠 one issue per part (name, filter missing/extra, Páginas section/missing/extra) |

**Report-level (set) checks**

| ID | Check | Fail → |
|---|---|---|
| S01 | All required slots filled (12 months, the last month, all Tipo Dado / analyses), or, for month-coverage reports (P06.01.01.L03, P05.01.L02) and yearly ones, all 12 months covered with no overlap (P06.01.01.L03: the last 3 optional, previous-year months standing in; P05.R01 and P05.01.L02: 6 months suffice) | 🟠 list of missing slots or months · 🟠 overlapping months |
| S02 | ICPC coverage (P04.01.L01): union of the ICPC codes in all batch filters covers the target ICPC list | 🟠 list of missing codes · 🟠 codes in more than one batch (overlaps are fine but flagged) |
| S03 | Consistent unit and flags across all files of the report | 🔴 |
| S04 | Column structure identical across all files of the report | 🔴 |
| S05 | The main médico orientador is one of the family doctors in P01.01.L01, looking at the files of every unit (§6.2). No orientador yet → 🟠 asking for one | 🟠 with the closest names; one click makes the exact MIM@UF name the main orientador |

Every issue message answers three questions: **what** is wrong, **where** (file, row/cell or slot), and **how to fix it** (e.g. "Volte ao MIM@UF, P04.01.L05, escolha Mês = 2024-07 e exporte novamente").

#### 6.3.3 Info card

For each report (multi-file reports merged into one card):

- Code, title, source, level (patient/doctor/unit)
- Unit, period covered (e.g. `2024-01 → 2024-12`, with gaps highlighted)
- Filters applied (parsed and readable, e.g. "Flag Médico Família: C/ Med Fam")
- Files: count, names, import date
- Rows: total, per slot; distinct patients; rows using the NOP fallback
- Columns detected (with renamed/blank headers noted)
- Report-specific extras: ICPC codes covered (n / target), Tipo Dado list, doctors found
- Status and an issue summary

The card can be exported as a short text/Markdown summary (useful as methods documentation).

### 6.4 Step 03 — Agregação

Two sub-steps (decided 2026-12-18): **"Construir dataset"** and **"Tipos de consulta"**; "Saídas da lista" stays on hold.

- **Sub-step "Construir dataset"**: one click on **"Construir dataset"**. Runs only when all *required* reports are green or acknowledged orange. It shows the build's progress and can be cancelled; when done, it lists the tables built with a preview of each, the **dataset summary** and the **join diagnostics** (below), and offers **"Exportar para Excel…"**. The tables live in the project database (TECH_SPECS §4.2, §8); the build also writes one workbook, `exports/agregacao.xlsx` (one sheet per table), for inspection; the full export options stay in phase 06 (§6.7). A folded **«Opções de programador ▸»** offers **«Exportar .csv…»** (one UTF-8-with-BOM file per table, in `agregacao_csv/` inside a chosen folder) and **«Exportar .xlsx…»** (the same workbook, saved where chosen), for analysis in R, Python or Stata (Diogo, 2027-01-02). Both follow «Incluir nomes dos utentes». It builds (decided 2026-12-18):
  - **Patient dataset** (`patients`): one row per patient **per project year** (*long* layout: a 2-year project has two rows per patient, with an `ano` column; a 1-year project has one), up to about 800 columns: demographics (`dem_*`; the name stays in the project database and is left out of exports unless the user opts in), family doctor, presence in P01.01.L01, ICPC problems (`icpc_<CODE>` 1/0, **only for codes that at least one patient has in P04.01.L01**, not all 688, and without dates: P04.01.L01 has none), the number of new problems in the period (`novos_n`; their months are in the new-problems event table), diabetes risk, medication (one column per Grupo Farmacoterapêutico N3 holding the distinct medicines prescribed in the period, sorted and joined with "; "), biometrics and lab results (value + date of each slot; when several files give one, the most recent date wins, which also merges the two total-cholesterol codes; stored as exported, phase 04 cleans them), and appointments (count and last date from the SClínico list; counts by standardised type arrive with "Tipos de consulta").
  - **Event tables** (long format): problems, new problems (with the month), prescriptions, MCDTs, biometrics, appointments.
  - **Aggregate tables**: unit indicators and indicators by doctor (with the indicator dictionary's expected/acceptable ranges, each value classified esperado / aceitável / fora), top problems (unit and orientador), families and family sizes (P01.01.L06), patients with each new diagnosis (P04.01.L05), episodes by ICPC (P05.R01). Acute problems by doctor and medicines by doctor are deferred (the latter needs P06.01.R02, hidden).
  - **Data dictionary**: one row per column (table, group, source report, slot, type, description).
- **Without the Lista de consultas** (decided 2027-01-02): the dataset is still built, with every patient, but nothing that needs appointments is produced: no `ev_appointments` («Consultas») table, no `cons_n` / `cons_ultima_data` columns, and later no appointment types, no "patients seen" variant of Table B (§6.7). The page says so before and after the build, and the data dictionary of every export carries a row explaining it. Importing the list later makes the build stale; rebuilding produces them.
- **Sub-step "Tipos de consulta"** (moved here from the old phase 05 "Normalização", decided 2026-12-14): the appointment-type mapping of §6.6.1, so the dataset's appointment counts use the user's categories. A placeholder until the mapping tool is built (decided 2026-12-18).
- **Join diagnostics** (shown in "Construir dataset", written to the issues like the import checks):

  | ID | Check | Fail → |
  |---|---|---|
  | J01 | Patients keyed by the NOP fallback (no valid SNS number) | 🟠 |
  | J02 | Patients in clinical reports but absent from P01.01.L01 | 🟠 |
  | J03 | Duplicate IDs in P01.01.L01 | 🔴 |
  | J04 | NOP keys that could not be resolved to an SNS number | 🟠 |

- **Sub-step "Saídas da lista" (manual review)** (*on hold since 2026-12-11: it needs the January P01.01.L01 extraction, which was dropped; see §12.2*): lists every patient registered in January but not in December (P01.01.L01). The user checks each case in the EHR and sets the reason: *óbito*, *transferência*, *outro* or *por rever*. It shows name, SNS number, family doctor, age and the last clinical activity found in the other reports, to help the search. The decisions are stored in the project and logged in the audit log, and they create `dem_saida_motivo` in the dataset. The sub-step is 🟢 when no case is *por rever*, and 🟠 when the user acknowledges the open cases. The list can be exported (XLSX) for review at the desk.
- The **dataset summary** in "Construir dataset": rows, columns by group, % missing per column group.

### 6.5 Step 3 — Data quality

**Patient identification** (moved here from import check V10, Diogo 2026-12-14): rows of any report, the SClínico list included, whose `Utente` is not a valid 9-digit SNS number: how many fall back to the NOP, how many have no ID at all, by report, and what to do with them (keep with the NOP key, or exclude), logged like any other correction.

For each variable (MVP: **lab results** and **biometrics**):

- **Profile**: n, missing %, min/median/max, a histogram (simple, in Qt), and the count of values outside the plausible range.
- **Rules**: each variable has an ordered list of detection and correction rules (see TECH_SPECS §9). Each rule shows:
  - how many values it flags,
  - the suggested correction with a short explanation (e.g. *"110 → 5,5 % (assumido glicemia média estimada em mg/dL: (110+46,7)/28,7)"*),
  - a confidence level (high / ambiguous).
- **Review table** of flagged values: patient (pseudonymised display optional), original value, suggested value, rule, and an action (accept / reject / edit manually / set missing).
- **Batch actions**: accept all high-confidence suggestions of a rule; ambiguous values always need a per-value or per-group decision.
- **Original values are kept**: the dataset stores `value_raw`, `value_clean` and `correction_id`. Every change goes into an **audit log** (who, when, rule, from → to), which can be exported.
- Rule parameters (ranges, thresholds) can be edited per project, and edits are logged.

MVP variables: total cholesterol, HDL, triglycerides, LDL, HbA1c, creatinine, albuminuria, weight, height, systolic BP, diastolic BP, "DM desde" (year). Derived variables are computed **after** cleaning, from clean values, in phase 05 Cálculos (§6.6).

Step status: 🟢 when no unresolved flags remain (values accepted, corrected or explicitly kept as-is); 🟠 when unresolved flags remain and the user acknowledges them.

### 6.6 Step 5 — Cálculos (decided 2026-12-14; replaces "Normalização")

Clinical variables computed per patient from the **clean** values of phase 04, each a sub-step that shows its inputs, how many patients it could be computed for (and why not for the others: a missing input, a value too old), its distribution, and its version and reference. Results become dataset columns (`calc_*`) and are never typed by hand; inputs stay as they were. Diogo's working scripts (`scripts/ldl.py`, `scripts/gfr_cki.py`, `scripts/score2_algorithm.py`, not yet in the repo) are the starting point.

- **LDL (Friedewald)**: `LDL = CT − HDL − TG/5` (mg/dL) when LDL was not measured and TG < 400 mg/dL; a measured LDL is kept and flagged as measured.
- **SCORE2 / SCORE2-OP** (ESC 2021; SCORE2-OP from age 70; Portugal = moderate-risk region): 10-year cardiovascular risk from age, sex, smoking (ICPC P17 / Carga tabágica em UMA), systolic BP and non-HDL cholesterol; not computed for patients who already have cardiovascular disease, diabetes or CKD (they are high/very high risk by definition), which the sub-step lists.
- **DRC**: eGFR by CKD-EPI 2021 (no race term) from creatinine, age and sex, and albuminuria, giving the KDIGO G and A categories; CKD when eGFR < 60 or A2/A3 (the confirmation over ≥ 3 months needs dated repeated values, a later version).
- **IMC**: from clean weight and height (only when both are dated within 12 months of each other, configurable).

Step status: 🟢 when every calculation ran; the counts of patients without a result are information, not errors.

### 6.6.1 Appointment types (sub-step of 03 Agregação since 2026-12-14)

- The app lists all **distinct raw values** of the appointment type field with their frequencies.
- The user creates **their own target categories** (e.g. "Presencial – Saúde Adulto", "Não presencial", "Domicílio") and assigns raw values to them with multi-select, search, drag & drop, and "suggest by keyword" (e.g. everything containing "DOMIC").
- Unmapped values are listed. The step is 🟢 when every value with ≥1 occurrence is mapped (or explicitly mapped to "Ignorar").
- Mappings are **personal and reusable**: saved in the user's app settings (not inside the project) and applied to the next project. They can be exported and imported as JSON to share with colleagues.
- The tool is generic, so the same component can later normalise other categorical fields.
- In the MVP the data comes from the SClínico appointments PDF (or its CSV fallback) — see §7.1.

### 6.7 Step 5 — Tables & Export

- **Table A — All USF patients**: the full patient dataset, all columns.
- **Table B — Patients of the médico orientador** (the main one set in §6.2, plus the others marked "Incluir na análise de lista"): the same columns, filtered to that doctor's list (family doctor in P01.01.L01). Once the SClínico importer exists, a second variant adds "patients *seen* by this doctor" (from appointments). An option exports Table B for **every** doctor of the unit (one sheet/file each), for coordinators.
- **Aggregate tables**: the `agg_*` tables built in 03 Agregação (indicators, top problems, families, new diagnoses, episodes; §6.4).
- Formats: **XLSX** and **CSV** (default), **Parquet** (optional, for analysts). Options: include raw columns as well as clean ones; include the audit log; **pseudonymise** the SNS number (salted hash) or drop names.
- Data dictionary: a generated sheet/file describing every column (source report, rule, unit), from the `data_dictionary` table built in 03 (§6.4).
- Export summary: files written, sizes, timestamp, app version, rule-set version (for reproducibility).

### 6.8 Phase 2 — Visualization (out of MVP scope)

The project database and the patient dataset are designed so that a Visualization step can be added without changing the ETL: unit indicators vs expected ranges, per-doctor comparisons, problem prevalence, control of chronic conditions (e.g. % HbA1c < 8 %), age/sex pyramids. The library choice (pyqtgraph vs Matplotlib/QtAgg) will be made in Phase 2.

## 7. Supporting features

### 7.1 SClínico importer

- Step 1 lists "Lista de consultas realizadas (SClínico)" as a report.
- The user drops the **PDF** exported from SClínico Administrativo on "Importar tudo". The app reads it locally with tabula (it ships its own Java, so nothing needs installing), using the clean-up from Diogo's working script (TECH_SPECS §10.1): the 11 columns Data, Hora, Tipo de consulta, Nome, Nº utente, Data de nascimento, Local, Meio de realização, Iniciativa, Forma de marcação, Estado.
- Fallback: a CSV with at least Data, Utente and Tipo de consulta, for when the PDF can't be read.
- Built 2026-12-08 (earlier than M4): the report is required, so it now blocks "Rever e continuar" until imported (or acknowledged with warnings).
- Checks (all 🟠): no appointments (V08), appointments without a date or outside the project's periods (V04), the same file twice (V11), months with no appointment or in more than one file (S01).

### 7.2 Update notifier

- **On by default.** At start-up (at most once every 24 h), the app fetches `https://mimufs.com/version.json`. The request carries no identifiers, cookies or usage data, only the app version in the User-Agent.
- If a newer version exists, a non-blocking dialog shows the version, release date and a short changelog (PT-PT), a link to the full changelog on mimufs.com, and buttons: **Descarregar** (opens the download page in the browser), **Lembrar mais tarde**, **Ignorar esta versão**.
- The title bar then shows **Novidades da X.Y.Z** (opens that version's entry on mimufs.com/changelog.html) and **Descarregar atualização** (opens the download page). They stay on later launches, with no new request, until that version is installed or ignored. Installing the new version keeps projects (their own folders), edited dictionaries and settings (the user's data folder) as they are.
- There is no privacy note on the home page and no network badge in the title bar (removed 2026-12-08); the privacy statement lives in Definições › Sobre and on the site.
- Settings: turn off automatic checks entirely; silence notifications for a specific version; "Verificar agora" button.
- If offline, it fails silently (logged locally).

### 7.3 Settings

Doctor name (as in MIM@UF, used for new projects); dictionaries (§7.5); update check on/off; default export format; default rule-set edits; personal mappings (manage/import/export); interface theme (dark / light / follow system); "Sobre" (version, license, privacy statement, links).

### 7.4 Help

- Contextual help on each step.
- A local, bundled "Como funciona" page: no web views, no external links needed to use the app.

### 7.5 Dictionaries

Three reference dictionaries ship with the app (`src/mimufs/core/reference/dictionaries/`, see its README). They are never downloaded by the app; new versions come with app updates.

| Dictionary | Content | Used for | Editable by the user |
|---|---|---|---|
| **Medicamentos** | Term (brand or DCI) → clinical group (e.g. "inibidor de SGLT2") → disease (`diabetes`, `hta`) | Patient columns per group and disease from P06.01.01.L03 (and P06.01.R02); combination products get all their groups | **Yes**: add, edit, delete rows; import/export CSV; "Repor original". Edits live in the user's settings and are reused by every project |
| **ICPC-2 (v4.4 PT)** | 726 codes: names, short names, inclusion/exclusion criteria, notes, ICD-10 | Readable names and descriptions in the app and in exports; derived names for chapter + process codes (e.g. A44) | No (view and search) |
| **Indicadores** | 173 indicators with expected and acceptable ranges | Flagging unit and doctor indicators outside the ranges (P02.*) | No (view); updated by the maintainer |

- **"Gerir dicionários"** screen (from the landing page and Settings): one tab per dictionary, a searchable table, and for medication the edit actions above plus an **"Não classificados"** list: medication names from the current project that match no term, so the user can add them.
- Every project records the dictionary versions it used, so a project can always be reproduced.

## 8. Website (mimufs.com)

Plain HTML + one CSS file, minimal style, hosted on GitHub Pages with the custom domain (DNS on Cloudflare). PT-PT.

- **Início**: one-paragraph pitch, the privacy promise, **download buttons** per OS (the visitor's OS is auto-detected and highlighted), short install notes for unsigned builds (macOS "Abrir mesmo assim", Windows SmartScreen "Executar mesmo assim", Linux `.deb` or `flatpak install --user`).
- **Sobre**: what it does, who made it, license, how to contribute, privacy statement.
- **Changelog**: generated from `CHANGELOG.md` at release time.
- `version.json`: machine-readable latest version, used by the app.

No analytics, cookies or third-party scripts/fonts on the website either.

## 9. Non-functional requirements

| Area | Requirement |
|---|---|
| **Privacy** | No outbound network traffic except the update check (verified by automated test). No telemetry, crash reporting or remote fonts/web views. Logs never contain patient data. |
| **Platforms** | Windows 10/11 x64; macOS 14+ (Apple Silicon **and Intel**; raised from 12+ on 2026-11-24 to use current Qt); Linux x86_64 (`.deb` and Flatpak) **deferred to a later release** (decided 2026-11-25; the first releases ship Windows and macOS only). |
| **No admin rights** | Windows **portable ZIP** that runs from the user folder or a USB drive, plus a per-user installer that needs no admin. |
| **Performance** | Import and validate 100 files in < 60 s; build the dataset (30k × 800) in < 30 s; UI stays responsive (long work runs in background with progress). Target machine: 8 GB RAM, 4-core laptop. |
| **Reliability** | Projects saved after every completed action; crash-safe (no partial writes). |
| **Reproducibility** | Every export records the app version, rule-set version and audit log hash. |
| **Accessibility** | Status is never shown by colour alone (icon + text); keyboard navigable; min. 12 pt text. |
| **Licensing** | GPL-3.0; all dependencies GPL-compatible. |
| **Size** | Installer ≤ 250 MB per platform. |

## 10. Success criteria for the proof of concept

1. On a fresh SPMS-managed Windows PC (no admin), a novice user can download the portable ZIP, run it, create a project and import the P01, P04.01.L05 (12 months) and P10 (all Tipo Dado) reports, with correct green/orange/red feedback for deliberately broken test files.
2. The app builds a patient dataset that matches a hand-built reference dataset for the same files.
3. HbA1c and biometric cleaning suggestions are correct on a synthetic test set, and every change appears in the audit log.
4. A network-blocked test run of the full pipeline passes.
5. mimufs.com serves the downloads, About page and changelog, and the app detects a newer test version.

## 11. Release plan

| Milestone | Content |
|---|---|
| **M0 — Foundations** | Repo restructure, core/GUI split, report spec format, `.xls` reader and metadata parser, synthetic fixtures, CI builds for 3 OSes, website skeleton plus `version.json` |
| **M1 — PoC: Extraction & Import** | Landing page + new-project dialog, dictionaries (medication editable), report checklist, instructions, drop zone, auto-detection, validation V01–V13 / S01–S05, info cards (5–6 reports) |
| **M2 — Aggregation** | All MIM@UF reports in the catalogue, patient dataset, aggregate tables, join diagnostics |
| **M3 — Quality & Calculations** | Rule engine, labs and biometrics rules, review UI, audit log; phase 05 Cálculos (LDL, SCORE2, DRC, IMC) |
| **M4 — Appointment types & Export** | Mapping tool (sub-step of 03), SClínico PDF importer (+ CSV fallback), tables A/B, exports, data dictionary → **v0.1.0 public release** |
| **Phase 2** | Visualization, more variables, more reports |

## 12. Open questions and TODO

### 12.1 Resolved (2026-11-24)

- **P07.03.01.L01**: returns only the **last result** of the period per patient, so the HbA1c resolver has no earlier values to compare against.
- **Deaths vs transfers**: decided by **manual review in the EHR** (sub-step "Saídas da lista", §6.4).
- **Quarters (P06.01.01.L03)**: filter `Trimestre = YYYY-Tn` and page `Trimestre: YYYY-Tn`. In this report the unit appears as `{Unidade Funcional}` in the filter and `Unidade Funcional: Total` in "Páginas".

- **ICPC filter**: MIM@UF accepts a **pasted list** of about 250 codes, so all ICPC-2 codes fit in **3 extractions**. The tutorial shows the 3 code sets with a "Copiar códigos" button each.
- **Paste format**: codes only, separated by `, ` (from the working lists Diogo supplied: 688 unique codes in 3 sets, shipped as `reference/icpc_mimuf_batches.json`).
- **ICPC target list**: **all** ICPC-2 codes, even ones no patient has.
- **Footers**: some exports have them: a `Total` row with totals in the last columns. They are detected and removed (check V12).
- **Two-year projects**: *long* layout, one row per patient per year. (With date periods, 2026-11-28: the long layout still splits by calendar year; how partial years and interruptions show in the dataset is decided in M2.)
- **BI-CSP**: excluded from the MVP.
- **Doctor**: set once at first launch and in Settings, pre-filled in each project; Table B uses it.
- **macOS Intel**: yes, build it.

- **ICPC duplicates**: the repeated `K87` and `P76` in set 2 were a mistake and have been removed (set 2 = 251 codes).

- **Report headers**: real headers for all 17 MIM@UF reports received (`docs/reference/MIMUF_Header_examples.xlsx`); specs generated and checked against them. New reports added: P01.01.L04, P02.01.R04; P06.01.L02 corrected to **P06.01.R02**; P05.R01 is "Episódios > Sexo e Grupo Etário".
- **Landing page and new-project dialog** (Unidade(s), Médico, Médico(s) orientador(es), Descrição): §6.2.
- **Dictionaries** (medication, ICPC-2, indicators): §7.5.

### 12.2 Still open

1. **Doctor pages**: in the header examples, P04.01.L05 (`Médico de Registo`), P05.R01 (`Médico Consulta`), P06.01.R02 (`Médico`) and P07.01.01.L01 (`Médico`) were exported with **one specific doctor** selected. Should these be extracted for the **whole unit** (`Total`) or for the **project's doctor**? Until decided, both are accepted (check V06) and another doctor is an error.
2. **Optional reports**: P01.01.L04, P01.01.L06, P02.01.R04, P04.R06, P05.R01, P05.01.L02 and P06.01.R02 are marked optional. Confirm which should be required.
3. **ICPC codes missing from the MIM@UF sets**: 20 dictionary codes are not in the 3 sets (A07, A20, A96, B26, F17, H79, L26, N72, P05, S28, T11, W17, W21, W70, W72, W73, W75, W95, W96, X10). MIM@UF offers at least A96 (Morte) and B26, so problems with these codes are not extracted today. Add them to the sets (checking each set still fits MIM@UF's paste limit)?
4. **Medication dictionary**: `glyxambi` was listed as biguanida + SGLT2; it contains empagliflozina + linagliptina (no metformin), so it was changed to SGLT2 + DPP-4. Confirm.

5. **"Saídas da lista" without January** (2026-12-11): P01.01.L01 is now extracted for the last month only, so the planned list-exits review (§6.4: on the January list, not on December's) has no input. Options: bring back the January extraction later, find exits another way (e.g. patients with activity in the year but not on the December list), or drop the sub-step.

### 12.3 TODO

- [ ] **ICPC-2 PT licensing**: the app now only needs to ship the **bare codes** (the 3 MIM@UF sets). Descriptions can come from the user's own P04.01.L01 exports (the column after `ICPC`). Still to check: is shipping a list of ICPC-2 codes, with no descriptions, OK under WONCA copyright? Fallback: the user pastes or imports the list on first run.
- [ ] **Indicator dictionary updater**: maintainer-only script that re-scrapes the SDM / contracting PDF (logic from `datasets_indicadores`) and regenerates `indicadores_intervalos.csv` with a diff and a version bump. Never run by the app. Source: https://github.com/diogocarapito/datasets_indicadores/blob/main/datasets/indicadores_intervalos_esperados_aceitaveis.csv
- [ ] **Claude Code implementation step**: Diogo provides (1) the `openpyxl.worksheet._reader` code and the openpyxl version used, (2) the exact names of the 7 analyses (`Exame MCDT`, only `651029:Colesterol total, s/l` is known) and the 5 `Tipo Dado` values (only `Altura(Cm)` and `TAd` are known), and (3) the `tabula.read_pdf(...)` call plus the cleanup of its result (options, column names, removal of repeated page headers). See TECH_SPECS §19.
