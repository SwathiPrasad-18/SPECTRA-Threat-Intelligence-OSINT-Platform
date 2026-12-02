from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import html
import ipaddress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from dotenv import load_dotenv
import networkx as nx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, LongTable, TableStyle
from stix2.v21 import Bundle, DomainName, EmailAddress, File, Identity, IPv4Address, IPv6Address, Note, ObservedData, URL, UserAccount

# Load project-local settings before connector configuration is read.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

from . import connectors, storage

app = FastAPI(title="SPECTRA Local Intelligence API", version="0.1.0", docs_url="/api/docs")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "tauri.localhost"])
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost", "http://tauri.localhost"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)
active_jobs: dict[str, asyncio.Task[Any]] = {}


class InvestigationInput(BaseModel):
    target: str = Field(min_length=1, max_length=500)
    purpose: str = Field(min_length=8, max_length=500)
    scope_confirmed: bool


class CollectionInput(BaseModel):
    connector_ids: list[str] = Field(min_length=1, max_length=8)


@app.on_event("startup")
def startup() -> None:
    storage.initialize()


@app.get("/api/v1/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "spectra-local", "version": app.version,
            "storage": str(storage.data_dir()), "timestamp": storage.utc_now()}


@app.get("/api/v1/connectors")
def get_connectors() -> list[dict[str, Any]]:
    return connectors.list_connectors()


@app.post("/api/v1/connectors/{connector_id}/check")
async def check_connector_version(connector_id: str) -> dict[str, Any]:
    spec = next((item for item in connectors.list_connectors() if item["id"] == connector_id), None)
    if not spec:
        raise HTTPException(404, "Connector not found.")
    executable = spec.get("executable")
    if not executable:
        return {"id": connector_id, "installed": True, "version": "managed by SPECTRA"}
    binary = connectors._tool_path(connector_id, executable)
    if not binary:
        return {"id": connector_id, "installed": False, "version": None}
    env = {key: os.environ[key] for key in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA") if key in os.environ}
    try:
        process = await asyncio.create_subprocess_exec(binary, "--version", stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, env=env)
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=5)
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise HTTPException(504, "Version check timed out.")
    if len(stdout) > 10000:
        raise HTTPException(502, "Version output exceeded the size limit.")
    version = stdout.decode("utf-8", "replace").strip()[:300] or f"exit status {process.returncode}; version not reported"
    return {"id": connector_id, "installed": True, "path": binary, "version": version}


@app.get("/api/v1/investigations")
def get_investigations() -> list[dict[str, Any]]:
    return storage.list_investigations()


@app.post("/api/v1/investigations", status_code=201)
def post_investigation(payload: InvestigationInput) -> dict[str, Any]:
    if not payload.scope_confirmed:
        raise HTTPException(400, "Confirm that you are authorized to conduct this public-source investigation.")
    try:
        target_type, target = connectors.identify_target(payload.target)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return storage.create_investigation(target, target_type, payload.purpose.strip(), payload.scope_confirmed)


@app.get("/api/v1/investigations/{investigation_id}")
def get_investigation(investigation_id: str) -> dict[str, Any]:
    try:
        UUID(investigation_id)
    except ValueError as exc:
        raise HTTPException(404, "Investigation not found.") from exc
    investigation = storage.get_investigation(investigation_id)
    if not investigation:
        raise HTTPException(404, "Investigation not found.")
    investigation["findings"] = storage.list_findings(investigation_id)
    investigation["jobs"] = storage.list_jobs(investigation_id)
    return investigation


