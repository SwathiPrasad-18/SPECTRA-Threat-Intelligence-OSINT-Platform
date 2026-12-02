# SPECTRA

SPECTRA is a personal, desktop-first OSINT and cyber threat intelligence workspace. It brings investigations, connectors, evidence, and analysis into one interface. Collection is designed around documented sources, explicit scope, and attributable findings.

## Project direction

- Desktop interface with React and TypeScript, packaged with Tauri.
- Local Python service for connector orchestration and normalized results.
- Start with username/social and email research, then add domain, infrastructure, threat intelligence, documents, and image modules.
- Store investigations and evidence locally, with source and collection time attached to every finding.
- Treat matches as leads that require analyst verification; do not infer identity from a shared username alone.

## Working end-to-end slice

The desktop development session starts Tauri, the React interface, and the loopback-only FastAPI service together. It supports scoped investigation creation, SQLite persistence, explicitly selected parallel collection jobs, evidence records with SHA-256 digests, an entity graph, and JSON/CSV exports.

Operational public-source connectors: RDAP, Google Public DNS, and crt.sh. Email DNS posture checks query public MX/SPF/DMARC records. Sherlock and Maigret are enabled only when their local executables are detected; the UI exposes an explicit version check and caps their runs. Username findings are leads, not proof of identity.

The master catalogue contains 182 entries across 15 groups and is shared by the UI and API. Every entry has a backend registry record and reports whether it is Ready, Setup required, or Planned. Registry membership does not imply that a source has a working adapter: only implemented, configured sources can be selected for collection.

## Run the desktop shell

Install Python 3.11+, Node.js, Rust, and the Windows C++ build tools required by Tauri. Then, from the repository root, run the setup script in PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup.ps1
npm run tauri -- dev
```

The development command starts the Tauri desktop window, React interface, and loopback-only FastAPI service together. Investigations and evidence are stored in SQLite under the local application data folder. Run `npm run build` to build the frontend bundle.

The setup script also builds a bundled local API executable for installed desktop builds. Create Windows MSI and NSIS installers with `npm run bundle:desktop`; the packaged app starts and stops its loopback API service with the desktop window.

The setup installs Sherlock and Maigret into separate project-local environments under `.tools/`, then configures their executable paths in the ignored `.env` file. API dependencies stay in `.venv/`. To skip these optional username tools, use `.scriptssetup.ps1 -SkipUsernameTools`. `.env.example` documents local configuration; never put secrets in committed files.

The development setup can run six sources: RDAP, Google Public DNS, crt.sh, Email DNS posture, Sherlock, and Maigret. The desktop installer packages the four public HTTP sources; Sherlock and Maigret stay in the local development environment. The other catalogued sources require adapters and may also require credentials, licensing, platform approval, or service access.

You can also install the username connectors manually in isolated environments:

```powershell
pipx install sherlock-project
pipx install maigret
```

After setup, open **Connectors** and use **Check version** beside each detected tool. To collect, create a case, state its purpose, confirm authorization, and select compatible sources. Cases can be reviewed in **Investigations**, **Evidence vault**, **Entity graph**, and **Timeline**; exports are in **Reports**.

## Planned connector groups

| Group | Initial candidates |
| --- | --- |
| Username and public profiles | Sherlock, Maigret, WhatsMyName |
| Email | Holehe, GHunt, Epieos (service/API availability dependent) |
| Domain and infrastructure | RDAP, DNS, Certificate Transparency, Amass, Subfinder |
| Threat intelligence | URLhaus, ThreatFox, OTX, VirusTotal |
| Files and documents | ExifTool, OCR and local metadata analysis |

Each connector will have a documented license, input types, rate limits, configuration requirements, timeout, output schema, and provenance handling before it can run from an investigation.

## Repository layout

```text
src-tauri/       Tauri desktop shell
web/             React + TypeScript interface
backend/         Python API and connector adapters
docs/            Architecture, data model, and development milestones
```

## Safety and research boundaries

SPECTRA is for lawful research on public information and assets the operator is authorized to assess. It will not bypass login or privacy controls, access private accounts, or attempt credential recovery. API and source terms, rate limits, retention rules, and licensing apply to every integration.

