# UAV Defense Platform Ground Dashboard — Architecture Notes & Repository Inspection

**Inspection Date**: 2026-11-18  
**Author**: Antigravity (Senior Full-Stack & UI Systems Engineer)  
**Target Platform**: Ground Monitoring Station (Node 3, Ubuntu 24.04 / Python 3.14+ / Modern Web Browser)  
**Specification**: *UAV Defense Platform — Complete Specification v2.0*  
**Visual Reference**: `UAV Defense Control Dashboard.png` (1672×941)

---

## 1. Repository Inspection Summary

### 1.1 Languages, Frameworks, Package Managers, and Entry Points
- **Languages**: Python (repository scaffolding configured for Python), JavaScript (ES2022+ / ES Modules for frontend), HTML5, CSS3.
- **Frameworks Found**: NONE. No React, Vue, Svelte, Angular, FastAPI, Flask, Django, or Express was found installed or declared in the workspace.
- **Package Managers**: 
  - Python: `pip` / `pyproject.toml` (present but empty, 0 bytes).
  - Node.js: `npm` (present on system: Node v24.22.0, npm v11.19.1), but no `package.json` was present in the provided archive.
- **Entry Points Found**:
  - Backend: `src/__init__.py` and subpackage `__init__.py` files (all 0 bytes). No operational backend entry point (`app.py`, `main.py`, or `server.py`) was present.
  - Frontend: No existing `index.html` or UI files were present in the extracted zip archive.
- **Build / Run / Test Commands (as found)**:
  - Build: No build scripts found.
  - Run: No run scripts found.
  - Test: Python `python -m unittest discover` ran 0 tests (`NO TESTS RAN`). Node `node --test` executed 0 tests (`pass 0, fail 0`).

---

## 2. Directory Structure and Role of Folders

```text
UAV-Defense-Ubuntu-main/
├── .gitignore              # Standard Python gitignore (4,664 bytes)
├── Project I Requirements.pdf # Academic requirements document
├── pyproject.toml          # Python project metadata (empty / 0 bytes)
├── README.md               # Minimal readme ("# UAV-Defense-Ubuntu", 20 bytes)
├── requirements.txt        # Python dependency manifest (empty / 0 bytes)
├── configs/
│   ├── default.yaml        # Empty config file (0 bytes)
│   └── simulation.yaml     # Empty config file (0 bytes)
├── docs/
│   ├── architecture.md     # Empty docs file (0 bytes)
│   ├── research.md         # Empty docs file (0 bytes)
│   ├── setup.md            # Empty docs file (0 bytes)
│   └── testing.md          # Empty docs file (0 bytes)
├── results/
│   └── README.md           # Empty readme (0 bytes)
├── simulation/
│   └── README.md           # Empty readme (0 bytes)
├── src/
│   ├── __init__.py         # Package root (0 bytes)
│   ├── comm_resilience/    # Intended for M6 communication health & failsafe rules
│   │   └── __init__.py     # Empty (0 bytes)
│   ├── counter_uas/        # Intended for threat & anomaly logging (advisory only)
│   │   └── __init__.py     # Empty (0 bytes)
│   ├── cyber_defense/      # Intended for rules R01-R16, digital twin & risk engine
│   │   └── __init__.py     # Empty (0 bytes)
│   └── shared/             # Intended for data schemas, MAVLink types, util
│       └── __init__.py     # Empty (0 bytes)
└── tests/
    └── README.md           # Empty readme (0 bytes)
```

**Finding on Top-Level Structure**:
The existing directory tree represents an early project scaffold conforming to typical modular Python software design, but contains no implemented code or configuration payloads.

---

## 3. Frontend & Backend Components Status