async def _run_job(job_id: str, investigation_id: str, target_type: str, target: str,
                   connector_ids: list[str]) -> None:
    storage.update_job(job_id, "running", started_at=storage.utc_now())
    semaphore = asyncio.Semaphore(3)

    async def collect(connector_id: str) -> tuple[str, list[dict[str, Any]] | Exception]:
        async with semaphore:
            try:
                result = await connectors.run_connector(connector_id, target_type, target)
                return connector_id, result
            except Exception as exc:  # isolate a source failure from the rest of the job
                return connector_id, exc

    try:
        results = await asyncio.gather(*(collect(connector_id) for connector_id in connector_ids))
    except asyncio.CancelledError:
        storage.update_job(job_id, "cancelled", completed_at=storage.utc_now())
        active_jobs.pop(job_id, None)
        raise
    successful = 0
    errors: list[str] = []
    for connector_id, result in results:
        if isinstance(result, Exception):
            errors.append(f"{connector_id}: {type(result).__name__}: {str(result)[:240]}")
            continue
        storage.save_findings(job_id, investigation_id, result)
        successful += 1
    status = "failed" if successful == 0 else "partial" if errors else "completed"
    storage.update_job(job_id, status, completed_at=storage.utc_now(), error="\n".join(errors) or None)
    active_jobs.pop(job_id, None)


@app.post("/api/v1/investigations/{investigation_id}/collect", status_code=202)
async def collect_investigation(investigation_id: str, payload: CollectionInput) -> dict[str, Any]:
    investigation = storage.get_investigation(investigation_id)
    if not investigation:
        raise HTTPException(404, "Investigation not found.")
    if not investigation["scope_confirmed"]:
        raise HTTPException(403, "Investigation scope has not been confirmed.")
    available = {entry["id"]: entry for entry in connectors.list_connectors()}
    connector_ids = list(dict.fromkeys(payload.connector_ids))
    if any(connector_id not in available for connector_id in connector_ids):
        raise HTTPException(422, "One or more connector IDs are unavailable.")
    unsupported = [connector_id for connector_id in connector_ids
                   if investigation["target_type"] not in available[connector_id]["input_types"]]
    if unsupported:
        raise HTTPException(422, f"These sources do not support {investigation['target_type']} targets: {', '.join(unsupported)}")
    not_ready = [connector_id for connector_id in connector_ids if not available[connector_id]["ready"]]
    if not_ready:
        raise HTTPException(409, f"Install these local tools before selecting them: {', '.join(not_ready)}")
    job_id = storage.create_job(investigation_id, connector_ids)
    task = asyncio.create_task(_run_job(job_id, investigation_id, investigation["target_type"],
                                        investigation["target"], connector_ids))
    active_jobs[job_id] = task
    return {"id": job_id, "status": "queued", "connector_ids": connector_ids}


