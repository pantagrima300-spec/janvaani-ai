import hashlib
import io
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import rag
from app.ai.chunking import chunk_text
from app.ai.embeddings import EmbedderUnavailable, get_embedder
from app.ai.llm import LLM, LLMUnavailable, get_llm
from app.api.deps import client_ip, get_current_user, require_permission
from app.api.drafts import make_draft, resolve_district
from app.core.config import get_settings
from app.core.db import get_db
from app.models.draft import DraftFormat
from app.models.knowledge import Chunk, Document
from app.core.permissions import Perm
from app.models.user import User
from app.schemas.drafts import DraftOut
from app.services import appsettings, audit, usage

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
operator = require_permission(Perm.OPERATIONS)


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    source_ref: str | None
    language: str
    district_id: int | None


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)


class SearchHit(BaseModel):
    document_id: int
    title: str
    source_ref: str | None
    chunk_id: int
    score: float
    above_threshold: bool
    text: str


class GenerateIn(BaseModel):
    topic: str = Field(min_length=5, max_length=1000)
    format: DraftFormat
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}$")
    district_id: int | None = None


class GenerateOut(BaseModel):
    draft: DraftOut
    model: str


def get_llm_dep(db: Session = Depends(get_db)) -> LLM:  # a dependency so tests can substitute a stub
    try:
        return get_llm(appsettings.ai_overrides(db))
    except LLMUnavailable as e:
        raise HTTPException(503, str(e))


def _extract_text(name: str, data: bytes) -> str:
    n = name.lower()
    if n.endswith((".txt", ".md")):
        if b"\x00" in data[:8192]:
            raise HTTPException(422, "File looks binary, not text")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(422, "Text files must be UTF-8 encoded")
    if n.endswith(".pdf"):
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError

        if not data.lstrip()[:5] == b"%PDF-":  # extension alone is not trusted
            raise HTTPException(422, "File does not look like a PDF")

        try:
            return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
        except (PyPdfError, ValueError, KeyError) as e:
            raise HTTPException(422, f"Could not read PDF: {type(e).__name__}")
    raise HTTPException(415, "Only .pdf, .txt and .md files are supported")


@router.get("/status")
def status(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_settings()
    emb = get_embedder()
    total = db.scalar(select(func.count(Chunk.id))) or 0
    current = db.scalar(select(func.count(Chunk.id)).where(Chunk.embedding_model == emb.name)) or 0
    return {
        "embedder": emb.name, "semantic": not emb.name.startswith("hashing"), "min_score": rag.min_score(),
        "llm_provider": appsettings.effective_ai(db)["llm_provider"], "documents": db.scalar(select(func.count(Document.id))) or 0,
        "chunks": total, "chunks_needing_reindex": total - current,
    }


@router.post("/documents", response_model=DocumentOut, status_code=201)
async def upload_document(request: Request, file: UploadFile = File(...), title: str = Form(..., min_length=3, max_length=300),
                          source_ref: str | None = Form(None, max_length=300), language: str = Form("en", pattern=r"^[a-z]{2,3}$"),
                          district_id: int | None = Form(None), user: User = Depends(operator), db: Session = Depends(get_db)):
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File exceeds {get_settings().max_upload_mb} MB")
    district_id = resolve_district(db, user, district_id)
    text = _extract_text(file.filename or "", data).strip()
    if not text:
        raise HTTPException(422, "No extractable text (scanned PDFs need OCR, which is not implemented)")
    sha = hashlib.sha256(data).hexdigest()
    if db.scalar(select(Document.id).where(Document.sha256 == sha)):
        raise HTTPException(409, "This exact file is already in the knowledge base")
    pieces = chunk_text(text)
    emb = get_embedder()
    try:
        vecs = emb.embed(pieces)
    except EmbedderUnavailable as e:
        raise HTTPException(503, str(e))
    doc = Document(title=title, source_ref=source_ref, language=language, district_id=district_id,
                   sha256=sha, uploaded_by=user.id)
    doc.chunks = [Chunk(position=i, text=t, embedding=v.astype("float32").tobytes(), embedding_model=emb.name)
                  for i, (t, v) in enumerate(zip(pieces, vecs))]
    db.add(doc)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This exact file is already in the knowledge base")
    audit.record(db, "kb.document_add", user.id, "document", doc.id, client_ip(request),
                 {"title": title, "chunks": len(pieces), "embedder": emb.name, "district_id": district_id})
    db.commit()
    return doc


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(Document).order_by(Document.id.desc())
    if user.district_id is not None:
        q = q.where(or_(Document.district_id.is_(None), Document.district_id == user.district_id))
    return db.scalars(q).all()


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int, request: Request, user: User = Depends(require_permission(Perm.SYSTEM_ADMIN)),
                    db: Session = Depends(get_db)):
    doc = db.get(Document, doc_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    audit.record(db, "kb.document_delete", user.id, "document", doc.id, client_ip(request),
                 {"title": doc.title, "sha256": doc.sha256})
    db.delete(doc)  # drafts keep their stored citation excerpts, so approved text stays traceable
    db.commit()


@router.post("/search", response_model=list[SearchHit])
def search(body: SearchIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        with usage.track(db, "search", user.id):
            hits = rag.search(db, user, body.query, body.top_k)
    except EmbedderUnavailable as e:
        raise HTTPException(503, str(e))
    floor = rag.min_score()
    return [SearchHit(document_id=h.document.id, title=h.document.title, source_ref=h.document.source_ref,
                      chunk_id=h.chunk.id, score=round(h.score, 4), above_threshold=h.score >= floor, text=h.chunk.text)
            for h in hits]


@router.post("/generate", response_model=GenerateOut, status_code=201, dependencies=[Depends(appsettings.feature("generation"))])
def generate(body: GenerateIn, request: Request, user: User = Depends(require_permission(Perm.DRAFT_WRITE)),
             db: Session = Depends(get_db), llm: LLM = Depends(get_llm_dep)):
    """Creates a normal `draft` (never auto-published) whose citations are stored in `sources`."""
    resolve_district(db, user, body.district_id)  # fail fast before spending an LLM call
    refusal = None
    try:
        with usage.track(db, "generate", user.id, provider=llm.name) as info:
            try:
                text, sources = rag.generate(db, user, llm, body.topic, body.format.value, body.language)
                info["units"] = len(text)
            except rag.GroundingError as e:  # a correct refusal, not a system error: metered as ok
                refusal = e
    except (LLMUnavailable, EmbedderUnavailable) as e:
        raise HTTPException(503, str(e))
    if refusal is not None:
        audit.record(db, "kb.generate_refused", user.id, None, None, client_ip(request),
                     {"topic": body.topic[:200], "reason": str(refusal)})
        db.commit()
        raise HTTPException(422, str(refusal))
    d = make_draft(db, user, client_ip(request), title=body.topic[:300], body=text, format=body.format,
                   language=body.language, district_id=body.district_id, sources=sources,
                   audit_extra={"generated_by": llm.name, "source_documents": [s["document_id"] for s in sources]})
    return GenerateOut(draft=d, model=llm.name)