| Component | Status in Repository | Notes / Evidence |
| :--- | :--- | :--- |
| **Existing Dashboard GUI** | **NOT FOUND** | No HTML, CSS, or JS files exist in the provided archive. |
| **Course-map prototype** | **NOT FOUND** | Claimed in spec §7 (M16) as "Partly built (course map prototype)", but absent from workspace. |
| **UAV-Alerts-GUI-Prototype** | **NOT FOUND** | Mentioned in prompt context as possible legacy static prototype; verified absent. |
| **Backend API / Web Server** | **NOT FOUND** | No HTTP server (FastAPI, Flask, aiohttp) found. |
| **WebSocket Services** | **NOT FOUND** | No WebSocket listener found on TCP 8000. |
| **Telemetry Ingestion** | **NOT FOUND** | UDP 14550/14551 receiver claimed in progress (M4); absent in codebase. |
| **Course Monitor** | **NOT FOUND** | Claimed 51 unit tests; code absent in repository. |
| **Failsafe Rule Engine (R01–R16)** | **NOT FOUND** | Specification exists in spec §8; implementation absent. |
| **Risk Engine** | **NOT FOUND** | Formula $R = 0.30 A + 0.30 C + 0.25 S + 0.15 P$ specified in §11.1; code absent. |
| **SQLite Schema & Storage** | **NOT FOUND** | No `.sqlite`, `.db`, or SQL migration files found. |

---

## 4. Interfaces, Ports, and Network Integration

- **Expected UDP Ports**: 14550, 14551 (MAVLink telemetry from ArduPlane SITL Node 1 / MAVProxy, plus attacker injections from Node 2).
- **Expected Web Server Port**: TCP 8000 on Node 3 (Ground Station).
- **Security & Network Boundary**:
  - The lab network is strictly isolated (`192.168.94.0/24`).
  - No public internet access exists on the ground node; **all CDN links, Google Fonts, and remote scripts are forbidden and will fail**.
  - Font styling must rely on standard system fonts (Inter, Segoe UI, -apple-system, Roboto, sans-serif) and monospace fonts (SFMono, Consolas, JetBrains Mono).
  - All icons must be inline SVGs (no FontAwesome CDN, no Google Material Icons webfont).

---

## 5. Existing Tests & Baseline Verification

- **Claimed Baseline**: Team claimed 51 passing unit tests for the course monitor.
- **Actual Baseline Executed**:
  - Command: `python -m unittest discover -s "C:\Graduation Project\UAV-Defense-Ubuntu-main (1)\UAV-Defense-Ubuntu-main"`
    - **Result**: `Ran 0 tests in 0.000s — NO TESTS RAN` (Exit Code 1).
  - Command: `node --test`
    - **Result**: `tests 0, suites 0, pass 0, fail 0` (Exit Code 0).
- **Inspection Finding**: Zero existing tests exist in the workspace. All 51 claimed tests are absent from the provided archive. The baseline is confirmed as **0 passing, 0 failing**.

---

## 6. Architecture Decisions & Implementation Strategy

Per Section 1 of the instructions:
> *"If only the static prototype exists [or an empty scaffold], evolve it: zero-build vanilla HTML/CSS/JavaScript (ES modules), NO new runtime dependencies, NO CDN/remote assets (the lab network is isolated — self-host or use system font stacks, no Google Fonts). Note that ES modules do not load from file://; document a one-line static server (e.g. python3 -m http.server) or otherwise guarantee it runs, and say how it would be served on the ground node."*

### Key Strategic Decisions:
1. **Zero-Build, Pure Standards-Based Architecture**:
   - Modern ES Modules (`type="module"`), standard HTML5 semantic tags, pure modern CSS with CSS variables and flex/grid layouts.
   - Requires zero compilation, zero bundling steps (no Webpack, Vite, or Babel), making it lightweight, immediately testable, and robust against offline air-gapped field deployment.
2. **Serving Mechanism on Ground Node**:
   - Development / Local Run: `python -m http.server 8000` (built into Python standard library, available on every Ubuntu/Windows machine).
   - Ground Node Production: Served by Python standard library server or integrated into the ground node's upcoming FastAPI/aiohttp server on TCP 8000.
