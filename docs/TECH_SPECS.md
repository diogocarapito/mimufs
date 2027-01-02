# mimufs — Technical Specification

| | |
|---|---|
| **Companion to** | `PRD.md` v0.1 |
| **Repository** | https://github.com/diogocarapito/mimufs (GPL-3.0) |
| **Status** | Draft v0.1 — MVP / proof of concept |
| **Date** | 2026-11-24 |

---

## 1. Decisions at a glance

| Concern | Choice | Why |
|---|---|---|
| Language | **Python 3.12** | Existing repo, data ecosystem |
| GUI | **PySide6 (Qt 6, Widgets)**, `pyside6-essentials` | Native, mature, no embedded web server or web view, LGPL (GPL-3 compatible), already in the repo |
| Dataframes | **Polars** | Fast, low memory, strict types, good for 30k × 800 wide tables |
| Project store | **DuckDB** (one file per project) | Embedded, columnar, SQL for joins and pivots, single portable file |
| Arrow bridge | **pyarrow** | Required for zero-copy Polars ↔ DuckDB (verified: DuckDB 1.x cannot read Polars frames without it) |
| `.xls` / `.xlsx` reading | **openpyxl** (with Diogo's `openpyxl.worksheet._reader` compatibility patch) | Already proven on real MIM@UF exports; reads `.xlsx` natively. Format is detected from the file's bytes, not its extension (§5.0) |
| `.zip` / `.7z` imports | **pyzipper** (zip incl. WinZip AES and ZipCrypto) + **py7zr** (7z incl. AES and encrypted headers) | Users bundle or encrypt exports; zipfile alone can't read AES zips (§5.0.2) |
| SClínico PDF reading | **tabula-py** (`read_pdf`), running tabula-java on a **bundled Java runtime** | Already proven on the real appointments PDF. Needs Java, which the app ships itself (§16.2) |
| Specs and rules | **YAML** validated by **pydantic v2** | Reports and rules are data, not code |
| XLSX export | **XlsxWriter** (via `polars.DataFrame.write_excel`) | Fast writer for large sheets |
| Charts (Phase 2) | pyqtgraph or Matplotlib (QtAgg); decided in Phase 2 | No QtWebEngine |
| Packaging | **Briefcase** (BeeWare): MSI + portable ZIP (Windows), `.app` in `.dmg` (macOS), `.deb` + Flatpak (Linux) | One tool and one config (`pyproject.toml`) for all OSes; per-user MSI needs no admin; ships a standard Python runtime rather than a self-extracting bootloader (fewer antivirus false positives on SPMS PCs); already used successfully with PySide6 (`pyside6-essentials`, no universal2) |
| CI/CD | **GitHub Actions** (3-OS matrix) | Free for public repos |
| Website | **Plain HTML/CSS** in `site/`, GitHub Pages, Cloudflare DNS | Free, static |
| Tooling | `uv` (env/lock), `ruff` (lint+format), `pytest`, `pytest-qt`, `pytest-socket`, `mypy --strict` (whole package) | Fast, reproducible |

### 1.1 Dependency licences (all GPL-3.0 compatible)

PySide6 (LGPL-3.0), pyzipper (MIT), py7zr (LGPL-2.1+) and its compression/crypto deps (pycryptodomex BSD/public domain, brotli MIT, backports-zstd PSF-2.0, pyppmd/pybcj/inflate64 LGPL-2.1+, multivolumefile LGPL-2.1+, texttable MIT, psutil BSD), Polars (MIT), DuckDB (MIT), pyarrow (Apache-2.0), openpyxl (MIT), tabula-py (MIT) and the tabula-java jar it ships (MIT), PyYAML (MIT), pydantic (MIT), XlsxWriter (BSD-2), platformdirs (MIT), packaging (Apache-2.0/BSD), Tabler Icons (MIT), Inter font (OFL-1.1). Bundled Java runtime: Eclipse Temurin / OpenJDK (GPL-2.0 with Classpath Exception), shipped as a separate program next to the app (aggregation, not linking). Optional fallback reader for legacy BIFF files: xlrd (BSD).

### 1.2 Removed from the current repo

`pyautogui`, `opencv-python`, `Pillow` (unless needed), `Nuitka`, `requests` (stdlib `urllib` is enough for the update check), `Dockerfile`. Before restructuring, tag the current state as **`legacy-autogui`**.

---

## 2. Architecture

```
┌──────────────────────────── mimufs.gui (PySide6) ─────────────────────────────┐
│  MainWindow ─ PhaseNav ─ StepPages (Project, Import, Aggregate, Quality,       │
│  Mapping, Export) ─ Widgets (DropZone, StatusBadge, InfoCard, IssueList,      │
│  PolarsTableModel, RuleReview, MappingBoard) ─ Workers (QThreadPool)          │
└───────────────▲───────────────────────────────────────────────────────────────┘
                │ calls pure functions, receives results + progress callbacks
┌───────────────┴────────────── mimufs.core (no Qt imports) ────────────────────┐
│ specs ─ readers ─ validation ─ ingest ─ aggregate ─ quality ─ mapping ─ export│
│                        │                                                      │
│                    project (DuckDB file + raw/ + logs/)                       │
└───────────────────────────────────────────────────────────────────────────────┘
┌──────────── mimufs.netguard ────────────┐  ┌──────── mimufs.update ─────────┐
│ audit hook: blocks all sockets except   │  │ fetch version.json (urllib),   │
│ the update check                        │  │ compare, notify                │
└─────────────────────────────────────────┘  └────────────────────────────────┘
```

**Rules**

- `mimufs.core` **never imports Qt**. It can be tested headlessly and reused as a library or CLI (`python -m mimufs.core …`), which keeps the original "library" goal of the repo.
- The GUI is a thin layer: it collects user input, calls core functions in worker threads, and renders the results.
- All long operations take a `progress: Callable[[float, str], None]` callback and a cancellation token.

---

## 3. Repository layout

```
mimufs/
├── pyproject.toml                 # project metadata, deps, tool config; version source of truth
├── uv.lock
├── LICENSE                        # GPL-3.0
├── README.md
├── CLAUDE.md                      # instructions for Claude Code
├── docs/ (PRD.md, TECH_SPECS.md, ui/, reference/)
├── CHANGELOG.md                   # Keep a Changelog format, PT-PT entries
├── src/mimufs/
│   ├── __init__.py                # __version__
│   ├── __main__.py                # entry point: installs netguard, starts GUI; --selftest, --version
│   ├── selftest.py                # bundle self-test (specs, DuckDB, Excel, archives, Java+tabula, netguard, Qt)
│   ├── selftest_pdf.py            # tiny dependency-free PDF writer (selftest + fixtures)
│   ├── logging_setup.py           # rotating app log + SNS redaction filter
│   ├── netguard.py
│   ├── update.py
│   ├── settings.py                # platformdirs-based user settings (JSON)
│   ├── core/
│   │   ├── db.py                  # the only DuckDB connect(): extension downloads off (§4.1)
│   │   ├── project.py             # Project create/open/save
│   │   ├── specs/
│   │   │   ├── models.py          # pydantic models for report specs and rules
│   │   │   ├── loader.py
│   │   │   ├── reports/           # one YAML per report — 18 already written (17 MIM@UF + SClínico)
│   │   │   └── rules/             # quality rule sets (labs.yaml, biometrics.yaml)
│   │   ├── readers/
│   │   │   ├── excel.py           # format sniffing + openpyxl (patched) → RawSheet
│   │   │   ├── openpyxl_compat.py # Diogo's openpyxl.worksheet._reader patch, isolated and version-pinned
│   │   │   ├── mimuf_header.py    # metadata block + filter parser
│   │   │   ├── sclinico_pdf.py    # tabula-py read_pdf → appointments table (+ CSV fallback)
│   │   │   ├── tabula_runner.py   # tabula in subprocess mode, no console window, quiet logs
│   │   │   └── java_runtime.py    # points tabula at the bundled JRE
│   │   ├── validation/
│   │   │   ├── checks.py          # V03–V09, V13 file checks
│   │   │   ├── set_checks.py      # S01–S04 report-level checks
│   │   │   └── result.py          # Status, Issue, ValidationResult
│   │   ├── ingest.py              # raw_* and stg_* tables
│   │   ├── aggregate.py           # patient dataset, event & aggregate tables
│   │   ├── quality/
│   │   │   ├── engine.py
│   │   │   ├── hba1c.py           # multi-interpretation resolver
│   │   │   └── derived.py         # phase 05 Cálculos: Friedewald LDL, SCORE2/SCORE2-OP, eGFR + KDIGO, BMI
│   │   ├── mapping.py
│   │   ├── export.py
│   │   ├── dictionaries.py        # load bundled + user dictionaries, matching, versions
│   │   ├── discover.py            # a folder of exports → unit, orientador, médico, period (new project)
│   │   └── reference/             # icpc_mimuf_batches.json + dictionaries/ (medicamentos, ICPC-2, indicadores, manifest, README)
│   └── gui/
│       ├── app.py
│       ├── main_window.py
│       ├── theme/palette.py       # token tables → QPalette + generated QSS
│       ├── fonts/                 # Inter 4.1, JetBrains Mono 2.304 (static TTFs, OFL licences)
│       ├── icons/ (Tabler SVGs, app.png) + iconset.py (recolours SVGs from theme tokens)
│       ├── update_dialog.py
│       ├── strings_pt.py          # all UI strings, keyed (future i18n)
│       ├── steps/ (project.py, extraction.py, aggregate.py, quality.py, mapping.py, export.py)
│       ├── widgets/ (drop_zone.py, status_badge.py, info_card.py, issue_list.py,
│       │            table_model.py, rule_review.py, mapping_board.py, step_nav.py)
│       └── workers.py
├── tests/
│   ├── fixtures/make_fixtures.py  # generates synthetic MIM@UF-style files with openpyxl (no real data, ever)
│   ├── core/ …                    # unit tests per module
│   ├── gui/ …                     # pytest-qt smoke tests
│   └── e2e/test_pipeline_offline.py
├── packaging/
│   ├── brand/                     # the designer's brand kit ("Horizontal bars"), kept as delivered
│   ├── icons/                     # .icns, .ico, PNGs copied from brand/ by make_icons.py
│   ├── constraints.txt            # `uv export` of uv.lock: bundles get the locked versions
│   └── jre/build_jre.sh           # jlink a minimal Temurin runtime per OS/arch
├── scripts/
│   ├── changelog.py               # CHANGELOG.md parser shared by the two scripts below
│   ├── build_site.py              # CHANGELOG.md → site/changelog.html, writes site/version.json (--check)
│   ├── check_bundle.py            # fails if a built bundle contains QtNetwork/WebEngine/TLS parts
│   ├── check_no_data_files.py     # pre-commit + CI: no patient-data file types in git
│   ├── check_specs_against_headers.py  # specs vs docs/reference/MIMUF_Header_examples.xlsx (already written)
│   ├── update_indicadores.py      # TODO: maintainer-only indicator dictionary updater
│   └── release_notes.py           # extracts a version's section from CHANGELOG.md
├── site/                          # GitHub Pages root
│   ├── index.html  sobre.html  changelog.html  version.json
│   ├── style.css  favicon.svg/.ico  apple-touch-icon.png  logo.svg  logo-dark.svg  CNAME
│   │                              (copied from packaging/brand/; no JS frameworks, no external assets)
└── .github/workflows/
    ├── ci.yml
    ├── release.yml
    └── pages.yml
```

---

## 4. Project storage

A project is a folder:

```
ANA_SOUSA_USF_Exemplo_2024/      # default name: doctor (without the number), unit, years
├── ANA_SOUSA_USF_Exemplo_2024.mimufs   # DuckDB database
├── raw/                        # byte-identical copies of imported files, named <sha256[:12]>__<original>.xls
├── exports/
└── logs/                       # app log (no patient data) + audit log exports
```

### 4.1 DuckDB connection

```python
duckdb.connect(
    path,
    config={
        "autoinstall_known_extensions": False,  # never download extensions
        "autoload_known_extensions": False,
        "allow_community_extensions": False,
        "threads": max(2, os.cpu_count() - 1),
    },
)
```

`core/db.py:connect()` is the only place that calls `duckdb.connect` (a test enforces it), and `unsafe_settings()` lets tests and `--selftest` prove the safe settings hold. **DuckDB 2.0**: a connection refuses new work while an `execute()` result is unfinished, so results are always fetched in full (`fetchall()`, or `con.sql(...).pl()` for Polars; the connection itself no longer has `.pl()`).

### 4.2 Schema (core tables)

| Table | Purpose |
|---|---|
| `meta` | key/value project info: schema_version, name, unit (the main one), extra_units (JSON `[{name, analysis}]`, up to 2), doctor (the project's author), orientadores (JSON `[{name, list_analysis}]`, up to 3, the main one first, as in MIM@UF), description, periods (JSON), created_at, app_version (ruleset_version from M3) |
| `files` | file_id, sha256, original_name, raw_path, report_code, imported_at, format, the parsed metadata needed to rebuild the sheet (code_source, title, filter_text, pages JSON, header/header2 JSON, stored columns, removed footer rows), n_rows, max_row, and from validation unit (the project unit the file belongs to) and slot_keys/months (JSON), period, status |
| `issues` | issue_id, report_code, file_id NULL, check_id, severity, message, location, fix_hint, rule (the message template, e.g. `S01.missing_slots`; added 2026-12-12) (re-written by every re-validation of the report). On open, every imported report is re-validated when `meta.checks_digest` differs from the running build's (`project.checks_digest()`: a hash of the app version, the validation/readers/specs sources and the report YAML) or some issue has no rule, so stored issues never lag behind the rules |
| `report_state` | report_code, skipped (optional reports), acknowledged_at + ack_digest + ack_note ("Continuar mesmo assim"; valid only while the report's blocking issues, i.e. all but missing extractions, hash to `ack_digest`) |
| `event_log` | ts, kind (`OK` or a check id), report_code, message: the validation log panel; counts and file names only |
| `raw_<report>` | every source column as VARCHAR + `file_id`, `row_num` (exactly what was read; `drop: true` columns never stored) |
| `stg_<report>` | typed, renamed, normalised rows + `patient_key`, `file_id`, `slot_key` |
| `patients` | wide patient dataset (built in phase 03 Agregação): one row per (`patient_key`, `ano`); columns in §8 |
| `ev_problems`, `ev_new_problems` (with `mes`), `ev_prescriptions`, `ev_mcdt`, `ev_biometrics` (added 2026-12-18), `ev_appointments` (only when the project has a Lista de consultas, 2027-01-02) | long event tables |
| `list_exits` | patient_key, mf_nome, last_activity (date, source report), reason (`obito`/`transferencia`/`outro`/`por_rever`), note, decided_at. One row per patient in P01.01.L01 January but not December; filled by manual review | *On hold since 2026-12-11: P01.01.L01 January is no longer extracted (PRD §12.2).*
| `agg_unit_indicators`, `agg_doctor_indicators` (with the indicator dictionary's ranges and `esperado`/`aceitável`/`fora`), `agg_top_problems` (scope `unidade`/`orientador`), `agg_families` + `agg_family_sizes` (P01.01.L06), `agg_new_problems_by_icpc` (P04.01.L05: utentes with each new diagnosis), `agg_episodes` (P05.R01) | aggregate reports (decided 2026-12-18). *Deferred: `agg_acute_by_doctor`; `agg_meds_by_doctor` (needs P06.01.R02, hidden)* |
| `data_dictionary` | column, table, group, source report, slot, type, description: one row per built column (decided 2026-12-18) |
| `qc_flags` | flag_id, variable, patient_key, value_raw, rule_id, candidates (JSON), suggested, confidence, decision, value_final |
| `audit_log` | ts, actor (`user`/`rule`), action, variable, patient_key, from, to, rule_id, rule_params_hash |
| `mapping_snapshot` | the mapping used for this build (copied from the user's settings, for reproducibility) |
| `dictionary_snapshot` | name, version, sha256 and (for user-edited dictionaries) the full content used for this build |
| `med_classification` | normalised medication name → matched terms → groups/diseases, for this project (feeds `med_grupo_*` / `med_doenca_*` columns and the "Não classificados" list) |

As built in M1: filter and Páginas live as text/JSON in `files` (re-parsed with the same tokenizer) instead of a separate `file_meta` table, so a stored file can be rebuilt as a `RawSheet` and re-validated whenever the project changes (new file, removed file, edited units, orientadores or periods). `Project.report_table(code)` joins every file of a report into one table with `Unidade` and `Ficheiro` columns first (columns matched by title), the input for the later phases. Each thread keeps one connection per project (`Project.connect()`), because opening a DuckDB connection costs ~9 ms and a GUI refresh issues dozens of queries.

Writes happen inside transactions. The project is consistent after every completed action. No separate "save" button is needed; "Guardar cópia como…" exports a copy of the folder.

---

## 5. Reading MIM@UF files

### 5.0 Format detection

The extension is not trusted. `readers/excel.py` reads the first bytes of each file:

| Signature | Real format | Reader |
|---|---|---|
| `50 4B 03 04` (ZIP) | OOXML workbook (`.xlsx`, including MIM@UF files named `.xls`) | **openpyxl** + compat patch |
| `D0 CF 11 E0` (OLE2) | Legacy BIFF `.xls` | **xlrd** fallback (BIFF is not readable by openpyxl) |
| `FF FE` / `FE FF` (UTF-16 BOM), or UTF-8 text, not starting with `<`, with a tab **or** a MIM@UF marker (`Filtro do relatório`, `Páginas:`) in the first 64 KB (the metadata lines hold no tab, and the P04.01.L01 ICPC filter alone is >20 KB in UTF-16: with a tab-only 4 KB sniff those files were refused as V01 until 2026-12-14) | **Tab-separated text** named `.xls` (Excel's "Unicode Text"; a real MIM@UF export seen 2026-12-12: UTF-16 LE, CRLF, quoted cells, metadata lines bare) | the **csv** module (tab, `"` quotes); a cell of only spaces is blank. Format `text`: no row ceiling for V09. Numbers stay in MIM@UF's PT formatting (`8.336`, `7,438`), so staging must parse them by format |
| `<` / `<html` / anything else | HTML or XML saved as `.xls`, binary | Not supported → V01 🔴 "O ficheiro não é um Excel verdadeiro; exporte novamente do MIM@UF" |

The real format is stored in `files.format` and shown in the info card.

### 5.0.2 Archives (.zip, .7z)

`core/archives.py`, called by `Project.import_paths` before the per-file import:

- **Detection by bytes**: `37 7A BC AF 27 1C` → 7z; `50 4B 03 04`/`05 06` → zip, **unless** it contains `[Content_Types].xml` (then it is an OOXML workbook, row above).
- **Encryption**: zip ZipCrypto and WinZip AES (pyzipper), 7z AES with or without encrypted headers (py7zr). The GUI finds encrypted archives in the drop (`encrypted_archives`, folders included) **before** starting the worker, asks for each password in `PasswordDialog` (checked with `check_password`, which decrypts the smallest member; a password that opened an earlier archive of the same drop is tried first), and passes `passwords={archive: pw}` to the worker. Archives inside an archive try their parent's password. Passwords stay in memory only.
- **Extraction**: into a hidden `.a-importar-*` folder **inside the project folder** (never the system temp folder), deleted when the import ends. Members are sanitised (no `..`, absolute paths or drive letters; `__MACOSX`, dot files and `~$` lock files skipped). Refused: more than 2 GB unpacked, archives nested more than 3 deep.
- **Outcomes**: each member is imported like a dropped file and shown as `archive.zip › folder/file.xls`; its byte copy goes to `raw/` (the archive itself is not kept). A refused archive is one V01 outcome: `V01.archive_password`, `…_wrong_password`, `…_corrupt`, `…_empty`, `…_too_big`, `…_nested`.
- Wrong 7z passwords surface as assorted exceptions (`LZMAError`, `TypeError`…), so any failure with a password given is reported as a wrong password.

### 5.0.1 openpyxl compatibility patch

Diogo's working code imports `openpyxl.worksheet._reader` to make openpyxl read MIM@UF exports. Because `_reader` is a **private** module:

- the patch lives alone in `readers/openpyxl_compat.py` with `apply()` (idempotent) and a docstring explaining what MIM@UF quirk it works around;
- `openpyxl` is pinned to an exact version in `pyproject.toml`;
- a unit test loads a fixture that needs the patch: it fails without the patch and passes with it, so an openpyxl upgrade that breaks the patch is caught in CI;
- the patch is applied once, at reader import time, never globally at app start-up.

### 5.1 File anatomy (from the real headers)

All 17 MIM@UF reports are in `docs/reference/MIMUF_Header_examples.xlsx` (one sheet each, no patient rows) and annotated in `docs/reference/mimuf_header_samples.md`. The general shape:

```
r0   P01.01.L01. Inscritos &gt; Utente                    ← code + title, HTML-escaped, free text
r1   (blank)
r2   Filtro do relatório:
r3   (Mês = 2024-01) E ({Unidade Funcional / Polo Hospitalar} = USF Exemplo) [E (…)]
r4   (blank)
r5   Páginas:                                            ← absent in some reports (P05.01.L02)
r6…  Key: Value   or   Key = Value                       ← page-by selectors; may be "Total"
     (blank) (blank)
rH   NOP | Utente | (blank) | Sexo | Idade | …            ← header; 1 or 2 rows; untitled cells exist
rH+1… data
     Total | … | 23149 | 67.830                          ← optional footer (V12)
```

Variations that the parser must handle (all seen in the real headers):

| Variation | Where |
|---|---|
| Title code damaged (`1.01.L03.`) | P01.01.L03 example → identify by title text + header signature |
| Filter clause without parentheses (`Mês = 2000-12`, `Ano = 2000`) | P04.R06, P05.R01, P06.01.R02 |
| Operators `<>` and `>` (as `&lt;&gt;`, `&gt;`) | P02.01.R04, P04.01.L05 |
| Key suffix: `{Tipo Risco} (ID) = -24` | P05.01.L02 |
| List values: `Mês = 2000-11, 2000-10, …`; ICPC `code:DESCRIPTION` lists with commas and parentheses | P05.01.L02, P04.01.L01 |
| Exam value `651029:Colesterol total, s/l` (comma inside the value) | P07.03.01.L01 |
| Páginas with `=` instead of `:` | P06.01.01.L03 |
| Page value containing `:` (`NOME MEDICO: M 00000`) | P04.01.L05, P05.R01, P06.01.R02, P07.01.01.L01 |
| No Páginas section | P05.01.L02 |
| Two header rows (dimensions + month / `Métrica` + metric names) | P02.01.R01, R03, R04 |
| First header cell other than `NOP` (`Local`, `ICPC`, `Medicamento/CNPEM`, `DCI (CNPEM)`, `Exame MCDT`, `Mês`, `Unidade Funcional / Polo Hospitalar`) | many |
| `Métrica` layout columns | P04.01.L05, P04.R06, P05.R01, P06.*, P07.01.01.L01 |
| Unit only in a data column, not in filter/pages | P02.* |
| Header text cut in the file (`…(Custo - SNS`) | P06.01.R02 → prefix match |

### 5.2 Parser algorithm (`readers/mimuf_header.py`)

1. Read the first sheet with **openpyxl** (`load_workbook(fh, read_only=True, data_only=True)` after `openpyxl_compat.apply()`; the file is passed as an open **binary handle** because openpyxl refuses paths ending in `.xls`) into a list of rows (`ws.iter_rows(values_only=True)`), keeping cells as strings/numbers. Cells are never coerced at this stage: typing happens in staging. `html.unescape` every metadata cell.
2. **Title**: regex `^(P\d{2}(?:\.\d{2}){0,2}\.[LR]\d{2})\.\s*(.+)$` → `code`, `title`. If it fails, match the title text against the specs' `title`, then confirm with the header signature (column names at their positions).
3. **Filter**: the first non-blank row after `Filtro do relatório:`, parsed by a small **tokenizer** (not a regex split):
   - split on top-level ` E ` between clauses, tracking parenthesis depth; a clause may or may not be wrapped in `(…)`;
   - each clause → `key op value`, with `op ∈ {=, <>, >=, <=, >, <}`; strip `{}` from keys and keep a suffix such as `(ID)` as part of the key;
   - list values split on `, ` only where the next token starts a new item (ICPC: `,\s*(?=[A-Z]\d{2}:)`; months: `,\s*(?=\d{4}-\d{2})`); otherwise the value is kept whole (e.g. `651029:Colesterol total, s/l`).
4. **Páginas** (optional): rows after `Páginas:` of the form `Key: Value` **or** `Key = Value`, split on the **first** separator only, until a blank row.
   - **Key aliases** normalised before checks: `Unidade Funcional / Polo Hospitalar` and `Unidade Funcional` → `unidade`; `Mês` → `mes`; `Trimestre` → `trimestre`; `Ano` → `ano`.
   - **Effective value** of a field = filter value if present, else page value (unless `Total`), else, for the unit, the distinct values of a `role: unit` column. `Total` in Páginas never conflicts with a filter restriction (P06.01.01.L03: filter `{Unidade Funcional} = USF Exemplo`, page `Unidade Funcional: Total` → unit = `USF Exemplo`).
5. **Header**: the first row with ≥ 2 non-empty cells after the metadata; `header.rows: 2` in the spec takes the next row too (metric names come from row 2). Columns are matched **by title, in any order** (`locate_columns`, 2026-12-09): at the spec position (`at`) when the title is there, else at the first unused cell with that title; an untitled column keeps its offset from the titled column before it (after it when it is first) and must be blank there. `drop: true` columns are dropped by title wherever they are; the report signature (for a damaged title) is "every titled column present". S04 compares each file's set of columns, not their order; untitled cells get their spec `name`; `match: startswith` allows a cut header; `type: ignore` columns (`Métrica`, `Mês` label) are dropped.
6. **Data rows**: everything below the header until the first fully blank row.
   - **Footer removal (V12)**: scanning up from the last row, drop rows whose first cell is `Total` (trimmed, case-insensitive) **and** whose patient-ID columns are empty (for reports without patient IDs: whose dimension columns are empty). Stop at the first normal data row. The footer's numbers are **discarded**. Footer rows stay in `raw/` (byte copy) but not in `raw_<report>`.
   - Columns with `drop: true` (e.g. `Morada`, `Código Postal`, `Telefone` in P01.01.L03) are removed **here**, before anything is stored in the project database.
7. Output: `RawSheet(code, title, filter: list[Clause], pages: dict, header: list[str], rows: pl.DataFrame[str], n_rows, footer_rows, source_sha256, format)`.

Auto-detection of report and slot uses only this parsed metadata, never the file name. **Test**: the parser must read every sheet of `MIMUF_Header_examples.xlsx` and produce the spec's columns (each sheet saved as a separate file in the fixtures).

### 5.3 Patient key

```
patient_key = "SNS:" + utente   if utente matches ^\d{9}$
            = "NOP:" + nop      otherwise (counted on the info card; fixed in 04 Qualidade dos dados)
```

When a patient appears with an SNS number in one report and only a NOP in another, a `nop → sns` crosswalk built from reports that contain both resolves the NOP to the SNS key. Unresolved NOP keys stay separate and appear in the join diagnostics.

---

## 6. Report specifications (YAML)

Each report is described by one file in `src/mimufs/core/specs/reports/` (**18 files already written**: the 17 MIM@UF reports, generated from the real headers and checked against them column by column, plus `SCLINICO.consultas.yaml`). Pydantic validates them on start-up, and CI fails if a spec is invalid or no longer matches `MIMUF_Header_examples.xlsx`.

### 6.1 Schema

```yaml
code: P10.01.L01
source: mimuf                       # mimuf | sclinico_pdf
title: Resultados Biométricos > Utente
group: Biometrias                   # checklist section in the left nav
level: patient                      # patient | patient_event | doctor | unit | family
required: true                      # optional reports can be skipped without blocking the gate
purpose: "…"                        # PT-PT, one line
instructions: ["…", "…"]            # PT-PT; {ano} and {unidade} are filled in; first line = TODO click-path
slots:                              # see 6.2
  kind: values
  key: filter.Tipo Dado
  months: [end]                     # all | [start, end] | [end]: months of the project period
  values: { peso: "(?i)^peso", altura: "(?i)^altura", … }   # slot id → regex on the filter value
pages_expect: { Flag Médico Família: [Médico Família, C/ Med Fam, Total] }   # V06 (🟠 by default); a value or a list of accepted values
filter_expect: {}                                            # e.g. { Area MCDT: ANÁLISES CLÍNICAS }
doctor_pages: []                    # page/filter keys holding a doctor (V06: Total or the project's doctor); allowed by V13 even when metadata doesn't list them (P01.01.L03)
pages_allowed: []                   # Páginas keys that may hold any value (V13 doesn't flag them; P01.01.L03 Motivo Isenção)
pages_tolerated: [Enfermeiro de Família]  # default; a value other than Total: 🟠 notice, never blocking (V13.pages_tolerated / V06.value_tolerated)
doctor_pages_default: total_or_project_doctor
no_pages: false                     # true for P05.01.L02
metadata:                           # V13: what a complete metadata block names (from the real headers)
  filter: [Tipo Dado, Mês, Unidade Funcional / Polo Hospitalar]   # [Mês, Trimestre] = either
  pages: [Mês, Unidade Funcional / Polo Hospitalar, Flag Médico Família]  # [] exactly when no_pages
header:
  rows: 1                           # 2 for P02.*
  columns:
    - { at: 0, header: NOP,    name: NOP,    role: nop, type: str }
    - { at: 1, header: Utente, name: Utente, role: sns, type: str, required: true }
    - { at: 2, header: "",     name: Nome,   type: str, pii: true, export_default: false }
    - …
    - { at: 8, header: Resultado Último Registo, name: Resultado Último Registo, type: str, parse: decimal_pt }
```

Report key `metadata` (required, 2026-12-09; check V13, test: every real header has no gaps). Report keys added in M1 (optional): `short_title` (PT-PT label in the navigation), `doctor_list` (check S05), and `slots.labels` for `values` slots (tile labels such as `PAs`, `HbA1c`).

Column keys: `at` (0-based position), `header` (exact text in the file, `""` = untitled), `name` (canonical), `type` (`str | cat | int | float | date | ignore`), `role` (`sns | nop | doctor | unit | icpc | medication | exam | indicator | prescriber | period`), `required`, `optional` (may be absent: V07 and the header signature skip it; columns MIM@UF moved to Páginas or added in the 2026 headers), `pii`, `drop`, `export_default`, `row2` (metric name lives in header row 2), `match: startswith`, `aliases` (other exact header texts accepted, e.g. `Nº Novos Utentes`; S04 treats them as the same column), `parse: decimal_pt`. Spec-level `enabled: false` hides a report from projects (`active_specs()`) while it is still recognised, so its files are refused with V02 "não é usado nesta versão" (P01.01.L04 and P02.01.R04 since 2026-12-08).

Output mapping to the patient dataset (`to_patients`) is added per spec in M2, following the column-naming rules in §8.

`decimal_pt` accepts `6,5`, `6.5`, `6` and stores the raw text alongside the parsed float, so that "missing decimal" detection can see whether a separator was present.

### 6.2 Slot kinds

**Project period (2026-11-28).** A project has one or more date ranges (`core/period.py`), not a year: e.g. `01/01/2024–30/06/2024` + `01/09/2024–31/12/2024` for an interruption. Slot months are written relative to it: `start` = the month of the first range's start, `end` = the month of the last range's end, `all` = every month the ranges touch (months entirely inside an interruption are not required). Year slots = each calendar year touched; values/ICPC keys carry their month (`2024-12/hba1c`, `2024-12/set2`). V04: a month in the required set fills its slot; outside the whole project span → 🔴; inside the span but not required → 🟠 (`unexpected_month` for anchored kinds, `gap_month` inside an interruption). Instructions use `{inicio}`, `{fim}`, `{periodo}`, `{ano}`, `{unidade}`. Stored as JSON in `meta.periods` (projects that stored `years` open as whole calendar years).

**More than one unit (2026-12-09).** A project has a main unit and up to 2 more (PRD §6.2). Every slot is repeated per unit and its key gets the unit (`2024-07@USF Exemplo`, `slots.qualify`; `SlotDef.unit` says which). A file is placed on a single-unit view of the project (`ProjectCtx.for_unit`) for the unit V03 found, then its keys are qualified; a file with no project unit, or several, fills no slot. Report checks (V11, S01–S04) run once per unit on that unit's files, with the unit prefixed to each issue's location; S05 runs once on the files of every unit.

| kind | Reports | Slot key | S01 completeness |
|---|---|---|---|
| `months` | (Since 2026-12-14 every single-anchor slot, `months`, `values` and `icpc_sets` alike, takes **any month of the period**: the anchor is only the preferred month; V04 `unexpected_month` remains for two-anchor specs only.) P01.01.L01 (`[end]`); P04.01.L05 (`all`); snapshot reports (`[end]`); P02.01.R01/R03 (`[end]` + `any_month: true`: any month the periods touch fills the one slot, since the newest month is sometimes not published yet; decided 2026-12-12); P04.R06 (`[end]` + `scope_page: Médico Familia`: 2 slots per month, `YYYY-MM/unidade` (the page is `Total`) and `YYYY-MM/orientador` (a project doctor); decided 2026-12-14) | `YYYY-MM` from the effective `Mês` (`any_month`: the anchor month; `scope_page`: + the page's scope) | every required month (and scope) |
| `month_coverage` | P06.01.01.L03 (files by `Mês`, or `Trimestre`, the old pattern); P05.01.L02 (one file whose filter lists months) | the set of months each file covers (`YYYY-Tn` → 3 months) | the 12 months covered, no overlap (🟠 on gaps or overlaps); shown by month. `coverage:` (`CoverageRule`, decided 2026-12-29, replaces `min_months`/`previous_year`/`late_months`): `before` (P06: 12) months before the start are accepted, each standing in for the same month a year later (`covered_months()`; the info card and S01 suggest which; one whose month a year on is not in the period: `V04.before_period_unused` 🟠); `optional_last` (P06: 3) last months of the period are optional slots, never missing; `after` (P06: 0) months after the end stand in for the same month a year earlier with `V04.after_period` 🟠 (acknowledgeable; `V04.after_period_unused` when not in the period). Any other month outside: `V04.outside_accepted` 🔴, pointing to the settings. `min_months` (P05.01.L02: 6; 0 = every month; 2027-01-02): once that many of the period's required months are covered, the rest become optional slots and S01 is silent (`spared_months()`); the info card's «Meses» row says "6 de 12 (bastam 6)". `adjustable: true` (P06, P05.01.L02): each project may override the rule in 01 Projeto › Definições avançadas (`ProjectInfo.coverage`, meta `coverage`, only rules that differ from the spec's; `ProjectCtx.coverage_rule(spec)`) |
| `year` | P05.R01, P06.01.R02, P07.01.01.L01, SClínico | `Ano`, or the `Mês` months (decided 2026-12-14) | the year's months covered, like `month_coverage`: one `Ano` file, or `Mês` files together (S01 lists missing months, overlaps). `coverage: {min_months: n}` (only that field; P05.R01: 6, 2027-01-02): `Mês` files covering n months of each year of the period complete that year (no S01, the slot is not «incompleto»); `adjustable: true` puts it in 01 Projeto › Definições avançadas. In phase 03, `agg_episodes` then sums only the months imported (no per-month column yet) |
| `values` | P07.03.01.L01 by `Exame MCDT`; P10.01.L01 by `Tipo Dado` (+ `any_month: true`: any month of the period fills the anchor month's slots, 2026-12-14) | the slot id whose regex matches the filter value | every listed value; two files of one slot with different filter values (e.g. two lab codes of total cholesterol) are not V11 duplicates. `optional: [ids]` (P10: Método, Carga tabágica em UMA, Índice de Barthel): tiles under «Extrações opcionais», never in S01, not counted in `filled/total` (2026-12-14). An unmatched value → 🟠 "Exame/tipo não reconhecido" with a picker to assign it to a slot (remembered in the user's settings) |
| `icpc_sets` | P04.01.L01 | the set whose codes the file's ICPC filter covers | union of filter codes ⊇ the 688 target codes (S02) |

### 6.3 ICPC batch helper

Target list = **every** ICPC-2 code in the bundled reference (components 1 and 7, all chapters), whether or not any patient has it.

- The batches are **data, not computed**: `core/reference/icpc_mimuf_batches.json` ships the 3 working sets Diogo supplied (A01→H99, 205 codes; K01→S73, 251 codes; S74→Z29, 232 codes; **688 codes** in total, no repeats). Each set is copied exactly as listed. The duplicates in the original list (`K87` ×2, `P76` ×5) were a mistake and have been removed; a unit test asserts the 3 sets have no duplicates and no overlap. The separator is normalised to `, ` (the source has two places without the space, `F99,H01` and `R99,S01`).
- Coverage (S02) uses the de-duplicated set of 688 codes. If MIM@UF's code list ever changes, a new JSON ships with an app update. An advanced setting lets the user re-split the list into a different number of batches (fallback algorithm: chapter order, ≤ 250 entries per batch).
- In the P04.01.L01 sub-step, the tutorial shows each batch as a row (range, code count, preview) with a **"Copiar códigos"** button that copies the batch to the clipboard (`QGuiApplication.clipboard()`), ready to paste into the MIM@UF ICPC filter. Paste format: codes only, `, `-separated (`paste_format: code_only`, confirmed).
- On import, the ICPC codes in each file's filter decide which batch (slot) it fills. S02 reports codes from the target list that no file covers, overlaps between files, and codes not in the target list. Codes that are covered but have no rows in the data are fine.

---

## 7. Validation engine

```python
class Status(IntEnum):
    PENDING = 0
    SKIPPED = 1
    VALID = 2
    WARNING = 3
    ERROR = 4


@dataclass(frozen=True)
class Issue:
    check_id: str  # "V05"
    severity: Status  # WARNING | ERROR
    message: str  # PT-PT, user-facing
    location: str | None  # "ficheiro X · linha 3" / "espaço 2024-07"
    fix_hint: str | None  # PT-PT, actionable
    file_id: int | None  # the stored file it belongs to (None: report-level)
    rule: str  # the message template, e.g. "S01.missing_slots"; .missing → MISSING_RULES


@dataclass
class ValidationResult:
    status: Status  # worst severity among issues (or VALID)
    issues: list[Issue]
    info: dict  # data for the info card
```

- File checks (V01–V13) and set checks (S01–S05) are pure functions `(RawSheet | list[RawSheet], ReportSpec, ProjectCtx) -> list[Issue]`, registered in a dict so specs can disable or override severities.
- As built (M1), in `core/validation/`: `slots.py` (expected slots per kind and year; placing a file in its slot(s) from metadata, which is where V04 and the slot part of V06 happen), `checks.py` (V03, V05–V09, V13; V10 removed 2026-12-14: patient IDs are a phase 04 task), `set_checks.py` (V11, S01–S05), `result.py`, `info.py` (the info card). V01/V02 happen at import in `core/project.py`: refused files are never stored, only explained. V12 is not an issue: the footer is removed and shown on the info card.
- Status aggregation: file → slot (worst file in the slot; a quarter partly covered by monthly files is 🟠) → report (worst file and report issue) → step. A report **passes** the gate when it is 🟢, skipped (optional only), 🟠 with only missing-extraction warnings (`MISSING_RULES`: `S01.missing_slots`, `S01.missing_months`, `S02.missing_set`, `S02.missing`; decided 2026-12-12) and notices (`NOTICE_RULES`: `V13.pages_tolerated`, `V06.value_tolerated`; decided 2026-12-29; `Issue.blocks` is false for both) or with its other warnings acknowledged, or pending and optional. Acknowledgement records a hash of the issues it accepted, the blocking ones and the notices (`ReportState.acknowledgeable`, everything but missing extractions; notices got the button on 2027-01-02, though they still never block): when they change, the user confirms again; a change in missing extractions doesn't undo it. Older acknowledgements (of the blocking issues only, or of every issue) still count. Errors can't be acknowledged.
- V09 (truncation): the ceiling depends on the **real** format found by sniffing (§5.0): 1,048,576 rows for OOXML (what openpyxl reads), 65,536 for legacy BIFF. A file at the ceiling is 🔴. If MIM@UF has its own export row limit, it is added to the spec as `max_export_rows` once known.
- Messages and fix hints come from PT-PT templates in **`core/validation/messages.py`** (not `gui/strings_pt.py`: checks live in `core`, which must not import the GUI), with placeholders such as `{period}`, `{expected}`, `{key}`. A test renders every template.
- S05 (PRD §6.2): for specs with `doctor_list: true` (P01.01.L01), the main médico orientador must be one of the doctors in the files; otherwise 🟠 with the closest names (difflib), which the pane offers as one-click "Usar «…»" buttons that replace the main orientador (the others are kept). A project with no orientador (made before 2026-12-09) gets `S05.no_orientador`, offering the first names of the list. Doctor pages (V06) accept any orientador or the project's médico.
- Test fixtures: `tests/fixtures/broken.py` builds one scenario per check (the valid set of a report with one mutation) with the exact `(check_id, severity)` set it must produce; the same expectations are asserted on the pure checks, through project storage, in the UI and in the offline e2e test.

---

## 8. Aggregation (step 2)

1. **Staging**: for each validated report, `raw_*` → `stg_*`. This step casts types, renames columns, attaches `patient_key` and `slot_key`, and de-duplicates rows that appear in more than one file (e.g. ICPC batch overlaps).
2. **Patient spine** (*long* layout): the union of all (`patient_key`, `ano`) pairs in patient-level reports, where `ano` is the project year a file belongs to (from its period). `in_p01` marks whether the patient is in P01.01.L01 for that year. The primary key of `patients` is (`patient_key`, `ano`): a 1-year project has one row per patient, a 2-year project up to two. Column names never carry the year.
3. **Wide pivots** (DuckDB `PIVOT` / Polars `pivot`; decided 2026-12-18):
   - `icpc_<CODE>` (`UInt8` 1/0, active problem in P04.01.L01), **only for codes present in P04.01.L01 for at least one patient** (not all 688 of the MIM@UF sets); no dates, because P04.01.L01 has no date column;
   - `novos_n` (count of new problems in P04.01.L05 in the period); each new problem's month stays in `ev_new_problems.mes` (replaces the `icpcnovo_<CODE>_mes` / compact `novos_problemas` list option);
   - `med_n3_<grupo_slug>`: one column per Grupo Farmacoterapêutico **N3** of P06.01.01.L03; the cell holds the distinct `Medicamento/CNPEM` names prescribed in the period in that group, sorted and joined with `"; "` (replaces "bool or count"). The dictionary-based `med_grupo_*` / `med_doenca_*` columns (§10.2) are a later addition;
   - `bio_<slot>` + `bio_<slot>_data` (P10.01.L01: `peso`, `altura`, `pas`, `pad`, `dm_desde`; optional `metodo`, `uma`, `barthel`) and `mcdt_<slot>` + `mcdt_<slot>_data` (P07.03.01.L01: `colesterol_total`, `hdl`, `trigliceridos`, `ldl`, `hba1c`, `creatinina`, `albuminuria`). When several files give a value for a slot, the most recent date wins (this is how the two total-cholesterol codes merge). Values are stored as the exported text; phase 04 parses and cleans them (replaces `lab_<var>_valor` / `_data`, `bio_<var>_valor` / `_data`);
   - other columns: `dem_*`, `mf_nome` and `in_p01` (P01.01.L01/L03; `dem_nome` is kept in the project DB but dropped from exports unless the user opts in, §11), `risco_*` (P05.01.L02), `cons_n` + `cons_ultima_data` (SClínico list);
   - `cons_<categoria>_n` (from mapped appointments) arrives with the "Tipos de consulta" sub-step, not built yet.
4. **Column naming**: `snake_case`, ASCII only, with a prefix per group (`dem_`, `mf_`, `icpc_`, `bio_`, `med_`, `mcdt_`, `cons_`, `risco_`; `mcdt_` replaces `lab_` for lab results, decided 2026-12-18), plus the single columns `in_p01` and `novos_n`. The generated **data dictionary** (`data_dictionary`: column, table, group, source report, slot, type, description) records each column; units and the rules applied are added as phases 04–05 produce them.
5. **Join diagnostics** are written to `issues` and shown in "Construir dataset" (PRD §6.4): J01 patients keyed by the NOP fallback 🟠, J02 patients in clinical reports but absent from P01.01.L01 🟠, J03 duplicate IDs in P01.01.L01 🔴, J04 NOP keys unresolved to an SNS number 🟠.
6. **List exits**: `list_exits` is built from P01.01.L01 (`inscrito_jan AND NOT inscrito_dez`). `last_activity` is the most recent date found in any event or result table, to help the EHR search. The reasons the user sets become `dem_saida_motivo` in `patients`; each change goes to `audit_log`. Re-building the dataset keeps the existing decisions (matched by `patient_key`).
7. **Event and aggregate tables** (decided 2026-12-18): the `ev_*` and `agg_*` tables of §4.2, and `data_dictionary`.
8. **Output**: every table lives in the project DuckDB; the build also writes one workbook, `exports/agregacao.xlsx` (one sheet per table), for inspection ("Exportar para Excel…" in "Construir dataset"; the GUI shows progress, a cancel button, the tables with a preview, the summary and J01–J04). The export options of phase 06 (§11) are unchanged.
- **As built (M2, 2026-12-18)**: `core/aggregate.py` (`can_build`, `build_dataset`, `last_build`, `table_frame`, `export_xlsx`, `export_csv`). Without a SClínico file (`has_appointments`; the report is `required: false` since 2027-01-02) the build leaves out `ev_appointments` and `cons_*`, records `dataset_skipped = ["appointments"]` (`BuildResult.skipped`), and adds a data-dictionary row (`tabela = ev_appointments`, `NO_APPOINTMENTS_NOTE`) so the exports say why. `export_csv(project, folder=None, include_names=False)` writes `<table>.csv` per table into `folder` (default `exports/agregacao_csv/`): UTF-8 with BOM, comma-separated, `.` decimals, ISO dates, list columns joined with "; "; each file via a temporary name and `os.replace`, other files in the folder untouched (2027-01-02). Each file is read with `Project.load_sheet` + the spec's column binding (not `report_table`), so untitled columns get their canonical names (`Nome`, `ICPC_Descricao`). `build_dataset` does not check the gate itself; the GUI calls `can_build` (every required report `passes`) first. Rows with neither a valid SNS number nor a NOP are left out of the patient tables and counted by `J01.no_id` 🟠. J03 keeps the first row of a duplicated patient. `ano` of a dated row (prescription, result, appointment) is the year of its date when that is a project year, else the file's year (a previous-year stand-in month maps to the nearest project year). Latest value: most recent date, then the later month's file, then the later file; required slots always get their columns, optional ones only when present. De-duplication across files: problems on (key, ano, ICPC), new problems on (key, mes, ICPC), prescriptions and results on content. Appointments are cut to the exact period days; prescriptions are not (stand-in months must survive). N3 names that slug alike share a column; a missing N3 goes to `med_n3_sem_grupo`. Build metadata in `meta` (`dataset_built_at`, `dataset_digest` of the files table → `stale`, `dataset_tables`, `dataset_column_groups`, `dataset_missing_pct`); diagnostics in `issues` under report code `AGG`. The xlsx is written to a temporary file and moved into place; a table over the row limit continues on «Título (2)». Measured: the 30k × 800 wide table builds in ~0.7 s, but writing its sheet takes ~32 s in XlsxWriter (`constant_memory`), with progress every 2,000 rows. Not built yet: `med_classification` / `med_grupo_*`, `dictionary_snapshot`, `list_exits`, `cons_<categoria>_n`. Untested on multi-unit and multi-year projects.

Target: 30k × 800 build in < 30 s on 8 GB RAM. Booleans are stored as `BOOLEAN`/`UInt8`, and memory is checked in CI with a synthetic 30k × 800 fixture.

---

## 9. Data quality engine (step 3)

### 9.1 Rule model

```yaml
variable: mcdt_hba1c
unit: "%"
plausible: [3.5, 20.0]          # anything outside is flagged
typical:   [4.0, 14.0]          # used to score candidate interpretations
rules:
  - id: hba1c_ok
    when: "plausible"
    action: keep
  - id: hba1c_interpretations
    when: "not plausible"
    action: resolve_candidates   # see 9.2
    candidates: [missing_decimal, ifcc_mmol_mol, eag_mg_dl]
  - id: hba1c_out
    when: "no candidate in typical"
    action: suggest_missing      # set to NA (user confirms)
```

Rule sets are versioned (`ruleset_version`). Users can override parameters per project in the UI, and overrides are logged.

### 9.2 HbA1c resolver

For a raw value *v* outside the plausible range, compute each candidate interpretation:

| Candidate | Condition | Converted value |
|---|---|---|
| `missing_decimal` | *v* integer and no decimal separator in raw text, *v*/10 ∈ plausible | *v* / 10 |
| `ifcc_mmol_mol` | 15 ≤ *v* ≤ 200 and project setting "labs may report IFCC" = on | 0.09148 · *v* + 2.152 |
| `eag_mg_dl` | 50 ≤ *v* ≤ 500 | (*v* + 46.7) / 28.7 |

Keep only the candidates whose result falls in the **typical** range.

- **One candidate** → confidence `high` (eligible for batch accept).
- **More than one** → `ambiguous`: the user picks per value or per group. The project can set a **preference order** (e.g. "3-digit values = eAG first"), which turns the first candidate into the suggestion but keeps confidence `ambiguous`.
- **None** → suggest NA.

Examples: `65` → missing_decimal 6.5 · IFCC 8.1 · eAG 3.9 (dropped: atypical). With IFCC off → **6.5, high**. `110` → 11.0 · 12.2 (IFCC) · 5.5 (eAG) → **ambiguous**.

### 9.3 Default rules for other MVP variables (editable)

| Variable | Plausible | Detection → suggestion |
|---|---|---|
| Total cholesterol (mg/dL) | 50–700 | 1.3–18 with a decimal → mmol/L × 38.67 |
| HDL (mg/dL) | 5–200 | 0.1–5.2 → × 38.67 |
| LDL (mg/dL) | 5–500 | 0.1–13 → × 38.67; LDL > TC → flag |
| Triglycerides (mg/dL) | 10–5000 | < 10 with a decimal → mmol/L × 88.57 |
| Creatinine (mg/dL) | 0.2–20 | > 20 → µmol/L ÷ 88.4; integer 2–20 with no separator and *v*/10 typical → missing decimal (ambiguous) |
| Albuminuria ACR (mg/g) | 0–10 000 | Flag only (unit ambiguity mg/mmol × 8.84 offered as a candidate) |
| Weight (kg) | 0.5–350 | > 350 and age < 3 → grams ÷ 1000; adult < 25 → flag |
| Height (cm) | 30–230 | 0.3–2.3 → metres × 100; 300–2300 → mm ÷ 10; weight/height swap detection (weight 120–230 and height 30–150 in adults) |
| Systolic BP (mmHg) | 50–300 | systolic < diastolic → swap pair; systolic − diastolic < 10 → flag |
| Diastolic BP (mmHg) | 20–200 | (see systolic) |
| DM desde (year) | 1900–project year | 2 digits → 19xx/20xx (pivot = project year % 100); < birth year → flag |

Derived after cleaning, in phase **05 Cálculos** (PRD §6.6, decided 2026-12-14; it replaces the old "Normalização", whose appointment-type mapping is now a sub-step of 03 Agregação): Friedewald LDL (TG < 400 mg/dL, when LDL was not measured), SCORE2/SCORE2-OP (ESC 2021, moderate-risk region), eGFR (CKD-EPI 2021, no race term) with KDIGO G/A categories, and BMI (from clean weight/height, only when both are dated within 12 months of each other, configurable). Columns `calc_*`, each with its formula version in the data dictionary.

### 9.4 Decisions and audit

- `qc_flags.decision ∈ {pending, accepted, rejected, edited, set_na}`.
- `patients.<var>_valor` holds the **final** value. `patients.<var>_valor_raw` and `patients.<var>_qc` (flag_id) are kept alongside.
- Every decision appends to `audit_log`. Re-running a rule after a parameter change never overwrites user decisions silently: conflicting decisions are listed for review.

---

## 10. Mapping tool (step 4)

- Input: distinct values of a categorical column (MVP: appointment type from the SClínico appointments, §10.1) with their counts.
- User mapping store: `platformdirs.user_data_dir("mimufs")/mappings/<field>.json`

```json
{ "field": "tipo_consulta", "version": 3, "updated": "2026-11-24T10:00:00",
  "categories": ["Presencial - Saúde Adulto", "Não presencial", "Domicílio", "Ignorar"],
  "map": { "CONSULTA PROGRAMADA ADULTO": "Presencial - Saúde Adulto", "...": "..." },
  "rules": [ { "contains": "DOMIC", "to": "Domicílio" } ] }
```

- Order of application: explicit `map` → keyword `rules` → unmapped.
- At build time the mapping is **snapshotted** into the project (`mapping_snapshot`), so a project can always be reproduced even if the user's mapping changes later.
- Import/export as JSON. Importing merges, with a conflict view.

### 10.1 SClínico appointments (PDF, tabula-py)

- `readers/sclinico_pdf.py` (built 2026-12-08 from Diogo's `main_consultas_sclinico`): `read_pdf` makes his call, `tabula.read_pdf(path, pages="all")`, with `pandas_options={"dtype": str}` added so SNS numbers and dates stay text. `assemble` does his clean-up on plain rows, so it is tested without Java: (1) page tables of 11 columns, or 10 when `Estado` is empty on that page, are named by position; other widths are skipped (tabula takes each page's header row as column names, which drops repeated headers; a header row left in the data is dropped too); (2) rows without a name are dropped; (3) a row with a name but no date is the rest of a wrapped name and is joined to the appointment above (his loop did this by index, which lost the 3rd line of a name and could hit a removed row); (4) names in title case; (5) cut and merged cells repaired: `Meio` "Telefone ou" → "Teleconsulta", "Através do" → "Secretariado"; `Forma de marcação` "Telefone Realizado" / "PresenciaRealizado" / "E-mail Realizado" / "Realizado" → the form + `Estado = Realizado`. Not done here (later phases): the appointment-type dictionary, ages and age bands, the manual appointments CSV.
- Before the first call, `java_runtime.configure()` puts the **bundled** JRE's `bin` first on `PATH` (and sets `JAVA_HOME`), so tabula never uses, or needs, a Java installed on the machine. This matters on SPMS PCs, where users can't install Java. tabula-py runs in **subprocess mode** (the optional JPype extra is not installed): one Java start per PDF is fast enough, and it keeps Java out of the app's process.
- Output contract (replaces the guessed one: the real list has no `nop` or `profissional`): `data` (`pl.Date`), `hora`, `tipo_consulta` (raw text), `nome`, `utente` (SNS, text), `data_nascimento` (`pl.Date`), `local`, `meio_realizacao`, `iniciativa`, `forma_marcacao`, `estado`. Stored in `raw_sclinico_consultas` as text (dates ISO), titles from the spec's `column_labels`. The CSV fallback needs `data`, `utente`, `tipo_consulta` (common header spellings are aliased: `Data Consulta`, `Nº Utente`, `Tipo de Consulta`…); missing optional columns are empty.
- Validation (`core/validation/appointments.py`, all 🟠): V08 no rows; V04 rows without a date, rows outside the project's periods; V11 same file twice; S01 months of the project without appointments, months in more than one file.
- If Java fails to start (e.g. blocked by antivirus), the file is refused with V01 "O leitor de PDF (Java) não arrancou…" and the hint offers the CSV. `--selftest` runs the reader itself on a synthetic 11-column PDF (wrapped name + merged cell).

### 10.2 Dictionaries (`core/dictionaries.py`)

Bundled files in `src/mimufs/core/reference/dictionaries/` (sources, columns and known gaps in its `README.md`; versions and hashes in `dictionaries.json`):

| Dictionary | File | Rows | User-editable |
|---|---|---|---|
| Medicamentos | `medicamentos.csv` (`medicamento, grupo, doenca`) | 75 | yes |
| ICPC-2e v4.4 PT | `icpc2_pt_v4_4.csv` (`cod, componente, nome, nome_curto, incl, excl, crit, cons, nota, icd10`) | 726 | no |
| Indicadores | `indicadores_intervalos.csv` (`id_indicador, nome_indicador, intervalo_aceitavel, intervalo_esperado, min_/max_esperado, min_/max_aceitavel`) | 173 | no |

- **Loading**: bundled files via `importlib.resources`. For an editable dictionary, the **effective** dictionary is the user's copy in `platformdirs.user_data_dir("mimufs")/dictionaries/medicamentos.csv` if it exists, else the bundled one. "Repor original" deletes the user copy. Import/export CSV with the same columns; import validates columns and shows a diff before saving.
- **Medication matching**: normalise both sides (lower-case, strip accents, collapse spaces/punctuation); a term matches if it appears as a whole word in `Medicamento/CNPEM` (P06.01.01.L03) or in `DCI (CNPEM)`/`Medicamento` (P06.01.R02). A name collects **all** matching terms, so combinations get all their groups. Results go to `med_classification`; patient columns `med_grupo_<grupo>` and `med_doenca_<doenca>` (bool: prescribed in the year). Unmatched names are listed for the user ("Não classificados").
- **ICPC names**: `nome_curto` for tables, `nome` for tooltips/exports. Chapter + process codes present in the MIM@UF sets but not in the dictionary (A30, A44, …) get a derived name: chapter letter + the `-NN` process name.
- **Indicators**: joined to P02.* by `id_indicador`; each value is classified `esperado / aceitável / fora` (used by the P02 summaries and later by visualisation).
- **Reproducibility**: building the dataset stores each dictionary's version and hash in `dictionary_snapshot`, and the full content of a user-edited dictionary.
- **No runtime updates**: the app never fetches dictionaries. The indicator updater is a **maintainer script** (TODO, §19) that runs outside the app and ships results with a release.

---

## 11. Export (step 5)

- Tables: `patients` (A), the médico orientador's patients (B: `mf_nome` = the main orientador, plus those marked `list_analysis`; option "todos os médicos" = one sheet per `mf_nome` in XLSX, one file per doctor in CSV/Parquet), aggregates, data dictionary, audit log, export manifest. (Phase 03 already writes `exports/agregacao.xlsx`, one sheet per table, for inspection only: §8.)
- Doctor name matching: exact match first; otherwise accent- and case-insensitive match with token overlap, offered as suggestions (never applied silently).
- XLSX limits: 1,048,576 rows × 16,384 columns. 30k × 800 fits; written with XlsxWriter in `constant_memory` mode.
- **Pseudonymisation option**: `sha256(project_salt + sns)[:16]`. The salt is generated per project and stored in the project only, so the user can re-identify internally. The `Nome` column (`dem_nome`) is dropped by default in exports (opt-in to include).
- **Manifest** (`export_manifest.json`): app version, ruleset version, mapping version, file hashes of all inputs, audit log hash, timestamp.

---

## 12. Privacy and network isolation

### 12.1 Guarantees

1. The **only** outbound connection is `GET https://mimufs.com/version.json`, made by `mimufs.update`.
2. No QtNetwork, QtWebEngine, remote fonts, crash reporters or analytics. QtNetwork plugins are excluded from the bundle.
3. Logs (`logs/app.log`, rotating) hold events and counts only. They never contain patient keys, names or values (enforced by a logging filter plus a test).

### 12.2 Enforcement: `mimufs.netguard`

Installed first thing in `__main__` with `sys.addaudithook`, which cannot be removed once installed:

```python
ALLOWED = {("mimufs.com", 443)}


def _hook(event, args):
    if event == "socket.getaddrinfo":
        host, port = args[0], args[1]
        if not _updater_active.get() or (host, port) not in ALLOWED:
            raise PermissionError(f"mimufs netguard: blocked DNS lookup for {host}")
    elif event == "socket.connect":
        if not _updater_active.get() or args[1][0] not in _resolved_update_ips:
            raise PermissionError("mimufs netguard: blocked connection")
```

- `_updater_active` is a `contextvars.ContextVar` set only inside `update.check()`.
- As built (M0), the hook also vetoes `socket.sendto`, `socket.sendmsg` and `urllib.Request`; loopback and `AF_UNIX` traffic is allowed (it never leaves the machine, and Windows builds `socket.socketpair()` on localhost). Blocked attempts are counted (`netguard.stats()`) and logged as warnings (the title-bar badge that showed them was removed on 2026-12-08).
- Any library that tries to phone home fails loudly in development and silently (logged) in release.
- This only covers Python-level sockets, which is why no Qt networking is used and DuckDB extension downloads are disabled. The **Java subprocess** used by tabula is outside Python, so the hook can't see it. tabula-java makes no network calls, and the OS-level offline test below covers it.

### 12.3 Tests

- `tests/e2e/test_pipeline_offline.py` runs **project → import → aggregate → quality → export** on the synthetic fixtures with `pytest-socket --disable-socket` **and** netguard active. It must pass on all 3 OSes in CI.
- On Linux, the same test also runs inside a network-less namespace (`unshare --net` or `docker run --network none`). That blocks **every** process, including the Java subprocess, so it proves the whole pipeline (PDF included) works with no network at all.
- A static check in CI greps the bundle for `QtNetwork`/`QtWebEngine` libraries and fails if any are found.

### 12.4 Documentation

The Sobre page and the in-app "Sobre" dialog state exactly what the update request contains (URL, method, User-Agent `mimufs/<version>`) and how to switch it off.

---

## 13. Update check (`mimufs.update`)

`site/version.json` (generated at release):

```json
{
  "latest": "0.2.0",
  "released": "2027-01-15",
  "min_supported": "0.1.0",
  "download_url": "https://mimufs.com/#download",
  "changelog_url": "https://mimufs.com/changelog.html",
  "notes_pt": ["Novo relatório P05.01.L02", "Correção na validação de trimestres"]
}
```

Flow:

1. At start-up, if `settings.update_check` is on and the last check was more than 24 h ago, run the check in a worker thread.
2. Use `urllib.request` with a 5 s timeout, the **operating system's certificate store via `truststore`** (always on: SPMS networks probably inspect HTTPS, and their root certificate lives in the Windows store, not in Python's bundled certificates), User-Agent `mimufs/<ver>`, and no other headers.
3. Compare versions with `packaging.version.Version`. If `latest > current` and `latest != settings.ignored_version`, show the dialog (Descarregar / Lembrar mais tarde / Ignorar esta versão).
4. "Descarregar" opens `download_url` in the system browser (`QDesktopServices.openUrl`). There is no in-app downloading. `download_url` and `changelog_url` must start with `https://mimufs.com/` or the GitHub repo, or the document is rejected.
5. The title bar's `UpdateNotice` (`gui/update_dialog.py`) shows **Novidades da X.Y.Z** (`changelog_url#vX.Y.Z`; `build_site.py` gives each release that anchor) and **Descarregar atualização** (`download_url`). The last `version.json` read is kept in `settings.version_doc`, and `update.known_update()` re-evaluates it at every launch with no request, so the button stays until the version is installed (the running version catches up) or ignored. A failed check keeps the previous document.
6. Settings: `update_check: bool` (default `true`), `ignored_version: str | null`, `last_check: iso8601`, `version_doc: object | null`.

---

## 14. GUI design

### 14.1 Structure

Chosen direction: **B v2, console style**. The window is fixed, and the panes inside it scroll independently. There is no page-level scrolling. Reference mockups, screenshots and the theme token table: `docs/ui/` (start with `docs/ui/README.md`).

```
┌ TitleBar: app · doctor · unit · period · [Novidades · ⤓ Descarregar atualização] · theme · settings ┐
├ StepBar: ✓ 01 Projeto ── ⚠ 02 Extração & Importação 7/18 ── 🔒 03 … 06 ─────────────┤
├ Left bar (296px) ───────────────────────┬ Breadcrumb ──────────────────────────────────┤
│ ┌ ⇪ Importar tudo (xls/pdf/csv/zip/7z)┐ │ ContentPane (QScrollArea) │ ValidationPane    │
│ └ [Importar…]                    ┘      │  title · slots ·          │ [Metadados]       │
│                                         │  tutorial, or files with  │  info card        │
│                                         │  issues + open files      │                   │
│ INSCRITOS                               ├───────────────────────────┴───────────────────┤
│   ✓ Inscritos › Utente  2/2             │ LogPanel (collapsed by default, own scroll)   │
│   …                                     ├───────────────────────────────────────────────┤
│   ⚠ Rever e continuar                   │ Footer: ‹ Anterior · Sub-passo n de N · Seguinte ›│
│ 7 ok · 2 aviso · 0 erro · 9 falta       │                                               │
└─────────────────────────────────────────┴───────────────────────────────────────────────┘
```

- **Start**: with no project open, the central area shows `HomePage` (no PhaseNav). Creating or opening a project switches to the layout above. Mockups: `docs/ui/mimufs-ui-v2-home-*.png`, `…-new-project-dark.png`.
- Python's cyclic GC is switched off while the GUI runs and run by a timer in the GUI thread (`workers.MainThreadGC`): otherwise it can run in a worker thread and destroy Qt widgets there, which crashes (seen on Linux CI).
- **As built (M1)**: `gui/home.py`, `new_project.py`, `project_view.py` (PhaseNav as a `QTreeWidget`, breadcrumb, footer, log), `report_page.py` (`ReportPage`, one per report in 02: slot tiles; with no files the tutorial (steps, ICPC helper, expected metadata); with files, each file with its `IssueCard`s under it, the "Extrações em falta" card, report-level issues, "Continuar mesmo assim", and the tutorial folded behind "Como extrair ▸"), `panes.py` (metadata pane, gate, phase 01, locked phases), `table_view.py` (`FileView`: a file opened in place on its report page, its metadata block from `Project.file_header` and its table from `Project.file_table`), `settings_dialog.py`, `dictionaries_dialog.py`, `status.py` (status → icon + colour token + PT-PT label), `widgets.py`. Pages and the validation pane sit in `FitScrollArea`, which sizes content by height-for-width (Qt's `widgetResizable` ignores it and squashes wrapped labels). The metadata pane is hidden on the gate, so the table gets the width; the gate lists files refused by the last import. **As built (M2, 2026-12-18)**: `aggregate_page.py` (`BuildPage`: «Construir dataset» with progress and «Cancelar» in a worker, the tables with a 50-row `FramePreview`, the summary by column group, J01–J04 as `IssueCard`s, «Reconstruir», an amber card when stale, «Exportar para Excel…» with «Incluir nomes dos utentes» off by default and «Mostrar na pasta»; «Opções de programador ▸», folded, with «Exportar .csv…» (folder dialog → `<folder>/agregacao_csv/`) and «Exportar .xlsx…» (save dialog), in the same worker (`BuildPage.ask_path` is the dialog, replaced in tests; 2027-01-02); `TypesPage`: the «Tipos de consulta» placeholder). Left-bar keys `("aggregate", "build" | "types")`; phase 03 unlocks when `can_build` holds and otherwise lists its reasons; 04–06 say they arrive in a later version. The metadata pane is hidden on the 03 pages too. Closing a project cancels a running build or import (`ProjectView.stop()`). Every long job shows the same `widgets.ProgressCard` (label, bar with percentage, optional «Cancelar»; 2026-12-18): reading a folder for a new project (`NewProjectView(loading=folder)`, `discover(progress=, cancel=)` → `DiscoveryCancelled`), importing (`Project.import_paths(cancel=)`, checked before each file; the files stored so far are re-validated as usual) and building or exporting the dataset. Saving phase 01 runs `Project.update_info(progress=)` in a worker: it writes only the fields that changed and, when a unit, doctor, orientador or period did, re-runs every report's checks (`revalidate_all(progress=)`, the card shows the report in course) and returns their codes (2026-12-28).
- **Since 2026-12-08**: one import point, the left bar's "Importar tudo" (no drop zone on report pages or the gate); no status pill in the top bar; the log starts collapsed. `ValidationPane` is a `QTabWidget` with one tab, **Metadados** (info card); on 2026-12-12 **Diagnóstico** (issues now under each file) and **Tabela** went to the middle. A file opens in place with "Ver ficheiro ▸": `FileView` shows the metadata block (`Project.file_header`: title, filter and Páginas lines rebuilt from what was stored, plus the removed footer rows) and a `QTableView` over a read-only `FrameModel`, rows from `Project.file_table(file_id)` (the stored data rows, every value text, column titles from the file's header). The table is read only when the file is opened (first 50 rows; "Mostrar as n linhas" for all), at a fixed height of 12 rows that scrolls inside; column widths come from the first 200 rows, capped at 320 px. Open files are remembered per file while browsing.
- `StepBar` (`gui/stepper.py`, since 2026-12-08; replaced the phase tree): the 6 phases left to right with connectors; each `StepItem` shows icon + number + name + a status label (`Concluído`, `Incompleto · 9/18`, `Com erros`, `Por fazer`, `Bloqueado`) coloured by state, and the current phase is outlined in the accent colour. Clicking a phase reopens its last-visited sub-step (locked phases open as a preview).
- `TitleBar`: after the `mimufs` button (back to the landing page) comes the open project as «doctor · unit · period» (`main_window.project_heading`: the doctor without the professional number, first as on the recent cards, since several doctors of one unit keep look-alike projects; no doctor: «unit · period»). It is an `ElidedLabel`: a long name ends in «…» instead of widening the window; the tooltip has the whole doctor field and the project file. It follows phase 01's saves. On the landing page it reads «Nenhum projeto aberto», in the new-project form «Novo projeto».
- `PhaseNav` (left bar): a flat `QTreeWidget` holding every phase's rows; only the current phase's are visible. Phase 02 shows group headers (non-selectable) and the reports (keys `("report", code)`) with status icon and `filled/slots`. It ends with the gate and has, above the reports, a compact `DropZone` ("Importar tudo", imports with no target report) and below them the counts line. The left bar has no project header and no phase title (removed 2027-01-02: the title bar names the project, the step bar and the breadcrumb the phase), so phase 02 starts with «Importar tudo» and the other phases with their first sub-step; the same holds for `NewProjectView`.
- Each phase defines an ordered list of sub-steps, which drives the footer *Anterior / Seguinte* buttons and the "Sub-passo n de N" counter. The last sub-step of each phase is a **gate** ("Rever e continuar") that unlocks the next phase.
- Splitters (`QSplitter`) between nav/content, content/validation and content/log, with sizes persisted in settings.
- Style: **Fusion** style plus QSS generated from a **token palette with two themes** (`dark`, `light`; same token names as the mockup: `bg, chrome, panel, panel2, border, line, text, strong, muted, accent, ok, warn, err, pend`). A theme toggle in the title bar is persisted in settings, with "seguir o sistema" as the default. Inter and JetBrains Mono are bundled in `gui/fonts/` (static TTFs + OFL licences, loaded at start-up; never downloaded); icons are Tabler, recoloured from the theme tokens.
- Status is never shown by colour alone: the badges combine icon, colour and label.

### 14.2 Key widgets

| Widget | Notes |
|---|---|
| `DropZone` | Accepts files and folders; emits paths; shows per-file progress; global and per-report modes |
| `StatusBadge` | 🟢/🟠/🔴/⚪ with tooltip summary |
| `ReportChecklist` | `QTreeView` grouped by `group`; shows slot progress (`9/12`) |
| `SlotGrid` | Grid of slot chips (months, quarters, values, batches), each clickable → issues |
| `InfoCard` | Read-only card from `ValidationResult.info`; "Copiar resumo" |
| `IssueList` | Severity-sorted, each with message, location and fix hint |
| `PolarsTableModel` | `QAbstractTableModel` over a Polars frame; fetches rows lazily in chunks of 1,000; column groups collapsible |
| `RuleReview` | Flag table with candidate values and actions; batch-accept per rule |
| `MappingBoard` | Left: raw values (search, multi-select); right: target categories (drop targets); keyword rule builder |
| `HomePage` | Landing page: recent projects (from settings; the X opens `RemoveProjectDialog`, which can move the files to the trash with `QFile.moveToTrash`, see `core.project.project_files`), "+ Novo projeto", "Abrir projeto…", dictionaries card, privacy note. Shown when no project is open; the `mimufs` title returns to it |
| `NewProjectView` (+ `NewProjectPage`) | Since 2026-12-09 no dialog: the project screen's frame (step bar with 01 current and 02–06 locked, left bar, breadcrumb, footer Cancelar / Criar projeto ›) around a `FitScrollArea` with the form: Unidade* (`MemberList`: main unit + up to 2 more, each with "Incluir na análise"), Médico* (pre-filled from settings), Médico orientador* (`MemberList`: up to 3, "Incluir na análise de lista" on the 2nd and 3rd), Descrição (`QPlainTextEdit`), Ano (`QComboBox`: previous year default, 2-year option), Pasta (`QLineEdit` + `QFileDialog`). Inline validation; on accept → `core.project.create()` in a worker → open the project at phase 02, first sub-step. Since 2026-12-14 "+ Novo projeto" first opens `StartDialog` (two `StartOption` cards): **Começar do zero** → `mode="scratch"` (only Unidade, Período, Pasta) → the first report's tutorial; **Abrir pasta com extrações** → `QFileDialog` → `core.discover.discover()` in a worker (headers only; archives and PDFs counted, opened at import) → `mode="folder"`: every field pre-filled, a "Encontrado nos ficheiros" note under each, a summary card; on create the folder goes to `ProjectView.import_paths(…, then=("gate",))` |
| `DictionaryManager` | Tabs per dictionary; `PolarsTableModel` + search; medication tab editable (add/edit/delete, import/export CSV, "Repor original", "Não classificados") |

### 14.3 Threading

`QThreadPool` + `QRunnable` workers with signals (`progress`, `finished(result)`, `failed(exc)`). Workers only call `mimufs.core`. The UI disables navigation during writes. DuckDB connections are per thread (the main connection is not shared across threads).

### 14.4 Strings

All UI text lives in `gui/strings_pt.py` (keyed constants). Report instructions live in the report YAML. PT-PT only for now, but this structure lets Qt Linguist or another catalogue be added later without touching widgets.

---

## 15. Testing

| Layer | Tooling | Content |
|---|---|---|
| Fixtures | `tests/fixtures/make_fixtures.py` (openpyxl writer; synthetic SClínico-style PDF via a small generator) | Synthetic MIM@UF files for every report spec, saved as **OOXML with an `.xls` extension** (like the real exports) and as `.xlsx`: valid, wrong month, wrong unit, missing column, blank-header variants, filter/page mismatch, footer variants, duplicate file, ICPC batches with gaps, plus one legacy BIFF, one UTF-16 tab-separated text export named `.xls`, and one non-Excel file renamed `.xls` (V01). **No real patient data in the repo, ever** (a pre-commit hook blocks `.xls` outside `tests/fixtures/generated/`, which is git-ignored) |
| Unit | pytest | Header parser, filter tokenizer, slot keying, every check V/S/J, HbA1c resolver (table-driven), unit conversions, mapping application |
| Golden | pytest | Fixture set → expected `patients` parquet (hash compare) |
| GUI smoke | pytest-qt (+ Xvfb on Linux) | Open app, create project, drop files, see statuses |
| Offline e2e | pytest-socket + netguard | Full pipeline with sockets blocked |
| Performance | pytest-benchmark (nightly) | 30k × 800 build time and memory |

**Fixture generator as built (M0).** Each MIM@UF fixture reuses the real metadata block and header of its report from `MIMUF_Header_examples.xlsx`, substitutes year, period (`Mês`, `Trimestre = YYYY-Tn`, month lists), unit, doctor and slot value, and appends seeded rows from **one shared synthetic population** (SNS numbers `9xxxxxxxx`, names `Utente 0001`, doctors `MEDICO SINTETICO …`), so the files join like a real project. It writes one valid file per slot of all 17 reports (44 files; the 2 of hidden reports have kind `hidden`), variants (`.xlsx`, legacy BIFF via `xlwt` (dev dependency), UTF-16 tab-separated text named `.xls`, HTML renamed `.xls`, damaged title, `Total` footer), a SClínico PDF in the real 11-column layout (with wrapped names and merged "Telefone Realizado" cells, at least one appointment per month) and the CSV fallback, plus `manifest.json`. `generate()` runs as a session pytest fixture. Slot values not yet confirmed by Diogo (`Exame MCDT`, `Tipo Dado`) are placeholders shaped like the real ones. The broken variants for the V/S checks are added in M1.

---

## 16. Packaging and distribution

### 16.1 Artefacts (stable names → stable download links)

**Linux is deferred** (decided 2026-11-25): the first releases ship Windows and macOS only. The Linux matrix entry in `release.yml` is commented out and its steps are kept; see §19.

Briefcase names files `<app>-<version>…`; CI renames them to the stable names below before uploading.

| OS | Artefact | Briefcase command | Notes |
|---|---|---|---|
| Windows x64 | `mimufs-windows-x64-portable.zip` | `briefcase package windows -p zip --adhoc-sign` | Unzip and run `mimufs.exe`. No admin; works from the user folder or USB. The main option for SPMS PCs |
| Windows x64 | `mimufs-windows-x64.msi` | `briefcase package windows -p msi --adhoc-sign` | `system_installer = false` → **per-user install, no admin**. Needs WiX + .NET Framework 3.5 on the build runner |
| macOS arm64 | `mimufs-macos-arm64.dmg` | `briefcase package macOS --adhoc-sign` | Unsigned; site explains *Definições › Privacidade e Segurança › Abrir mesmo assim*. Built on an Apple Silicon runner, `universal_build = false` |
| macOS x86_64 | `mimufs-macos-x64.dmg` | same, on an Intel runner | Intel Macs (confirmed). Built on a GitHub-hosted Intel macOS runner (check the current label, e.g. `macos-15-intel`) |
| Linux x86_64 *(deferred)* | `mimufs-linux-x86_64.deb` | `briefcase package linux system` | Ubuntu/Debian. Briefcase can target other distros (e.g. `.rpm`) through its Docker builds if there is demand |
| Linux x86_64 *(deferred)* | `mimufs-linux-x86_64.flatpak` | `briefcase package linux flatpak` | Any distro; `flatpak install --user` needs no admin |

AppImage is **not** shipped: Briefcase supports it only on a best-effort basis, and `.deb` + Flatpak cover Linux users more reliably.

Link pattern: `https://github.com/diogocarapito/mimufs/releases/latest/download/<artefact>`.

### 16.2 Briefcase notes

- Configuration lives in `[tool.briefcase]` in `pyproject.toml`: app name `mimufs`, `formal_name = "mimufs"`, bundle id `com.mimufs` (app id `com.mimufs.mimufs`), `sources = ["src/mimufs"]`, `icon = "packaging/icons/mimufs"`. Briefcase ≥ 0.4 reads version, description, licence and **`[project].dependencies`** (with **`pyside6-essentials`**, not `pyside6`) from the PEP 621 table, so there is no separate `requires` list. Briefcase installs with pip, not uv, so `requirement_installer_args` passes `--constraint packaging/constraints.txt` (`uv export` of `uv.lock`; a test keeps them equal) and bundles get exactly the locked versions.
- **Icons and logo** ("Horizontal bars" since 0.0.4, after "Rising bars" in 0.0.3; orange `#EE6A1F`): the designer's kit lives in `packaging/brand/` and its files are used as delivered, because the macOS icon has Big Sur padding and a shadow and the 16–32 px sizes use a simplified 3-bar mark. `packaging/icons/make_icons.py` copies the `.icns`, `.ico` and Linux PNG sizes into `packaging/icons/`, the 256 px PNG to `gui/icons/app.png` (window icon) and the padded macOS 1024 px PNG to `gui/icons/app-macos.png` (on macOS `setWindowIcon` also replaces the Dock icon, so it must keep Apple's icon grid or it looks bigger than other apps), and the favicons and horizontal logos (dark and white text) to `site/`; `--check` (run by a test) fails when a copy is out of date. The kit's Outfit font and colour tokens are not used by the app yet.
- Data files (`core/specs` YAML, `core/reference`, theme, fonts, icons) live inside `src/mimufs/` so Briefcase copies them with the sources. They are read through `importlib.resources`, never through paths relative to the working directory.
- **Trimming** (as built: 65 glob patterns, tested on miniature bundles laid out like each OS in `tests/test_packaging.py`; pyarrow's S3/GCS/Azure/HDFS filesystem modules and CPython's `test`/`tkinter`/`idlelib`/`ensurepip` go too): Briefcase `cleanup_paths` removes what mimufs never uses from the bundle: `QtNetwork`, `QtQml`, `QtQuick*`, `Qt3D*`, `QtMultimedia*`, `QtWebEngine*` (if present), their plugins, translations not needed, `tkinter`, tests folders of dependencies. Kept: `platforms`, `styles`, `imageformats/qsvg`, `iconengines/qsvgicon`. A CI check fails the build if any `QtNetwork`/`QtWebEngine` library is still in the bundle (§12.3).
- **macOS**: `universal_build = false`; one build per architecture (arm64, x86_64). `min_os_version = "14.0"` (PRD §9): PySide6 6.12 wheels need macOS 14 Sonoma (6.10–6.11 need 13, 6.9 was the last for 12). Diogo chose current Qt over macOS 12–13 support (2026-11-24); a future PySide6 that raises the minimum again needs the PRD updated first. Ad-hoc signing only (`--adhoc-sign`) until there is an Apple Developer account. `std-nslog` routes stdout to the unified log; `--selftest-out FILE` gives CI a report regardless.
- **Linux**: `.deb` runtime dependencies are the Qt 6 X11/EGL libraries (`system_runtime_requires`); Flatpak uses the KDE runtime (`org.kde.Platform` 6.9; check it is still on Flathub before each release).
- **Windows**: ad-hoc (no) signing; `version_triple` derived from the SemVer version; `system_installer = false`.
- Size budget: ≤ 250 MB compressed. **Measured in M0 (macOS arm64, PySide6 6.12)**: 528 MB unpacked, **172.5 MB DMG**. The bulk: Polars runtime 149 MB, pyarrow 90 MB, Python framework ~50 MB, PySide6 57 MB (352 MB before trimming), DuckDB 49 MB, the JRE 43 MB, pandas 27 MB (pulled in by tabula-py).
- **Java runtime**: `packaging/jre/build_jre.sh` uses `jlink` on Eclipse Temurin (LTS, e.g. 21) with only the modules tabula-java needs (start from `java.base,java.desktop,java.xml,java.logging`; confirm with `jdeps` on the tabula jar), plus `--strip-debug --no-header-files --no-man-pages --compress`. Expected size is about 40–50 MB per platform. It is built **per OS and architecture** in the CI matrix and written to `src/mimufs/_runtime/jre/` (git-ignored) **before** `briefcase create`, so Briefcase bundles it like any other source file. `java_runtime.configure()` finds it with `importlib.resources`. On macOS, Briefcase's ad-hoc signing covers the JRE's binaries too; check in M0 that Gatekeeper accepts them after "Abrir mesmo assim".
- **Development**: `briefcase dev` runs the app from source; `briefcase run` runs the built bundle locally. Both are used in the M0 smoke test.

### 16.3 CI workflows

- **`ci.yml`** (push/PR): ruff → `mypy --strict` (whole package) → data-file check → `build_site.py --check` → pytest (unit, golden, GUI smoke with `QT_QPA_PLATFORM=offscreen`, offline e2e) on Ubuntu 24.04, Windows and macOS with Temurin 21; plus the offline e2e inside `unshare --net` on Linux (§12.3).
- **`release.yml`** (tag `v*`):
  0. Check: the tag is on `main`, equals `[project].version`, has a dated `CHANGELOG.md` section, and `site/` is already generated for it (`build_site.py --check`). **Release flow**: bump the version, date the CHANGELOG section, run `scripts/build_site.py`, merge to `main`, tag.
  1. Build matrix (Windows x64, macOS arm64, macOS x86_64 on `macos-15-intel`, Linux x86_64): build the jlinked JRE → `briefcase create` → `briefcase build` → `scripts/check_bundle.py` (no QtNetwork/WebEngine/TLS) → run the built app with `--selftest` (specs, DuckDB safe config, Excel parser, encrypted .zip/.7z, bundled Java + tabula, netguard, Qt window; Linux: from the installed `.deb`, and the Flatpak via `flatpak run`) → `briefcase package` (zip + msi / dmg / deb + flatpak) → rename to stable artefact names.
  2. Create a GitHub Release with notes from `scripts/release_notes.py`, and upload the artefacts with stable names.
  3. Deploy the site by calling `pages.yml`. No bot commits to `main`: the tag commit already holds the generated site.
- **`pages.yml`** (called by `release.yml`, or run by hand for text-only changes): `actions/upload-pages-artifact` (path `site/`) → `actions/deploy-pages`. It does **not** deploy on every push to `main`, so `version.json` never announces a version whose downloads don't exist yet.

### 16.4 Versioning

SemVer. `pyproject.toml` is the single source. `__version__` is read via `importlib.metadata.version("mimufs")`, which works in the bundle because Briefcase installs the app's own metadata (`dist-info`) — **checked in M0** (the macOS bundle reports 0.0.1), so no `__about__.py` fallback is needed. M0 test builds are `0.0.x`; `0.1.0` is the first public release. `CHANGELOG.md` follows Keep a Changelog with PT-PT entries; the first bullet lines become `notes_pt` in `version.json`.

---

## 17. Website and DNS

### 17.1 Site

`site/index.html`, `sobre.html`, `changelog.html`, `style.css`, `version.json`, `CNAME` (`mimufs.com`), plus the favicons and the logo (`logo.svg`, and `logo-dark.svg` for dark mode via `<picture>`) copied from `packaging/brand/` (§16.2). Hand-written HTML. The only JavaScript is an inline snippet of a few lines that highlights the visitor's OS download button. No external fonts, scripts or analytics.

### 17.2 Cloudflare DNS for GitHub Pages

| Type | Name | Content | Proxy |
|---|---|---|---|
| A | `@` | 185.199.108.153 | DNS only |
| A | `@` | 185.199.109.153 | DNS only |
| A | `@` | 185.199.110.153 | DNS only |
| A | `@` | 185.199.111.153 | DNS only |
| AAAA | `@` | 2606:50c0:8000::153 … 2606:50c0:8003::153 (4 records) | DNS only |
| CNAME | `www` | `diogocarapito.github.io` | DNS only |

Then:

1. In the repo, go to *Settings › Pages*, set Source = GitHub Actions and the custom domain to `mimufs.com`, wait for the certificate, then tick **Enforce HTTPS**.
2. **Verify the domain** in your GitHub account settings (*Pages › Verified domains*, TXT record) to prevent takeover.
3. Keep Cloudflare on "DNS only" (grey cloud). Proxying can interfere with GitHub's certificate issuance. If you want to proxy later, use SSL mode **Full (strict)**.

---

## 18. Implementation plan (maps to PRD §11)

| Milestone | Engineering tasks | Done when |
|---|---|---|
| **M0** | Tag `legacy-autogui`; new layout and `pyproject`; netguard + update module; openpyxl reader (with compat patch) + format sniffing + header/filter parser; jlinked JRE + tabula smoke test on all 3 OSes; spec models + 3 sample specs; fixture generator; CI matrix; Briefcase bundles (zip, msi, dmg ×2, deb, flatpak) with `--selftest`; site skeleton + DNS + `version.json` | A bundle downloaded from mimufs.com launches on all 3 OSes and detects a newer test version. *Scoped to Windows + macOS on 2026-11-25 (Linux deferred, §19)* |
| **M1 (PoC)** | HomePage + new project (a dialog until 2026-12-09, now `NewProjectView`; Unidade, Médico, Descrição) → opens phase 02 (Extração & Importação; split into 02 Extração and 03 Importação on 2026-12-09, merged back on 2026-12-12); dictionaries loaded (medication editable in DictionaryManager); parser passes on every sheet of `MIMUF_Header_examples.xlsx`; PhaseNav with sub-steps + footer navigation + "Rever e continuar" gate; SlotGrid + DropZone + InfoCard + IssueList + LogPanel; dark/light themes; ICPC copy helper; checks V01–V12, S01–S04; specs for P01.01.L01, P04.01.L01, P04.01.L05, P06.01.01.L03, P10.01.L01, P07.03.01.L01 | Deliberately broken fixtures produce the right 🟢/🟠/🔴 and messages in the UI. *Built 2026-11-25: all 17 MIM@UF reports import and validate (not only the 6 listed), plus check S05 (project doctor); the SClínico importer stays for M4.* |
| **M2** | Remaining specs; staging; patient spine; pivots; aggregates; join diagnostics; data dictionary | Golden dataset test passes; 30k × 800 < 30 s. *In progress 2026-12-18: tables and columns decided (§4.2, §8); `agg_acute_by_doctor` / `agg_meds_by_doctor` deferred.* |
| **M3** | Rule engine; HbA1c resolver; labs + biometrics rules; RuleReview UI; audit log | Synthetic dirty-value suite passes; audit log complete |
| **M4** | Mapping store + MappingBoard; SClínico PDF reader (tabula, ported from Diogo's script) + CSV fallback; exports + pseudonymisation + manifest; settings; help | **v0.1.0** released via the pipeline |

---

## 19. Open technical questions and TODO

**Resolved 2026-11-24:** P07.03.01.L01 returns the last result only; quarters come from `Trimestre = YYYY-Tn`; deaths vs transfers are decided by manual review (§8, item 6); unit/"Total" handling is in §5.2; the ICPC filter accepts pasted lists (3 batches, §6.3); the target is all ICPC-2 codes; footers exist (`Total` row, confirmed format) and are removed (§5.2, V12); two-year projects use the long layout (§8); BI-CSP is excluded; the doctor name is set in Settings and per project; macOS Intel builds are in scope.

Open product questions are in PRD §12.2 (doctor pages, optional reports, 20 ICPC codes, glyxambi). Technical inputs are on the TODO lists below.

Also settled: the duplicate ICPC codes in set 2 were a mistake and have been removed (§6.3); footer numbers are discarded (no row-count check); HTTPS inspection on SPMS networks is assumed, so the update check always uses the OS certificate store (§13). If the check still fails behind a proxy, it fails silently and the user can download from the website.

**TODO**
- [ ] ICPC licensing: the app now ships the full ICPC-2 PT dictionary (names, criteria, notes) as Diogo asked; confirm redistribution is OK under WONCA/ACSS terms, or fall back to codes only + names from the user's exports.
- [ ] **Indicator dictionary updater** (`scripts/update_indicadores.py`, maintainer-only): port the scraping/PDF extraction from `github.com/diogocarapito/datasets_indicadores` (`scripts/extracao_indicadores_intervalos.py`, `sdm_crawler_scrapper.py`) to regenerate `indicadores_intervalos.csv`, print a diff, bump the version in `dictionaries.json`. Source file: https://github.com/diogocarapito/datasets_indicadores/blob/main/datasets/indicadores_intervalos_esperados_aceitaveis.csv
- [ ] Decide on the 20 ICPC codes not in the MIM@UF sets (PRD §12.2 item 3) and the doctor-page question (item 1).
- [ ] Confirm the real format of MIM@UF exports: openpyxl only reads OOXML, so if it opens them, they are `.xlsx` files with an `.xls` name. The sniffing in §5.0 handles both cases either way.
- [ ] **Linux release (deferred 2026-11-25)**: re-enable the `linux-x86_64` entry in `release.yml`. State when paused: the `.deb` builds, installs and passes `--selftest` on Ubuntu 24.04 (after installing `system_runtime_requires` from pyproject); the Flatpak builds and packages, the install step now uses `--reinstall` (untested), and the KDE runtime 6.9 is end-of-life on Flathub: move `flatpak_runtime_version` to a supported branch. Restore the Linux download card and install notes on the site, the two Linux lines in `scripts/release_notes.py` and `tests/test_site.py`.
- [ ] `author_email` for `[tool.briefcase]` (the `.deb` Maintainer field); left unset on purpose until Diogo picks an address.

**TODO — Claude Code implementation step** (Diogo provides these when the implementation starts; until then the modules are written against the interfaces in §5.0.1 and §10.1, with tests marked `xfail`):
- [ ] **openpyxl patch**: the `openpyxl.worksheet._reader` code Diogo used to read MIM@UF exports, and the openpyxl version it was written for → `readers/openpyxl_compat.py`, version pinned in `pyproject.toml`.
- [ ] **Slot value names**: the exact `Exame MCDT` values for the 7 analyses (known: `651029:Colesterol total, s/l`) and the 5 `Tipo Dado` values (known: `Altura(Cm)`, `TAd`) → tighten the regexes in `P07.03.01.L01.yaml` / `P10.01.L01.yaml`. All other headers are done (§6).
- [ ] **MIM@UF click-paths** for every report's first instruction line (currently `TODO (Diogo)` in the specs).
- [x] **SClínico PDF**: Diogo's `main_consultas_sclinico` ported to `readers/sclinico_pdf.py` (2026-12-08, §10.1). Still to confirm on a real export: the tabula defaults on the real PDF, and the SClínico menu path for the instructions.
