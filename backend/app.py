import json
import os
import sqlite3
import uuid
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import httpx
import pymupdf
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .analysis_tools import difference, extract
from .assistant import draft_question
from .demo import FIXTURES, make_pdf
from .engine import compare

DATA = Path(os.environ.get('PLOTLINE_DATA', Path(__file__).parent / 'data')).resolve()
ROLES = {'baseline', 'revised', 'road', 'utility', 'supporting', 'reply'}
MAX_BYTES = 20 * 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def database():
    connection = sqlite3.connect(DATA / 'plotline.sqlite3')
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def audit(db, project, action, detail):
    db.execute('INSERT INTO events VALUES (?, ?, ?, ?, ?)', (uuid.uuid4().hex, project, action, detail, now()))


def require_project(db, project):
    if not db.execute('SELECT id FROM projects WHERE id=?', (project,)).fetchone():
        raise HTTPException(404, 'Project not found.')


def read_documents(db, project):
    rows = db.execute('SELECT * FROM documents WHERE project_id=? ORDER BY created_at', (project,)).fetchall()
    return [{**dict(row), 'pages': json.loads(row['pages'])} for row in rows]


def store_document(db, project, name, role, content):
    doc_id = uuid.uuid4().hex
    try:
        with pymupdf.open(stream=content, filetype='pdf') as pdf:
            if pdf.is_encrypted or pdf.page_count == 0 or pdf.page_count > 200:
                raise ValueError('Use an unencrypted PDF with 1 to 200 pages.')
            extracted = [extract(page) for page in pdf]
            pages = [text for text, method in extracted]
    except Exception as error:
        raise HTTPException(422, 'PDF could not be read. Use an unencrypted PDF with 1 to 200 pages.') from error
    if role in ('baseline', 'revised') and db.execute('SELECT id FROM documents WHERE project_id=? AND role=?', (project, role)).fetchone():
        raise HTTPException(409, f'This project already has a {role} plan. Create a new project for another comparison.')
    (DATA / f'{doc_id}.pdf').write_bytes(content)
    db.execute('INSERT INTO documents VALUES (?, ?, ?, ?, ?, ?)', (doc_id, project, name[:180], role, json.dumps(pages), now()))
    audit(db, project, 'Document added', f'{name} · {role}')
    for number, (_, method) in enumerate(extracted, 1):
        if method != "pdf":
            audit(db, project, "Page extraction", f"{name}, page {number}: {method}")
    return doc_id