3. **Pluggable Dual-Mode Data Layer**:
   - `DataSource` interface decoupling the GUI completely from the transport:
     - `DemoDataSource`: Spec-accurate offline fixtures with realistic timestamps, grouped incidents, member events, telemetry states, red-team labels, and simulated photo records.
     - `LiveDataSource`: Clean WebSocket/HTTP client targeting `ws://localhost:8000/ws` and `http://localhost:8000/api/v1` that gracefully reports `DISCONNECTED` with diagnostics when no backend is listening, without throwing uncaught exceptions.
4. **Strict Safety & Alert Rules Enforcement**:
   - Guard in state layer: `acknowledge(incidentId)` throws/refuses Critical incidents with a clear violation error.
   - Persistent, non-dismissible Critical banner rendered at top regardless of search filters.
   - Non-negotiable safety limitation notice on every risk score display.
   - Clear distinction between DEMO data and live telemetry with provenance markers.
5. **Automated Testing Tooling**:
   - Leverage Node.js's built-in test runner (`node:test` and `node:assert`) requiring **zero external dependencies**. Tests will comprehensively cover pure state logic, incident grouping, Critical refusal, escalation clearing, rolling alert rate calculation, and stale data age tracking.

---

## 7. Implementation Plan

```mermaid
flowchart TD
    A[Phase 0: Inspection & Arch Notes] --> B[Phase 1: Data Contract & Demo Fixtures]
    B --> C[Phase 2: State Layer & Logic Engine]
    C --> D[Phase 3: Automated Logic Tests]
    D --> E[Phase 4: Component Architecture & CSS]
    E --> F[Phase 5: Airspace Local Canvas/SVG Map]
    F --> G[Phase 6: Incident Management & Details Panel]
    G --> H[Phase 7: Multi-Page Views UAVs, Defense, Analytics]
    H --> I[Phase 8: Comprehensive Verification & Screenshots]
    I --> J[Phase 9: Final Report & Delivery]
```

1. **Step 1: Data Contract & Schemas (`docs/DASHBOARD_DATA_CONTRACT.md`)**
   - Formal JSON schema definitions for Incident, Event, Risk, Recommendation, Evidence, Simulated Photo, Vehicle State, Link State, and Audit Log.
2. **Step 2: Realistic Demo Fixtures (`src/dashboard/data/demo_fixtures.js`)**
   - High-fidelity fixtures based on spec §8 (R01–R16), §10.3 (link states), §11.1 (risk weights), §15 (red-team RT01, RT05, GS1), with calculated timestamps and simulated photo telemetry.
3. **Step 3: State Management & Safety Guards (`src/dashboard/state/dashboard_state.js`)**
   - Pure state container handling incident grouping, active filters, search, Warning acknowledgement with audit recording, escalation clearing, Critical rejection, and rolling rate computations.
4. **Step 4: Automated Test Suite (`tests/dashboard_logic.test.js`)**
   - Using `node:test` to test critical refusal, escalation clearing, filter persistence, alert rate calculation, and stale time formatting.
5. **Step 5: Visual Styling & Layout (`src/dashboard/styles/`)**
   - SOC dark command-and-control theme matching screenshot: `#0b101b`, `#111a2e`, `#1b2845`, cyan `#00d2ff`, amber `#f59e0b`, red `#ef4444`.
   - Responsive breakpoints (1920px, 1440px, 1024px, 768px, 390px). Inline SVG icons.
6. **Step 6: UI Components & Interactive Map**
   - Airspace overview with canvas/SVG rendering, waypoint paths, geofence, launch point, anomaly markers, vehicle telemetry tracking.
   - Incident queue with sorting, filtering, and persistent Critical banner.
   - Incident details drawer with evidence tabs (Photo record, logs, telemetry) and suggested response.
7. **Step 7: Verification & Visual Proof**
   - Run tests, start local server, capture browser screenshots across 5 standard resolutions, and confirm zero console/network errors.
