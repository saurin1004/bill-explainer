"""HTTP API.

Uploads are read into memory and never written to disk. Responses carry
Cache-Control: no-store. The LLM extractor is not wired in yet: without one,
/api/analyze returns 503, and /api/demo runs the pipeline on synthetic documents.
"""

from __future__ import annotations

import logging
import os
import uuid
from importlib import resources
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .checks import run_checks
from .extract import ALLOWED_MEDIA_TYPES, Extraction, ExtractionError, Extractor, Usage
from .flags import Flag, FlagKind
from .privacy import RedactingFilter, forget, identifiers, remember
from .schema import Document, DocumentKind
from .synthetic import generate, render_text

log = logging.getLogger("bill_explainer")
log.addFilter(RedactingFilter())

DISCLAIMER = (
    "This tool explains bills and suggests questions to ask. It is not legal, medical "
    "or financial advice. Check anything important with your provider or insurer."
)
PRIVACY_NOTICE = (
    "Uploaded documents are processed in memory and not stored. Extraction sends the "
    "document to a model provider. Names and ID numbers are removed from logs. Cover "
    "anything you do not want to share before uploading."
)


class LowConfidence(BaseModel):
    document: DocumentKind
    line_id: str
    fields: list[str]


class Analysis(BaseModel):
    request_id: str
    documents: list[Document]
    flags: list[Flag]
    low_confidence: list[LowConfidence]
    cost_usd: float
    input_tokens: int
    output_tokens: int
    disclaimer: str = DISCLAIMER


def _max_upload_bytes() -> int:
    return int(float(os.getenv("MAX_UPLOAD_MB", "10")) * 1024 * 1024)


def analyze(extractions: list[Extraction], request_id: str) -> Analysis:
    docs = {e.document.kind: e.document for e in extractions}
    flags = run_checks(bill=docs.get(DocumentKind.BILL), eob=docs.get(DocumentKind.EOB))
    low = [
        LowConfidence(document=d.kind, line_id=li.line_id, fields=li.confidence.low())
        for d in docs.values()
        for li in d.line_items
        if li.confidence.low()
    ]
    usage = Usage(
        input_tokens=sum(e.usage.input_tokens for e in extractions),
        output_tokens=sum(e.usage.output_tokens for e in extractions),
        cost_usd=sum(e.usage.cost_usd for e in extractions),
    )
    return Analysis(
        request_id=request_id,
        # The user's own identifiers are not echoed back or kept anywhere.
        documents=[d.without_identifiers() for d in docs.values()],
        flags=flags,
        low_confidence=low,
        cost_usd=round(usage.cost_usd, 6),
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
    )


def create_app(extractor: Extractor | None = None) -> FastAPI:
    app = FastAPI(title="bill-explainer")

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        forget()
        try:
            response = await call_next(request)
        finally:
            forget()
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return resources.files("bill_explainer").joinpath("static/index.html").read_text()

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "extractor": extractor is not None}

    @app.get("/api/notice")
    def notice() -> dict:
        return {"disclaimer": DISCLAIMER, "privacy": PRIVACY_NOTICE}

    async def _read(upload: UploadFile | None, text: str | None) -> tuple[bytes, str] | None:
        if upload is not None and upload.filename:
            media_type = (upload.content_type or "").split(";")[0].strip()
            if media_type not in ALLOWED_MEDIA_TYPES:
                raise HTTPException(415, f"unsupported file type {media_type or 'unknown'}")
            limit = _max_upload_bytes()
            content = await upload.read(limit + 1)
            if len(content) > limit:
                raise HTTPException(413, "file too large")
            if not content:
                raise HTTPException(400, "empty file")
            return content, media_type
        if text and text.strip():
            content = text.encode()
            if len(content) > _max_upload_bytes():
                raise HTTPException(413, "text too large")
            return content, "text/plain"
        return None

    @app.post("/api/analyze", response_model=Analysis)
    async def analyze_upload(
        bill: Annotated[UploadFile | None, File()] = None,
        eob: Annotated[UploadFile | None, File()] = None,
        bill_text: Annotated[str | None, Form()] = None,
        eob_text: Annotated[str | None, Form()] = None,
    ) -> Analysis:
        inputs = {
            DocumentKind.BILL: await _read(bill, bill_text),
            DocumentKind.EOB: await _read(eob, eob_text),
        }
        inputs = {k: v for k, v in inputs.items() if v is not None}
        if not inputs:
            raise HTTPException(400, "send a bill, an EOB, or both, as a file or as text")
        if extractor is None:
            raise HTTPException(503, "document extraction is not configured on this server")
        request_id = uuid.uuid4().hex[:12]
        extractions = []
        for kind, (content, media_type) in inputs.items():
            try:
                extraction = extractor.extract(content, media_type, kind)
            except ExtractionError as exc:
                log.warning("request %s: extraction failed for %s: %s", request_id, kind, exc)
                raise HTTPException(422, f"could not read the {kind}") from exc
            remember(identifiers(extraction.document))
            extractions.append(extraction)
        result = analyze(extractions, request_id)
        log.info(
            "request %s: kinds=%s lines=%d flags=%s cost_usd=%.6f",
            request_id,
            ",".join(sorted(inputs)),
            sum(len(e.document.line_items) for e in extractions),
            ",".join(f.kind for f in result.flags) or "none",
            result.cost_usd,
        )
        return result

    @app.get("/api/demo/{seed}")
    def demo(seed: int, errors: str = "") -> dict:
        """Run the pipeline on a synthetic bill/EOB pair. errors: comma-separated kinds."""
        try:
            kinds = [FlagKind(e) for e in errors.split(",") if e]
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        sc = generate(seed, kinds)
        result = analyze([Extraction(sc.bill), Extraction(sc.eob)], f"demo-{seed}")
        return {
            "bill_text": render_text(sc.bill),
            "eob_text": render_text(sc.eob),
            "analysis": result.model_dump(mode="json"),
        }

    return app


app = create_app()
