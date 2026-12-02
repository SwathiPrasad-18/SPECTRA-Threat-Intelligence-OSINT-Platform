from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx


CONNECTORS = [
    {"id": "rdap", "name": "RDAP", "group": "Domain & infrastructure", "summary": "Public domain/IP registration records", "input_types": ["domain", "ip"], "runtime": "HTTP API", "license": "IANA RDAP ecosystem", "ready": True},
    {"id": "dns", "name": "Google Public DNS", "group": "Domain & infrastructure", "summary": "Public DNS records (A, AAAA, CNAME, MX, NS, TXT)", "input_types": ["domain"], "runtime": "HTTP API", "license": "Public DNS service terms", "ready": True},
    {"id": "crtsh", "name": "crt.sh", "group": "Domain & infrastructure", "summary": "Public certificate records and names", "input_types": ["domain"], "runtime": "HTTP API", "license": "Service terms apply", "ready": True},
    {"id": "email_dns", "name": "Email DNS posture", "group": "Email intelligence", "summary": "Public MX, SPF, and DMARC records for an email domain", "input_types": ["email", "domain"], "runtime": "HTTP API", "license": "Public DNS service terms", "ready": True},
    {"id": "sherlock", "name": "Sherlock", "group": "Social media & usernames", "summary": "Username presence leads on public profile pages", "input_types": ["username"], "runtime": "Local CLI", "license": "Upstream license applies", "ready": False, "executable": "sherlock"},
    {"id": "maigret", "name": "Maigret", "group": "Social media & usernames", "summary": "Username presence leads with bounded site selection", "input_types": ["username"], "runtime": "Local CLI", "license": "Upstream license applies", "ready": False, "executable": "maigret"},
]

RUNNABLE_CATALOGUE_IDS = {
    "rdap": "rdap", "google public dns": "dns", "crt.sh": "crtsh",
    "email dns posture": "email_dns", "sherlock": "sherlock", "maigret": "maigret",
}


def _catalogue_path() -> Path:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return root / "web" / "src" / "data" / "catalogue.json"


async def _read_pipe_limited(stream: asyncio.StreamReader, limit: int) -> bytes:
    parts: list[bytes] = []
    size = 0
    while chunk := await stream.read(65536):
        size += len(chunk)
        if size > limit:
            raise ValueError("external tool output exceeded the safety limit")
        parts.append(chunk)
    return b"".join(parts)


async def _get_json(client: httpx.AsyncClient, url: str, *, params: dict[str, str] | None = None,
                    max_bytes: int = 2_000_000) -> Any:
    chunks: list[bytes] = []
    size = 0
    async with client.stream("GET", url, params=params) as response:
        response.raise_for_status()
        async for chunk in response.aiter_bytes(65536):
            size += len(chunk)
            if size > max_bytes:
                raise ValueError("Source response exceeded SPECTRA's size limit.")
            chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Source did not return valid JSON.") from exc


def list_connectors() -> list[dict[str, Any]]:
    implemented = {item["id"]: dict(item) for item in CONNECTORS}
    for entry in implemented.values():
        executable = entry.get("executable")
        if executable:
            entry["path"] = _tool_path(entry["id"], executable)
            entry["ready"] = bool(entry["path"])
            entry["version"] = "not checked"
            entry["status"] = "ready" if entry["ready"] else "setup_required"
        else:
            entry["status"] = "ready"
    catalogue = json.loads(_catalogue_path().read_text(encoding="utf-8"))
    result: list[dict[str, Any]] = []
    for category in catalogue:
        for name in category["entries"]:
            active_id = RUNNABLE_CATALOGUE_IDS.get(name.lower())
            if active_id:
                entry = dict(implemented[active_id])
                entry["catalogue_group_id"] = category["id"]
                entry["group"] = category["name"]
                result.append(entry)
            else:
                tool_id = re.sub(r"[^a-z0-9]+", "_", f"{category['id']}_{name.lower()}").strip("_")
                result.append({"id": tool_id, "name": name, "group": category["name"],
                    "catalogue_group_id": category["id"], "summary": category["summary"],
                    "input_types": [], "runtime": "Planned adapter",
                    "license": "Review upstream license and source terms before enabling",
                    "ready": False, "status": "planned",
                    "status_reason": "Catalogued for integration; no runnable SPECTRA adapter is configured yet."})
    return result


