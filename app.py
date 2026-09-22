import io
import uuid
import zipfile
from pathlib import Path

import pymupdf
from fontTools import agl
from fontTools.cffLib import CFFFontSet
from fontTools.ttLib import TTFont
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

app = FastAPI(title="PDF Editor")
STATIC = Path(__file__).parent / "static"
DOCS: dict[str, dict] = {}  # id -> {"name": str, "data": bytes}


# ---------- font handling ----------

STANDARD = ("helvetica", "arial", "times", "courier")
SERIF_HINTS = ("times", "georgia", "garamond", "cambria", "minion", "roman", "bookman", "palatino")


def base14_name(fontname: str, flags: int) -> str:
    # MuPDF's serif flag is unreliable, so family comes from the name only.
    n = fontname.lower()
    bold = bool(flags & 16) or "bold" in n or "black" in n or "heavy" in n
    italic = bool(flags & 2) or "italic" in n or "oblique" in n
    if flags & 8 or "mono" in n or "courier" in n or "consol" in n:
        fam = ("cour", "cobo", "coit", "cobi")
    elif "sans" not in n and any(k in n for k in SERIF_HINTS):
        fam = ("tiro", "tibo", "tiit", "tibi")
    else:
        fam = ("helv", "hebo", "heit", "hebi")
    return fam[(1 if bold else 0) + (2 if italic else 0)]


def norm_font(name: str) -> str:
    # "AAAAAA+Arial-BoldMT" and "Arial Bold MT" should compare equal
    return name.split("+")[-1].replace(" ", "").replace("-", "").replace(",", "").lower()


def glyphs_available(buf: bytes, ext: str, text: str) -> bool:
    """Embedded subsets only carry the glyphs the PDF used. Check the font's own tables, not MuPDF's lookup."""
    chars = {c for c in text if not c.isspace()}
    if ext in ("ttf", "otf", "ttc"):
        tt = TTFont(io.BytesIO(buf))
        if "cmap" not in tt:
            return False
        cmap = tt.getBestCmap() or {}
        return all(ord(c) in cmap for c in chars)
    if ext == "cff":
        cff = CFFFontSet()
        cff.decompile(io.BytesIO(buf), None)
        names = set(cff[0].charset)
        return all(any(agl.toUnicode(n) == c for n in names) for c in chars)
    return False


def font_for_span(doc: pymupdf.Document, page: pymupdf.Page, span: dict, text: str) -> tuple[pymupdf.Font, bool]:
    """Reuse the embedded font when it has every glyph we need; otherwise the nearest standard font."""
    wanted = span["font"]
    w = norm_font(wanted)
    for xref, _ext, _ftype, basefont, *_ in page.get_fonts(full=True):
        b = norm_font(basefont)
        if not (b == w or b.startswith(w) or w.startswith(b)):
            continue
        _name, ext, _ftype2, buf = doc.extract_font(xref)
        if not buf:
            continue
        try:
            if glyphs_available(buf, ext, text):
                return pymupdf.Font(fontbuffer=buf), True
        except Exception:
            pass
    fallback = base14_name(wanted, span["flags"])
    same_family = wanted.lower().startswith(STANDARD)  # Helvetica/Arial/Times/Courier: fallback is the same face
    return pymupdf.Font(fallback), same_family


