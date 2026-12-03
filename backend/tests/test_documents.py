import io
import uuid
import zipfile

import docx
import pymupdf
import pytest
from sqlalchemy import text

from tests.fakes import FINISHED
from tests.test_evidence import assert_traceable, get_evidence, prose
from tests.test_planner import objective
from tests.test_workflow import QUERY, TaskSearch, run


@pytest.fixture
def search():
    return TaskSearch()


def pdf(*pages, password=None):
    doc = pymupdf.open()
    for body in pages:
        doc.new_page().insert_textbox((50, 50, 550, 800), body, fontsize=10)
    options = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password} if password else {}
    return doc.tobytes(**options)


def word(*paragraphs):
    doc = docx.Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Cell one", "Cell two"
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


async def upload(client, name, data):
    return await client.post("/api/documents/upload", files={"file": (name, data)})


async def ask(client, llm, ids, **config):
    llm.responses["ResearchPlan"] = {
        "topic": "T", "objectives": [objective(1, search_query="solar panels efficiency", topic="Solar",
                                               question="solar panels efficiency"), objective(2)]}  # fmt: skip
    body = {"query": QUERY, "research_depth": "quick", "document_ids": ids} | config
    return await client.post("/api/research", json=body)


async def test_pdf_upload(client, tmp_path):
    response = await upload(client, "Report.pdf", pdf(prose(5), prose(5)))
    assert response.status_code == 201, response.text
    doc = response.json()
    assert doc["filename"] == "Report.pdf" and doc["page_count"] == 2
    assert [d["id"] for d in (await client.get("/api/documents")).json()] == [doc["id"]]
    assert [f.name for f in (tmp_path / "documents").iterdir()] == [f"{doc['id']}.pdf"]


@pytest.mark.parametrize("name,data", [("a.docx", word(prose(5))), ("a.txt", prose(5).encode()),
                                       ("a.md", ("# T\n" + prose(5)).encode())])  # fmt: skip
async def test_other_types(client, name, data):
    response = await upload(client, name, data)
    assert response.status_code == 201 and response.json()["page_count"] is None


async def test_docx_tables_are_read(client, app):
    await upload(client, "a.docx", word(prose(3)))
    async with app.state.engine.connect() as c:
        body = await c.scalar(text("SELECT extracted_text FROM documents"))
    assert "Cell one | Cell two" in body


def bomb():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * (101 * 1024 * 1024))
    return out.getvalue()


@pytest.mark.parametrize(
    "name,data,message",
    [
        ("a.exe", b"MZ", "Upload a PDF"),
        ("noextension", b"text", "Upload a PDF"),
        ("a.pdf", b"not a pdf", "not a valid PDF"),
        ("a.pdf", b"%PDF-1.7 broken", "damaged"),
        ("a.docx", b"plain", "not a valid DOCX"),
        ("a.docx", b"PK\x03\x04 broken", "damaged"),
        ("a.docx", bomb(), "too large when unpacked"),
        ("a.txt", b"\x00\x01binary", "not a valid TXT"),
        ("a.txt", b"\xff\xfe bad", "UTF-8"),
        ("a.txt", b"", "No readable text"),
        ("a.pdf", pdf(""), "No readable text"),
        ("a.pdf", pdf(prose(5), password="x"), "password"),
    ],
)
async def test_bad_files_are_refused_and_not_kept(client, tmp_path, name, data, message):
    response = await upload(client, name, data)
    assert response.status_code == 422 and message in response.json()["detail"]
    folder = tmp_path / "documents"
    assert not folder.exists() or not list(folder.iterdir())
    assert (await client.get("/api/documents")).json() == []


async def test_oversized_upload_is_refused_before_reading(client):
    response = await upload(client, "a.txt", b"x" * (21 * 1024 * 1024))
    assert response.status_code == 413


async def test_upload_needs_a_stated_size(client):
    async def body():
        yield b"--x\r\n"

    response = await client.post(
        "/api/documents/upload",
        content=body(),
        headers={"content-type": "multipart/form-data; boundary=x"},
    )
    assert response.status_code == 411