def initialize():
    DATA.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, name TEXT, location TEXT, demo INTEGER, created_at TEXT, analysis TEXT);
        CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, project_id TEXT, name TEXT, role TEXT, pages TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS findings (id TEXT PRIMARY KEY, project_id TEXT, finding_key TEXT, payload TEXT, status TEXT, reply_id TEXT, note TEXT, updated_at TEXT, UNIQUE(project_id, finding_key));
        CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, project_id TEXT, action TEXT, detail TEXT, created_at TEXT);
        ''')
        if not db.execute('SELECT id FROM projects LIMIT 1').fetchone():
            project = uuid.uuid4().hex
            db.execute('INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?)', (project, 'Al Safa Residences', 'Dubai · Fictional project', 1, now(), '{}'))
            audit(db, project, 'Sample project created', 'All project data and drawings are fictional.')
            for role, title, lines, side in FIXTURES:
                path = DATA / 'sample-temp.pdf'
                make_pdf(path, title, lines, side)
                store_document(db, project, title + '.pdf', role, path.read_bytes())
                path.unlink()
            run_review(db, project)


def run_review(db, project):
    try:
        result = compare(read_documents(db, project))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    for finding in result['findings']:
        # Idempotent reruns preserve human decisions, never auto-clear existing findings.
        db.execute('INSERT OR IGNORE INTO findings VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   (uuid.uuid4().hex, project, finding['key'], json.dumps(finding), 'open', None, '', now()))
    summary = {k: v for k, v in result.items() if k != 'findings'}
    summary['reviewed_at'] = now()
    db.execute('UPDATE projects SET analysis=? WHERE id=?', (json.dumps(summary), project))
    audit(db, project, 'Review completed', f"{len(result['findings'])} potential mismatches identified by text rules; human review required.")
    return summary


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(title='Plotline API', version='0.1.0', lifespan=lifespan)


@app.middleware('http')
async def local_origin(request: Request, call_next):
    origin = request.headers.get('origin')
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and origin and origin != os.environ.get('PLOTLINE_WEB_ORIGIN') and origin not in ('http://127.0.0.1:5173', 'http://localhost:5173', 'http://127.0.0.1:8000', 'http://localhost:8000', 'http://127.0.0.1:8001'):
        return JSONResponse({'detail': 'This local prototype accepts requests from its own interface only.'}, 403)
    return await call_next(request)


@app.get('/api/projects')
def list_projects():
    with database() as db:
        return [dict(row) for row in db.execute('SELECT id,name,location,demo,created_at FROM projects ORDER BY created_at')]


class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    location: str = Field(default='Dubai', max_length=120)


@app.post('/api/projects', status_code=201)
def new_project(body: NewProject):
    if not body.name.strip():
        raise HTTPException(422, 'Enter a project name.')
    project = uuid.uuid4().hex
    with database() as db:
        db.execute('INSERT INTO projects VALUES (?, ?, ?, ?, ?, ?)', (project, body.name.strip(), body.location, 0, now(), '{}'))
        audit(db, project, 'Project created', body.name.strip())
    return {'id': project}


@app.get('/api/projects/{project}')
def project_detail(project: str):
    with database() as db:
        require_project(db, project)
        row = dict(db.execute('SELECT * FROM projects WHERE id=?', (project,)).fetchone())
        row['analysis'] = json.loads(row['analysis'])
        row['documents'] = [{k: v for k, v in d.items() if k != 'pages'} | {'page_count': len(d['pages']), 'has_text': all(bool(p.strip()) for p in d['pages'])} for d in read_documents(db, project)]
        row['findings'] = [{**json.loads(r['payload']), **{k: r[k] for k in ('id', 'status', 'reply_id', 'note', 'updated_at')}} for r in db.execute('SELECT * FROM findings WHERE project_id=? ORDER BY updated_at,id', (project,))]
        row['events'] = [dict(r) for r in db.execute('SELECT * FROM events WHERE project_id=? ORDER BY created_at DESC', (project,))]
        return row


@app.post('/api/projects/{project}/documents', status_code=201)
async def upload_document(project: str, role: str = Form(...), file: UploadFile = File(...)):
    if role not in ROLES:
        raise HTTPException(422, 'Choose a supported document role.')
    content = await file.read(MAX_BYTES + 1)
    await file.close()
    if len(content) > MAX_BYTES:
        raise HTTPException(413, 'PDF must be 20 MB or smaller.')
    with database() as db:
        require_project(db, project)
        doc_id = store_document(db, project, Path(file.filename or 'Document.pdf').name, role, content)
    return {'id': doc_id}


@app.get('/api/documents/{document}/file')
def document_file(document: str):
    with database() as db:
        row = db.execute('SELECT name FROM documents WHERE id=?', (document,)).fetchone()
    if not row:
        raise HTTPException(404, 'Document not found.')
    return FileResponse(DATA / f'{document}.pdf', media_type='application/pdf', filename=row['name'], content_disposition_type='inline')


@app.post('/api/projects/{project}/review')
def review_project(project: str):
    with database() as db:
        require_project(db, project)
        return run_review(db, project)


@app.get('/api/documents/{document}/pages/{page}')
def render_page(document: str, page: int):
    with database() as db:
        row = db.execute('SELECT pages FROM documents WHERE id=?', (document,)).fetchone()
    if not row:
        raise HTTPException(404, 'Document not found.')
    if page < 1 or page > len(json.loads(row['pages'])):
        raise HTTPException(404, 'Page not found.')
    with pymupdf.open(DATA / f'{document}.pdf') as pdf:
        source = pdf[page - 1]
        scale = min(2.0, 1600 / max(source.rect.width, source.rect.height, 1))
        pixmap = source.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        return Response(pixmap.tobytes('png'), media_type='image/png', headers={'Cache-Control': 'private, max-age=3600'})


class Decision(BaseModel):
    status: Literal['open', 'resolved']
    reply_id: str | None = None
    note: str = Field(min_length=8, max_length=2000)
    confirmed: bool = False


@app.patch('/api/projects/{project}/findings/{finding}')
def decide(project: str, finding: str, body: Decision):
    if len(body.note.strip()) < 8:
        raise HTTPException(422, 'Add a meaningful review note (at least 8 characters).')
    with database() as db:
        require_project(db, project)
        if not db.execute('SELECT id FROM findings WHERE id=? AND project_id=?', (finding, project)).fetchone():
            raise HTTPException(404, 'Finding not found.')
        if body.status == 'resolved':
            if not body.confirmed:
                raise HTTPException(422, 'Engineer confirmation is required.')
            if not db.execute("SELECT id FROM documents WHERE id=? AND project_id=? AND role='reply'", (body.reply_id, project)).fetchone():
                raise HTTPException(422, 'Select a reply document from this project as resolution evidence.')
        db.execute('UPDATE findings SET status=?,reply_id=?,note=?,updated_at=? WHERE id=?', (body.status, body.reply_id if body.status == 'resolved' else None, body.note.strip(), now(), finding))
        audit(db, project, 'Finding resolved' if body.status == 'resolved' else 'Finding reopened', f'{finding[:8]} · {body.note.strip()}')
    return {'ok': True}


@app.post('/api/projects/{project}/sample-reply', status_code=201)
def sample_reply(project: str):
    with database() as db:
        require_project(db, project)
        if not db.execute('SELECT demo FROM projects WHERE id=?', (project,)).fetchone()['demo']:
            raise HTTPException(422, 'Sample replies are only available in the fictional project.')
        path = DATA / f'{uuid.uuid4().hex}.pdf'
        make_pdf(path, 'Simulated roads team reply', ['SIMULATED RESPONSE - NOT AN AUTHORITY APPROVAL', 'Road drawing R-201 has been coordinated to A-101 revision B.', 'The driveway is shown on the right side in the revised road drawing.', 'This reply concerns the road item only. Utility review is not addressed.'])
        try:
            document = store_document(db, project, 'Simulated roads reply.pdf', 'reply', path.read_bytes())
        finally:
            path.unlink(missing_ok=True)
    return {'id': document}


@app.get('/api/projects/{project}/export')
def export_checklist(project: str):
    data = project_detail(project)
    return JSONResponse(data, headers={'Content-Disposition': 'attachment; filename="plotline-review.json"'})


@app.post('/api/projects/{project}/next-revision', status_code=201)
def next_revision(project: str):
    with database() as db:
        require_project(db, project)
        source = db.execute("SELECT name, location FROM projects WHERE id=?", (project,)).fetchone()
        documents = read_documents(db, project)
        if not any(d["role"] == "revised" for d in documents):
            raise HTTPException(422, "Upload a revised plan before starting a new comparison.")
        target = uuid.uuid4().hex
        db.execute("INSERT INTO projects VALUES (?, ?, ?, 0, ?, '{}')",
                   (target, source["name"] + " · next revision", source["location"], now()))
        audit(db, target, "Revision comparison created", f"Previous project: {project}")
        for document in documents:
            if document["role"] in ("baseline", "reply"):
                continue
            role = "baseline" if document["role"] == "revised" else document["role"]
            store_document(db, target, document["name"], role, (DATA / (document["id"] + ".pdf")).read_bytes())
        audit(db, project, "Next revision started", f"New project: {target}")
    return {"id": target}


@app.get('/api/projects/{project}/difference/{page}')
def plan_difference(project: str, page: int):
    with database() as db:
        require_project(db, project)
        plans = {r['role']: DATA / (r['id'] + '.pdf') for r in db.execute(
            "SELECT role,id FROM documents WHERE project_id=? AND role IN ('baseline','revised')", (project,)
        )}
    if len(plans) != 2:
        raise HTTPException(422, 'Upload both plans first.')
    try:
        return Response(difference(plans['baseline'], plans['revised'], page), media_type='image/png')
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post('/api/projects/{project}/findings/{finding}/question')
def question(project: str, finding: str):
    with database() as db:
        row = db.execute("SELECT payload FROM findings WHERE project_id=? AND id=?", (project, finding)).fetchone()
    if not row:
        raise HTTPException(404, "Finding not found.")
    try:
        return draft_question(json.loads(row["payload"]))
    except (httpx.HTTPError, KeyError, ValueError) as error:
        raise HTTPException(503, "Local model unavailable. Start Ollama and install the model specified in the setup guide.") from error


DIST = Path(__file__).resolve().parents[1] / 'frontend' / 'dist'
if DIST.exists():
    app.mount('/', StaticFiles(directory=DIST, html=True), name='frontend')