def int_to_rgb(c: int) -> tuple[float, float, float]:
    return ((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255


# ---------- core edit ----------

def replace_span(doc: pymupdf.Document, page: pymupdf.Page, span: dict, new_text: str) -> bool:
    rect = pymupdf.Rect(span["bbox"])
    page.add_redact_annot(rect, fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    if not new_text:
        return True
    font, kept = font_for_span(doc, page, span, new_text)
    tw = pymupdf.TextWriter(page.rect)
    tw.append(pymupdf.Point(span["origin"]), new_text, font=font, fontsize=span["size"])
    tw.write_text(page, color=int_to_rgb(span["color"]))
    return kept


def page_spans(page: pymupdf.Page) -> list[dict]:
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                if not s["text"].strip():
                    continue
                out.append({
                    "text": s["text"], "bbox": list(s["bbox"]), "origin": list(s["origin"]),
                    "font": s["font"], "size": s["size"], "color": s["color"], "flags": s["flags"],
                })
    return out


def open_doc(doc_id: str) -> pymupdf.Document:
    if doc_id not in DOCS:
        raise HTTPException(404, "document not found")
    return pymupdf.open(stream=DOCS[doc_id]["data"], filetype="pdf")


def save_doc(doc_id: str, doc: pymupdf.Document) -> None:
    DOCS[doc_id]["data"] = doc.tobytes(garbage=3, deflate=True)
    doc.close()


# ---------- routes ----------

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.post("/upload")
async def upload(files: list[UploadFile] = File(...)):
    result = []
    for f in files:
        data = await f.read()
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
        except Exception:
            raise HTTPException(400, f"{f.filename} is not a readable PDF")
        doc_id = uuid.uuid4().hex[:10]
        DOCS[doc_id] = {"name": f.filename, "data": data}
        result.append({"id": doc_id, "name": f.filename, "pages": doc.page_count})
        doc.close()
    return result


@app.get("/doc/{doc_id}/page/{n}.png")
def page_png(doc_id: str, n: int, scale: float = 1.5):
    doc = open_doc(doc_id)
    pix = doc[n].get_pixmap(matrix=pymupdf.Matrix(scale, scale))
    doc.close()
    return Response(pix.tobytes("png"), media_type="image/png")


@app.get("/doc/{doc_id}/page/{n}/spans")
def spans(doc_id: str, n: int):
    doc = open_doc(doc_id)
    page = doc[n]
    data = {"width": page.rect.width, "height": page.rect.height, "spans": page_spans(page)}
    doc.close()
    return data


class Edit(BaseModel):
    page: int
    span: dict
    text: str


@app.post("/doc/{doc_id}/edit")
def edit(doc_id: str, e: Edit):
    doc = open_doc(doc_id)
    kept = replace_span(doc, doc[e.page], e.span, e.text)
    save_doc(doc_id, doc)
    return {"font_preserved": kept}


class Bulk(BaseModel):
    ids: list[str]
    find: str
    replace: str
    case_sensitive: bool = True


@app.post("/bulk")
def bulk(b: Bulk):
    if not b.find:
        raise HTTPException(400, "find text is empty")
    report = []
    for doc_id in b.ids:
        doc = open_doc(doc_id)
        hits, kept = 0, 0
        for page in doc:
            for s in page_spans(page):
                hay, needle = (s["text"], b.find) if b.case_sensitive else (s["text"].lower(), b.find.lower())
                if needle not in hay:
                    continue
                if b.case_sensitive:
                    new = s["text"].replace(b.find, b.replace)
                else:
                    new, i, lo = "", 0, s["text"].lower()
                    while (j := lo.find(needle, i)) != -1:
                        new += s["text"][i:j] + b.replace
                        i = j + len(needle)
                    new += s["text"][i:]
                hits += 1
                kept += replace_span(doc, page, s, new)
        save_doc(doc_id, doc)
        report.append({"id": doc_id, "name": DOCS[doc_id]["name"], "replaced": hits, "font_preserved": kept})
    return report


@app.get("/doc/{doc_id}/download")
def download(doc_id: str):
    if doc_id not in DOCS:
        raise HTTPException(404, "document not found")
    d = DOCS[doc_id]
    return Response(d["data"], media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{d["name"]}"'})


@app.get("/download-all")
def download_all(ids: str):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for doc_id in ids.split(","):
            if doc_id in DOCS:
                z.writestr(DOCS[doc_id]["name"], DOCS[doc_id]["data"])
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="edited-pdfs.zip"'})


@app.delete("/doc/{doc_id}")
def remove(doc_id: str):
    DOCS.pop(doc_id, None)
    return {"ok": True}
