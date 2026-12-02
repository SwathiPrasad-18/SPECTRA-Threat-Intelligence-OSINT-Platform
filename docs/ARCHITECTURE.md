# SPECTRA architecture

## Desktop foundation

```text
Tauri desktop shell
└── React + TypeScript interface
    └── Local Python API (planned)
        ├── Investigation service
        ├── Connector registry and job runner
        ├── Normalization and correlation
        └── Evidence and provenance store
```

The desktop application is local-first. The UI must not execute a connector just because a target was entered. An investigator creates a case, confirms its scope, selects compatible connectors, and explicitly starts a collection job.

## Connector contract

Each adapter will declare its identifier, name, detected and supported version, license, supported input types, configuration requirements, access terms, and rate limits. The integration catalogue is maintained in `web/src/data/catalog.ts`; its entries are candidates, not claims of existing support. Before an adapter can be marked ready, its install/config check and health check must pass.

SPECTRA will use a hybrid adapter model for Python, Go, Rust, fixed-argument CLI programs, and HTTP APIs. External command line tools will be called through fixed argument arrays with validated inputs, timeouts, cancellation, output size limits, and captured exit status. SPECTRA will not accept arbitrary command strings from the UI. API secrets will be stored in the operating system credential store, not in source control or investigation exports.

Adapters may return JSON, CSV, XML, or text. A parser specific to that adapter converts the response into the common observation format and retains the original output when source terms and retention policy permit. A failed adapter is isolated and must not discard successful results from other selected adapters. Multiple adapters may run in parallel with per-source concurrency and rate limits.

## Unified analysis pipeline

```text
Selected connectors → bounded parallel jobs → format-specific parsers
 → normalized observations → deduplication/entity resolution
 → provenance evidence vault → SQLite + NetworkX graph
 → timeline, confidence explanations, and exports
```

SQLite and NetworkX are the initial local data stores. The schema keeps source assertions and time-bounded relationships separate; a shared IP, username, or display name does not by itself prove identity or ownership. Source reliability and confidence scores must show their inputs and reasoning, and remain distinct from certainty. Initial adapter baselines are explicitly provisional until calibrated against reviewed outcomes.

Evidence records include source name and record reference, collection timestamp, source-observed timestamp when available, parser/adapter version, verification state, confidence, source reliability baseline, explanation, and SHA-256 digest for retained evidence. Preserve raw JSON/CSV/XML/text only when applicable source terms allow it. Current exports include PDF, JSON, CSV, and STIX 2.1 for supported observables. Ollama is a planned optional local summarization/analysis provider and must not silently transmit case data to a hosted model.

## Core records

- **Investigation:** name, purpose, authorized scope, created and updated timestamps.
- **Entity:** stable internal ID, type, normalized value, display value.
- **Observation:** entity, source, collection time, source time when known, confidence, verification state.
- **Evidence:** observation link, source reference, retained response where terms permit, SHA-256 digest.
- **Relationship:** typed edge with supporting observations and time interval.
- **Job:** selected connectors, status, timestamps, errors, and audit events.

Identity matches remain analyst-reviewed leads. Shared usernames, names, or images alone do not establish that profiles belong to the same person.

## Milestones

1. Windows 11 desktop shell, investigation workspace, complete connector catalogue. **Implemented.**
2. FastAPI local service, SQLite storage, connector/job APIs, and bounded async execution. **Implemented foundation.** Credential-store integration remains open.
3. RDAP, public DNS, crt.sh, email-domain DNS, and optional installed Sherlock/Maigret adapters with explicit version checks. **Initial adapters implemented.**
4. Evidence SHA-256, source provenance, provisional confidence explanations, graph endpoint/UI, and JSON/CSV/PDF/STIX exports. **Initial vertical slice implemented.**
5. Remaining catalogue adapters: source-by-source license/terms review, setup/version checks, parsers, rate limits, and evaluation.
6. Cross-source temporal correlation, improved source score calibration, evidence review actions, and fuller timelines.
7. Windows credential-store integration, optional local Ollama analysis, packaged sidecar, signed/reproducible builds.
8. Integration evaluation, false-positive review, reproducible research measurements, and release packaging.

The full master catalogue, including all requested candidates across 15 groups, is stored in `web/src/data/catalog.ts` and is browseable from **Connectors** in the desktop UI. Duplicated entries are retained when they appear in more than one group.