@app.get("/api/v1/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    try:
        UUID(job_id)
    except ValueError as exc:
        raise HTTPException(404, "Collection job not found.") from exc
    job = storage.get_job(job_id)
    if not job:
        raise HTTPException(404, "Collection job not found.")
    return job


@app.post("/api/v1/jobs/{job_id}/cancel", status_code=202)
def cancel_job(job_id: str) -> dict[str, str]:
    task = active_jobs.get(job_id)
    job = storage.get_job(job_id)
    if not job:
        raise HTTPException(404, "Collection job not found.")
    if not task or task.done():
        raise HTTPException(409, f"Job is already {job['status']}.")
    task.cancel()
    return {"id": job_id, "status": "cancelling"}


@app.get("/api/v1/investigations/{investigation_id}/graph")
def get_graph(investigation_id: str) -> dict[str, Any]:
    investigation = storage.get_investigation(investigation_id)
    if not investigation:
        raise HTTPException(404, "Investigation not found.")
    graph = nx.MultiDiGraph()
    root = f"{investigation['target_type']}:{investigation['target']}"
    graph.add_node(root, label=investigation["target"], entity_type=investigation["target_type"])
    for item in storage.list_findings(investigation_id):
        node = f"{item['entity_type']}:{item['canonical_value']}"
        graph.add_node(node, label=item["canonical_value"], entity_type=item["entity_type"])
        if node != root:
            graph.add_edge(root, node, relation=item["relation"], source=item["source"],
                           confidence=item["confidence"], finding_id=item["id"],
                           observed_at=item["observed_at"] or item["collected_at"])
    return {"nodes": [{"id": key, **attrs} for key, attrs in graph.nodes(data=True)],
            "edges": [{"source": source, "target": target, **attrs}
                      for source, target, _, attrs in graph.edges(keys=True, data=True)]}


@app.get("/api/v1/evidence/{evidence_id}/verify")
def verify_evidence(evidence_id: str) -> dict[str, Any]:
    try:
        UUID(evidence_id)
    except ValueError as exc:
        raise HTTPException(404, "Evidence record not found.") from exc
    result = storage.verify_evidence(evidence_id)
    if not result:
        raise HTTPException(404, "Evidence record not found.")
    return result


@app.get("/api/v1/investigations/{investigation_id}/reports/json")
def report_json(investigation_id: str) -> JSONResponse:
    investigation = get_investigation(investigation_id)
    return JSONResponse(investigation, headers={"Content-Disposition": f'attachment; filename="spectra-{investigation_id}.json"'})


@app.get("/api/v1/investigations/{investigation_id}/reports/csv")
def report_csv(investigation_id: str) -> StreamingResponse:
    investigation = storage.get_investigation(investigation_id)
    if not investigation:
        raise HTTPException(404, "Investigation not found.")
    output = io.StringIO(newline="")
    columns = ["entity_type", "canonical_value", "relation", "summary", "source", "collected_at",
               "observed_at", "confidence", "source_reliability", "confidence_explanation", "verification", "evidence_sha256"]
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(storage.list_findings(investigation_id))
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="spectra-{investigation_id}.csv"'})


def _report_case(investigation_id: str) -> dict[str, Any]:
    try:
        UUID(investigation_id)
    except ValueError as exc:
        raise HTTPException(404, "Investigation not found.") from exc
    case = storage.get_investigation(investigation_id)
    if not case:
        raise HTTPException(404, "Investigation not found.")
    case["findings"] = storage.list_findings(investigation_id)
    return case


@app.get("/api/v1/investigations/{investigation_id}/reports/pdf")
def report_pdf(investigation_id: str) -> StreamingResponse:
    case = _report_case(investigation_id)
    output = io.BytesIO()
    document = SimpleDocTemplate(output, pagesize=landscape(A4), rightMargin=14*mm, leftMargin=14*mm,
                                 topMargin=14*mm, bottomMargin=14*mm, title=f"SPECTRA report — {case['target']}")
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Cell", parent=styles["BodyText"], fontName="Helvetica", fontSize=7, leading=9, spaceAfter=0))
    story = [Paragraph("SPECTRA Investigation Report", styles["Title"]),
             Paragraph(f"Target: {html.escape(case['target'])} ({html.escape(case['target_type'])})", styles["BodyText"]),
             Paragraph(f"Purpose: {html.escape(case['purpose'])}", styles["BodyText"]),
             Paragraph(f"Created: {html.escape(case['created_at'])} · Findings: {len(case['findings'])}", styles["BodyText"]),
             Spacer(1, 7*mm)]
    rows = [[Paragraph("Type", styles["Cell"]), Paragraph("Value", styles["Cell"]), Paragraph("Relationship / finding", styles["Cell"]),
             Paragraph("Source", styles["Cell"]), Paragraph("Collected", styles["Cell"]), Paragraph("Confidence / source baseline", styles["Cell"]), Paragraph("Evidence SHA-256", styles["Cell"])]]
    for item in case["findings"]:
        rows.append([Paragraph(html.escape(str(item["entity_type"])), styles["Cell"]),
                     Paragraph(html.escape(str(item["canonical_value"])), styles["Cell"]),
                     Paragraph(html.escape(str(item["summary"])), styles["Cell"]),
                     Paragraph(html.escape(str(item["source"])), styles["Cell"]),
                     Paragraph(html.escape(str(item["collected_at"])), styles["Cell"]),
                     Paragraph(html.escape(f"{item['confidence']:.2f} / {item['source_reliability']:.2f}<br/>{item['confidence_explanation']}"), styles["Cell"]),
                     Paragraph(html.escape(str(item["evidence_sha256"])), styles["Cell"])])
    table = LongTable(rows, repeatRows=1, colWidths=[20*mm, 41*mm, 62*mm, 26*mm, 32*mm, 50*mm, 38*mm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#26233A")),
        ("TEXTCOLOR", (0,0), (-1,0), colors.white),
        ("GRID", (0,0), (-1,-1), .35, colors.HexColor("#D3D6E0")),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, colors.HexColor("#F5F4F9")]),
        ("LEFTPADDING", (0,0), (-1,-1), 4), ("RIGHTPADDING", (0,0), (-1,-1), 4),
        ("TOPPADDING", (0,0), (-1,-1), 5), ("BOTTOMPADDING", (0,0), (-1,-1), 5),
    ]))
    story.append(table)
    story.append(Spacer(1, 6*mm))
    story.append(Paragraph("A source match is an observation for analyst review; it does not by itself establish identity, ownership, or malicious intent.", styles["Italic"]))
    document.build(story)
    output.seek(0)
    return StreamingResponse(output, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="spectra-{investigation_id}.pdf"'})


@app.get("/api/v1/investigations/{investigation_id}/reports/stix")
def report_stix(investigation_id: str) -> JSONResponse:
    case = _report_case(investigation_id)
    identity = Identity(name="SPECTRA Local Research Workspace", identity_class="system")
    objects: list[Any] = [identity]
    skipped = 0
    for item in case["findings"]:
        value = str(item["canonical_value"])
        entity_type = item["entity_type"]
        try:
            if entity_type == "domain" or entity_type == "email_domain_record":
                observable = DomainName(value=value)
            elif entity_type == "ip":
                observable = IPv6Address(value=value) if ipaddress.ip_address(value).version == 6 else IPv4Address(value=value)
            elif entity_type == "email":
                observable = EmailAddress(value=value)
            elif entity_type in {"url", "social_profile"}:
                observable = URL(value=value)
            elif entity_type == "username":
                observable = UserAccount(account_login=value)
            elif entity_type == "hash":
                algorithm = {32: "MD5", 40: "SHA-1", 64: "SHA-256"}.get(len(value))
                if not algorithm:
                    skipped += 1
                    continue
                observable = File(hashes={algorithm: value})
            else:
                skipped += 1
                continue
            observed = item.get("observed_at") or item["collected_at"]
            timestamp = datetime.fromisoformat(observed.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            data = ObservedData(first_observed=timestamp, last_observed=timestamp, number_observed=1,
                                object_refs=[observable.id], created_by_ref=identity.id,
                                confidence=max(0, min(100, round(float(item["confidence"]) * 100))))
            provenance = Note(content=(f"SPECTRA source: {item['source']}; collected: {item['collected_at']}; "
                                      f"relation: {item['relation']}; evidence SHA-256: {item['evidence_sha256']}; "
                                      f"verification: {item['verification']}. {item['summary']}"),
                              object_refs=[data.id, observable.id], created_by_ref=identity.id, authors=["SPECTRA"])
            objects.extend([observable, data, provenance])
        except (ValueError, TypeError):
            skipped += 1
    bundle = Bundle(objects=objects, allow_custom=False)
    result = json.loads(bundle.serialize())
    return JSONResponse(result, headers={"Content-Disposition": f'attachment; filename="spectra-{investigation_id}.stix.json"',
                                         "X-SPECTRA-Skipped-Findings": str(skipped)})


@app.get("/api/v1/settings")
def get_settings() -> dict[str, Any]:
    # Never return secret values through the local UI.
    from os import environ
    key_names = ("VIRUSTOTAL_API_KEY", "ABUSEIPDB_API_KEY", "OTX_API_KEY", "SHODAN_API_KEY", "CENSYS_API_ID")
    return {"local_data_path": str(storage.data_dir()),
            "configured_integrations": {name.removesuffix("_API_KEY").lower(): bool(environ.get(name)) for name in key_names}}
