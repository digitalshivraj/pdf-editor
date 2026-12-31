# PDF Editor

Change a name, a date or a price across a hundred PDFs in one go, and the text still looks like the original.

This tool edits text inside any PDF while keeping the font, size, colour and position. Click a line on the page to edit it, or run one find-and-replace across many files and download them all as a zip. Paid PDF sites charge for this and most of them swap your font. This one runs on your own computer, so the files stay with you.

**Good for:** offer letters, certificates, invoices, price lists and agreements, where the same detail changes in many files.

## Run locally (Windows)

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --reload
```

Open http://127.0.0.1:8000

## Deploy (Hetzner, Hyonix, any VPS with Docker)

```
docker build -t pdf-editor .
docker run -d --restart unless-stopped -p 8000:8000 pdf-editor
```

Put Caddy or Nginx in front for HTTPS. Add authentication before exposing it publicly; the app has none.

Railway and Render also work: point them at this repo, they detect the Dockerfile. Vercel does not fit (PyMuPDF is too large for serverless and files are held in memory).

## How font preservation works

1. Every text run (span) is read with its font name, size, colour and baseline origin.
2. On edit, the old run is redacted (text only; graphics and images are untouched).
3. The font embedded in the PDF is extracted and checked with fontTools for every character of the new text. If all glyphs exist, that exact font is reused.
4. If the embedded subset lacks a glyph (subsets only contain characters the document already used), the nearest standard font is used instead: Helvetica, Times or Courier, bold and italic matched. The UI tells you which happened.
5. Standard-font text (Helvetica, Arial, Times, Courier) always keeps its face.

## Limits

- Scanned PDFs (text as image) have nothing to edit. No OCR.
- Bulk find matches inside a single run. It will not match a phrase that spans a font change or a line break.
- Replacing text with something much longer can overlap the next word; the tool does not reflow.
- Files live in memory for the session. Restarting the server clears them.

## API

| Method | Path | Body / query | Purpose |
|---|---|---|---|
| POST | /upload | multipart `files[]` | returns `[{id, name, pages}]` |
| GET | /doc/{id}/page/{n}.png?scale=1.5 | | page render |
| GET | /doc/{id}/page/{n}/spans | | editable runs with font info |
| POST | /doc/{id}/edit | `{page, span, text}` | replace one run |
| POST | /bulk | `{ids[], find, replace, case_sensitive}` | find-and-replace across files |
| GET | /doc/{id}/download | | edited PDF |
| GET | /download-all?ids=a,b,c | | zip of edited PDFs |
| DELETE | /doc/{id} | | drop from memory |

## Built with

FastAPI, PyMuPDF and fontTools. PyMuPDF is licensed under AGPL-3.0.

## Work with me

I build tools and automations like this for businesses: document workflows, CRMs, lead systems and the reporting around them.

If your team edits the same documents by hand every week, write to me at
[chincholkar.shivraj1@gmail.com](mailto:chincholkar.shivraj1@gmail.com). More of
my work is on my [GitHub profile](https://github.com/digitalshivraj).