@pytest.mark.parametrize("name", ["../../evil.txt", "..\\..\\evil.txt", "C:\\x\\evil.txt"])
async def test_filenames_cannot_choose_a_path(client, tmp_path, name):
    response = await upload(client, name, prose(5).encode())
    assert response.json()["filename"] == "evil.txt"
    assert [f.name for f in (tmp_path / "documents").iterdir()] == [f"{response.json()['id']}.txt"]


async def test_same_file_is_stored_once(client, tmp_path):
    first = await upload(client, "a.txt", prose(5).encode())
    second = await upload(client, "b.txt", prose(5).encode())
    assert second.status_code == 200 and second.json()["id"] == first.json()["id"]
    assert len(list((tmp_path / "documents").iterdir())) == 1


async def test_foreign_site_cannot_upload(client):
    response = await client.post(
        "/api/documents/upload",
        files={"file": ("a.txt", prose(5).encode())},
        headers={"origin": "https://evil.example"},
    )
    assert response.status_code == 403


async def test_delete(client, llm, tmp_path):
    doc = (await upload(client, "a.txt", prose(5).encode())).json()["id"]
    assert (await client.delete(f"/api/documents/{uuid.uuid4()}")).status_code == 404
    other = (await upload(client, "b.txt", prose(6).encode())).json()["id"]
    assert (await ask(client, llm, [other])).status_code == 201
    assert (await client.delete(f"/api/documents/{other}")).status_code == 409
    assert (await client.delete(f"/api/documents/{doc}")).status_code == 204
    assert [f.stem for f in (tmp_path / "documents").iterdir()] == [other]


async def test_request_validation(client, llm):
    assert (await ask(client, llm, [], include_web=False)).status_code == 422
    assert (await ask(client, llm, [str(uuid.uuid4())])).status_code == 422
    assert (await client.get("/api/research")).json() == []


async def test_document_only_research_gives_page_level_evidence(client, app, llm, search):
    data = pdf(prose(8, "gardening tips"), prose(8, "solar panels efficiency"))
    doc = (await upload(client, "Energy.pdf", data)).json()["id"]
    pid = (await ask(client, llm, [doc], include_web=False)).json()["id"]
    activity = await run(client, app, pid)
    assert activity["status"] in FINISHED and search.order == []
    names = [r["agent_name"] for r in activity["runs"]]
    assert "document_researcher" in names and "web_researcher" not in names
    claims = [c for t in await get_evidence(client, pid) for c in t["claims"]]
    item = claims[0]["evidence"][0]
    assert item["page_number"] in (1, 2) and item["url"] is None
    assert item["source_title"] == "Energy.pdf"
    assert {e["page_number"] for c in claims for e in c["evidence"]} & {2}
    await assert_traceable(app)


async def test_documents_and_web_together(client, app, llm, search):
    doc = (await upload(client, "a.txt", prose(8, "solar panels efficiency").encode())).json()["id"]
    pid = (await ask(client, llm, [doc])).json()["id"]
    await run(client, app, pid)
    kinds = {s["source_type"] for s in (await client.get(f"/api/research/{pid}/sources")).json()}
    assert kinds == {"document", "web"}
    await run(client, app, pid)  # attaching again must not duplicate it
    rows = (await client.get(f"/api/research/{pid}/sources")).json()
    assert [r["source_type"] for r in rows].count("document") == 1


async def test_failed_web_search_still_uses_documents(client, app, llm, search):
    from app.tools.base import SearchError

    for q in ("solar panels efficiency", "query 2"):
        search.by_query[q] = SearchError("no credits")
    doc = (await upload(client, "a.txt", prose(8, "solar panels efficiency").encode())).json()["id"]
    activity = await run(client, app, (await ask(client, llm, [doc])).json()["id"])
    assert activity["status"] in FINISHED and "did not complete" in activity["error"]


async def test_irrelevant_document_fails_clearly(client, app, llm):
    doc = (await upload(client, "a.txt", prose(8, "offtopic").encode())).json()["id"]
    pid = (await ask(client, llm, [doc], include_web=False)).json()["id"]
    activity = await run(client, app, pid)
    assert activity["status"] == "failed" and "Nothing relevant" in activity["error"]
