# VITALS Google Slides Analytics Integration Pipeline

Integration pipeline and local ingestion service for **VITALS** that combines official Google APIs (`Slides API v1`, `Drive Activity API v2`, `Drive API v3 Revisions`) with granular Google Slides changelog extraction.

The system normalizes heterogeneous data streams into a unified event schema and produces two analytics tiers:
1. **Standard Analytics (Production-Ready)**: Uses official Google APIs for verified contributor activity counts, file metadata, permissions, and slide structure.
2. **Detailed Analytics (Opt-In Experimental)**: Uses granular edit history (text insertions/deletions/styling, shape/image/table edits, slide operations) extracted from Google Slides revision changelogs, served with explicit experimental notices and strictly non-evaluative metrics.

---

## Architecture Overview

```text
  Official Google APIs                     Client / Spike Changelog
  (Slides v1, Activity v2,                 (Chrome Extension or
   Revisions v3, Permissions)               slides-history-spike)
              |                                       |
              +-------------------+-------------------+
                                  |
                                  v
            +-------------------------------------------+
            |  scripts/pipeline/                        |
            |  - IdentityResolver  (hovercard -> people)|
            |  - SlideIndexer      (content vs layout)  |
            |  - EventNormalizer   (UTC, del-adjusted)  |
            |  - AnalyticsEngine   (Standard/Detailed)  |
            +---------------------+---------------------+
                                  |
             +--------------------+--------------------+
             |                                         |
             v                                         v
  Offline CLI Artifacts                     FastAPI Ingestion Server
  (output/*.json, *.csv, *.md)              (POST /api/slides/upload-changelog,
                                             GET  /api/slides/reflections)
```

---

## Directory Structure

```text
vitals-slides-fetching/
├── README.md                              # Main setup & usage guide
├── requirements.txt                       # Google API client dependencies 
├── docs/
│   ├── GoogleSlidesVisualizationSuite.jsx # React / Chart.js visualization components
│   └── GoogleSlidesWorkDistribution.jsx   # Work distribution chart component
├── scripts/
│   ├── run_pipeline.py                    # Top-level CLI entry point (delegates to scripts/pipeline/run_pipeline.py)
│   ├── fetch/                             # Official Google API fetchers (OAuth Desktop flow)
│   │   ├── fetch_slides.py                # Google Slides API v1 metadata fetcher & shared OAuth helper
│   │   ├── fetch_activity.py              # Drive Activity API v2 fetcher
│   │   ├── fetch_revisions.py             # Drive Revisions API v3 fetcher
│   │   └── fetch_permissions.py           # Drive Permissions list fetcher
│   ├── pipeline/                          # Core normalization, analytics, and FastAPI router
│   │   ├── identity_resolver.py           # Multi-source contributor resolution
│   │   ├── slide_indexer.py               # Slide hierarchy & page-type classification
│   │   ├── normalize_events.py            # Unified event normalization (UTC, Rev 1 isolation, del adjustment)
│   │   ├── analytics_engine.py            # Standard & Detailed analytics computation
│   │   ├── run_pipeline.py                # CLI pipeline runner & comparison report generator
│   │   ├── api_router.py                  # FastAPI router (/slides/upload-changelog, /slides/reflections, /slides/health)
│   │   └── dev_server.py                  # Local Uvicorn/FastAPI server (port 8000)
│   └── legacy/                            # Early standalone prototypes (preserved for reference)
├── tools/
│   └── vitals-slides-extension/           # Manifest V3 Chrome/Edge extension for 1-click changelog sync
├── spikes/
│   └── slides-history-spike/              # Original changelog reverse-engineering spike & sample fixtures
├── tests/
│   ├── test_integration.py                # 15 pipeline unit & integration tests
│   └── test_api_server.py                 # 3 FastAPI router tests
└── output/                                # Local generated artifacts & cached raw API JSONs (gitignored)
```

---

## Quickstart

### 1. Requirements
- **Python 3.9+**
- **Core offline pipeline & `test_integration.py`**: Python standard library only (no external packages required).
- **Fetching fresh Google API data**: Install `requirements.txt` (`google-api-python-client`, `google-auth-httplib2`, `google-auth-oauthlib`).
- **Running the local FastAPI dev server & `test_api_server.py`**: Requires `fastapi`, `pydantic`, and `uvicorn`.

### 2. Run the Offline Integration Pipeline

Using default paths (reads cached official JSONs from `output/` and decoded/raw changelogs from `spikes/slides-history-spike/data/`, writes results to `output/`):

```bash
python scripts/pipeline/run_pipeline.py
```

*(Or use the backward-compatible alias `python scripts/run_pipeline.py`.)*

#### CLI Options

```bash
python scripts/pipeline/run_pipeline.py --help
```