def _tool_path(connector_id: str, executable: str) -> str | None:
    """Resolve a configured local executable, falling back to the system PATH."""
    configured = os.environ.get(f"SPECTRA_{connector_id.upper()}_PATH", "").strip().strip('"')
    if configured:
        path = Path(configured).expanduser()
        if path.is_file():
            return str(path.resolve())
    return shutil.which(executable)


def identify_target(raw: str) -> tuple[str, str]:
    value = raw.strip()
    if not value or len(value) > 500:
        raise ValueError("Enter an indicator between 1 and 500 characters.")
    if re.fullmatch(r"[a-fA-F0-9]{32}|[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", value):
        return "hash", value.lower()
    if "@" in value:
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email indicator.")
        return "email", value.lower()
    try:
        return "ip", str(ipaddress.ip_address(value))
    except ValueError:
        pass
    if value.startswith(("http://", "https://")):
        parsed = urlparse(value)
        if not parsed.hostname:
            raise ValueError("Enter a valid absolute URL.")
        try:
            ipaddress.ip_address(parsed.hostname)
            return "ip", parsed.hostname
        except ValueError:
            return "domain", parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
    candidate = value.rstrip(".").encode("idna").decode("ascii").lower()
    if len(candidate) <= 253 and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part) for part in candidate.split(".")) and "." in candidate:
        return "domain", candidate
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value):
        return "username", value
    raise ValueError("Indicator type not recognized. Use a domain, IP, URL, email, hash, or username.")


def _finding(target_type: str, target: str, source: str, relation: str, summary: str,
             raw: Any, *, entity_type: str | None = None, value: str | None = None,
             observed_at: str | None = None, confidence: float = 0.9) -> dict[str, Any]:
    reliability = {"rdap": 0.90, "google public dns": 0.95, "crt.sh": 0.92,
                   "sherlock": 0.55, "maigret": 0.60}.get(source.lower(), 0.50)
    return {
        "entity_type": entity_type or target_type,
        "canonical_value": value or target,
        "relation": relation,
        "summary": summary[:500],
        "source": source,
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "observed_at": observed_at,
        "confidence": confidence,
        "source_reliability": reliability,
        "confidence_explanation": (f"Provisional rule score {confidence:.2f}: {source} returned a matching source record. "
                                   f"Source reliability baseline {reliability:.2f} is uncalibrated and does not establish identity or ownership."),
        "verification": "unreviewed",
        "raw": raw,
    }


async def _rdap(client: httpx.AsyncClient, target_type: str, target: str) -> list[dict[str, Any]]:
    kind = "ip" if target_type == "ip" else "domain"
    payload = await _get_json(client, f"https://rdap.org/{kind}/{quote(target, safe='')}", max_bytes=3_000_000)
    events = payload.get("events", [])
    changed = next((event.get("eventDate") for event in events if event.get("eventAction") in {"last changed", "registration"}), None)
    # Omit registrant entities and vCards; RDAP responses can include personal contact data.
    safe_payload = {key: payload[key] for key in ("objectClassName", "handle", "ldhName", "name", "type", "status", "events", "nameservers", "secureDNS", "links", "port43") if key in payload}
    out = [_finding(target_type, target, "RDAP", "registration_record", "Public registration record retrieved; registrant contact fields were excluded.", safe_payload, observed_at=changed)]
    for server in payload.get("nameservers", []):
        name = server.get("ldhName") or server.get("unicodeName")
        if name:
            out.append(_finding("domain", target, "RDAP", "uses_nameserver", f"Registration record lists nameserver {name}.", server, entity_type="domain", value=name.lower().rstrip("."), observed_at=changed))
    return out


