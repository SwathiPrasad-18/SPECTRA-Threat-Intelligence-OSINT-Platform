# Local intelligence service

FastAPI binds to `127.0.0.1:8765` and starts with the desktop development session. SQLite data is stored under `%LOCALAPPDATA%\SPECTRA\data` (or `SPECTRA_DATA_DIR` when set). API docs are available at `/api/docs` while the service runs.

The initial collection adapters are RDAP for domains/IP addresses, Google Public DNS for domains, and `crt.sh` certificate transparency for domains. Jobs isolate source errors, run selected connectors concurrently with bounded concurrency, and persist normalized findings with SHA-256 hashes of retained responses.

The larger catalogue is not an enabled tool allowlist. Additional tools need a reviewed adapter manifest, license and terms review, input validation, setup/version checks, output parser, rate limits, and evidence policy before they can run inside SPECTRA.