- `--input-dir DIR`: Directory containing official API JSONs (default: `output`)
- `--output-dir DIR`: Destination directory for normalized events and analytics (default: `output`)
- `--mode {standard,detailed,both}`: Analytics tier to generate (default: `both`)
- `--presentation-raw PATH`: Path to `presentation_raw.json` (default: `<input-dir>/presentation_raw.json`)
- `--changelog-decoded PATH`: Path to decoded changelog JSON (default: `spikes/slides-history-spike/data/slides-changelog.decoded.json`)
- `--changelog-raw PATH`: Path to raw changelog JSON (default: `spikes/slides-history-spike/data/slides-changelog.json`)

Example — Standard Analytics only (no changelog needed):
```bash
python scripts/pipeline/run_pipeline.py --mode standard
```

---

## Local Ingestion API Server & Chrome Extension

To accept live 1-click uploads from Google Slides in the browser:

1. **Start the local FastAPI server**:
   ```bash
   python scripts/pipeline/dev_server.py
   ```
   The server listens on `http://127.0.0.1:8000` (interactive OpenAPI docs at `http://127.0.0.1:8000/docs`).

   Available endpoints:
   - `GET /api/slides/health` — Service health check.
   - `POST /api/slides/upload-changelog` — Accepts `{ team_id, doc_id, payload }`, decodes and normalizes the changelog, caches results to `output/slides_reflection_<team_id>.json`, and returns a summary.
   - `GET /api/slides/reflections?team_id=<id>` — Returns cached `summary`, `timeline`, and `experimental_details` for the dashboard (or demo fallback data if no upload exists yet).

2. **Install & use the Chrome Extension**:
   See [tools/vitals-slides-extension/README.md](tools/vitals-slides-extension/README.md) for setup and 1-click sync instructions (plus a zero-install bookmarklet option).

---

## Fetching Fresh Data from Official Google APIs

1. Place your Google Cloud Desktop OAuth client file at `credentials/client_secret.json` (gitignored).
2. Install API dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the fetchers in `scripts/fetch/` (set `PRESENTATION_ID` in `scripts/fetch/fetch_slides.py` as needed):
   ```bash
   python scripts/fetch/fetch_slides.py
   python scripts/fetch/fetch_activity.py
   python scripts/fetch/fetch_revisions.py
   python scripts/fetch/fetch_permissions.py
   ```
   Raw payloads are saved into `output/`. First run opens a browser OAuth consent prompt and stores `credentials/token.json`.

---

## Running Tests

Run the full test suite (18 tests across `tests/test_integration.py` and `tests/test_api_server.py`):

```bash
python -m unittest discover -s tests -v
```

To run only the offline stdlib pipeline tests without FastAPI installed:

```bash
python tests/test_integration.py
```

---

## Key Processing Guarantees & Output Files

- **Unified Identity Resolution**: Maps changelog `peopleHovercardId` to Google Activity `people/{id}` and handles unresolved/anonymous actors safely without failing.
- **Strict Slide Indexing**: Separates active content slides from layouts, masters, notes masters, speaker notes, and deleted slides so non-content pages do not inflate slide counts.
- **Revision 1 Setup Isolation**: Tags `first_revision == 1` events with `is_initial_setup: true` and separates template setup from active collaboration metrics.
- **Deletion Count Adjustment**: Corrects half-open `[start, end)` deletion ranges (`chars_removed_adjusted = max(0, chars_removed_raw - del_count)`).
- **Non-Evaluative Metrics**: Reports descriptive activity counts, timestamps, and character changes only—no scoring, weights, or contributor rankings.

### Generated Pipeline Outputs (`output/`)
- `normalized_events.json` / `normalized_events.csv`: Unified event stream (`event_id`, `presentation_id`, `slide_id`, `slide_index`, `page_type`, `element_id`, `editor_id`, `editor_name`, `timestamp`, `revision_id`, `event_type`, `category`, `source`, `confidence`, `is_initial_setup`, `details`).
- `standard_analytics.json`: Official Google API metrics (`mode`, `confidence`, `source_status`, `data_notices`, `presentation`, `contributors`, `activity_summary`).
- `detailed_analytics.json`: Opt-in granular metrics with mandatory experimental warning and isolated `revision_1_setup_summary`.
- `comparison_report.md` / `comparison_report.json`: Before-and-after validation summary for the pipeline run.

---

## Related Guides

- [Chrome Extension Setup & Usage](tools/vitals-slides-extension/README.md): Load and run the 1-click browser extractor.
- [Changelog Spike README](spikes/slides-history-spike/README.md) & [Findings](spikes/slides-history-spike/FINDINGS.md): Background research on Google Slides' internal revision changelog format.