async def _dns(client: httpx.AsyncClient, target: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for rrtype in ("A", "AAAA", "CNAME", "MX", "NS", "TXT"):
        payload = await _get_json(client, "https://dns.google/resolve", params={"name": target, "type": rrtype}, max_bytes=500_000)
        for answer in payload.get("Answer", []):
            record = str(answer.get("data", ""))[:2000]
            if not record:
                continue
            entity_type = "ip" if rrtype in {"A", "AAAA"} else "domain" if rrtype in {"CNAME", "NS"} else "dns_record"
            canonical = record.rstrip(".").lower() if entity_type == "domain" else record
            out.append(_finding("domain", target, "Google Public DNS", f"dns_{rrtype.lower()}",
                                f"{target} has {rrtype} record {record}.", answer,
                                entity_type=entity_type, value=canonical, confidence=0.95))
        await asyncio.sleep(0.08)
    return out


async def _email_dns(client: httpx.AsyncClient, target_type: str, target: str) -> list[dict[str, Any]]:
    domain = target.rsplit("@", 1)[-1] if target_type == "email" else target
    out: list[dict[str, Any]] = []
    for query_name, rrtype, purpose in ((domain, "MX", "mail exchanger"), (domain, "TXT", "domain policy"), (f"_dmarc.{domain}", "TXT", "DMARC policy")):
        payload = await _get_json(client, "https://dns.google/resolve", params={"name": query_name, "type": rrtype}, max_bytes=500_000)
        for answer in payload.get("Answer", []):
            data = str(answer.get("data", ""))[:2000]
            if not data:
                continue
            if purpose == "domain policy" and "spf" not in data.lower():
                continue
            out.append(_finding("email" if target_type == "email" else "domain", target, "Google Public DNS",
                                f"email_{purpose.replace(' ', '_')}", f"Public {purpose} record observed for {query_name}.",
                                answer, entity_type="email_domain_record", value=query_name,
                                confidence=0.95))
    return out


async def _crtsh(client: httpx.AsyncClient, target: str) -> list[dict[str, Any]]:
    payload = await _get_json(client, "https://crt.sh/", params={"q": f"%.{target}", "output": "json"}, max_bytes=8_000_000)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in payload[:2000]:
        names = str(record.get("name_value", "")).splitlines()
        for name in names:
            canonical = name.strip().lower().lstrip("*.").rstrip(".")
            if (canonical != target and not canonical.endswith(f".{target}")) or canonical in seen:
                continue
            seen.add(canonical)
            out.append(_finding("domain", target, "crt.sh", "certificate_name", f"{canonical} appeared in a public certificate record.", record,
                                entity_type="domain", value=canonical,
                                observed_at=record.get("not_before"), confidence=0.9))
    return out


async def _run_username_tool(connector_id: str, username: str) -> list[dict[str, Any]]:
    executable = "sherlock" if connector_id == "sherlock" else "maigret"
    binary = _tool_path(connector_id, executable)
    if not binary:
        raise RuntimeError(f"{executable} is not installed or is not on PATH.")
    with tempfile.TemporaryDirectory(prefix="spectra-") as temp:
        output_dir = Path(temp)
        if connector_id == "sherlock":
            output_file = output_dir / "sherlock-results.txt"
            args = [binary, "--local", "--no-color", "--print-found", "--timeout", "8", "--output", str(output_file), username]
        else:
            args = [binary, username, "--top-sites", "100", "--timeout", "8", "--max-connections", "15",
                    "--no-recursion", "--no-extracting", "--no-autoupdate", "--json", "ndjson", "--folderoutput", str(output_dir)]
        process_env = {key: os.environ[key] for key in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA") if key in os.environ}
        process_env["PYTHONIOENCODING"] = "utf-8"
        process = await asyncio.create_subprocess_exec(*args, cwd=temp,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=process_env)
        stdout_task = asyncio.create_task(_read_pipe_limited(process.stdout, 1_500_000))
        stderr_task = asyncio.create_task(_read_pipe_limited(process.stderr, 500_000))
        try:
            stdout, stderr = await asyncio.wait_for(asyncio.gather(stdout_task, stderr_task), timeout=120)
            await process.wait()
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            stdout_task.cancel(); stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise TimeoutError(f"{executable} exceeded the 120 second SPECTRA run limit.")
        except asyncio.CancelledError:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=3)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
            stdout_task.cancel(); stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise
        except ValueError as exc:
            process.kill()
            await process.wait()
            stdout_task.cancel(); stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise ValueError(f"{executable} output exceeded the safety limit.") from exc
        if process.returncode not in (0, None) and not stdout and not stderr:
            raise RuntimeError(f"{executable} exited with status {process.returncode}.")
        candidates: list[tuple[str, dict[str, Any]]] = []
        if connector_id == "sherlock":
            text = output_file.read_text(encoding="utf-8", errors="replace") if output_file.exists() else stdout.decode("utf-8", "replace")
            for line in text.splitlines():
                match = re.search(r"(?:Found\s+)?([^:\r\n]+):\s*(https?://\S+)", line.strip())
                if match:
                    candidates.append((match.group(2).rstrip(".,)"), {"line": line[:500]}))
        else:
            for path in output_dir.rglob("*.json*"):
                if path.stat().st_size > 2_000_000:
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                except (json.JSONDecodeError, OSError):
                    continue
                rows = data if isinstance(data, list) else data.get("results", data.get("sites", data)) if isinstance(data, dict) else []
                if isinstance(rows, dict):
                    rows = list(rows.values())
                if isinstance(rows, list):
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        url = row.get("url_user") or row.get("url")
                        status = str(row.get("status", row.get("status_code", ""))).lower()
                        if isinstance(url, str) and url.startswith("http") and any(mark in status for mark in ("found", "claimed", "true")):
                            safe_row = {key: row[key] for key in ("site", "site_name", "url", "url_user", "status", "status_code") if key in row}
                            candidates.append((url, safe_row))
        if process.returncode not in (0, None) and not candidates:
            detail = (stderr.decode("utf-8", "replace") or stdout.decode("utf-8", "replace"))[-600:]
            raise RuntimeError(f"{executable} exited with status {process.returncode}: {detail}")
        deduped = {url: raw for url, raw in candidates}
        return [_finding("username", username, executable.title(), "possible_public_profile",
                         f"{executable} reported a possible public profile for this username. Verify the profile independently; this is not identity confirmation.",
                         {"tool": executable, "username": username, "profile_url": url, "tool_output": raw},
                         entity_type="social_profile", value=url, confidence=0.45)
                for url, raw in deduped.items()]


async def run_connector(connector_id: str, target_type: str, target: str) -> list[dict[str, Any]]:
    if connector_id in {"sherlock", "maigret"} and target_type == "username":
        return await _run_username_tool(connector_id, target)
    timeout = httpx.Timeout(18.0, connect=7.0)
    headers = {"User-Agent": "SPECTRA/0.1 (local OSINT research workspace)"}
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers, max_redirects=4) as client:
        if connector_id == "rdap":
            return await _rdap(client, target_type, target)
        if connector_id == "dns" and target_type == "domain":
            return await _dns(client, target)
        if connector_id == "email_dns" and target_type in {"email", "domain"}:
            return await _email_dns(client, target_type, target)
        if connector_id == "crtsh" and target_type == "domain":
            return await _crtsh(client, target)
    raise ValueError(f"Connector {connector_id} does not support {target_type} targets.")
