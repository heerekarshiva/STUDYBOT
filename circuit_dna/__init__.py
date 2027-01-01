import hashlib, html, io, json, logging, os, re, tempfile, threading, time
from pathlib import Path
import fitz
from flask import Blueprint, jsonify, render_template, request, send_file
from . import engine

bp = Blueprint("circuit_dna", __name__, url_prefix="/circuit-dna", template_folder="templates")
CACHE = Path(tempfile.gettempdir()) / "circuit_dna"
lock, state = threading.Lock(), {"last": 0.0, "requests": 0}

def fail(msg, code=400, **extra):
    return jsonify(error=msg, **extra), code

def explain(e, status):
    known = {400: "Groq rejected the request. See the server log.",
             401: "The Groq API key is wrong. Check GROQ_API_KEY in Render, then redeploy.",
             403: "Your Groq account is not allowed to use this model.",
             404: "Groq could not find the model. Check GROQ_MODEL.",
             413: "The request is too large for your Groq limit. Try a smaller image."}
    return known.get(status, f"The AI request failed ({type(e).__name__}). See the server log.")

@bp.get("/")
def page():
    return render_template("circuit_dna.html", calcs={k: v[0] for k, v in engine.CALCS.items()})

@bp.post("/analyze")
def analyze():
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith((".png", ".jpg", ".jpeg", ".pdf")):
        return fail("Choose a PNG, JPG or PDF file.")
    data = f.read()
    try:
        number = int(request.form.get("page", 1))
        im, pages = engine.load(data, number)
        fp = {**engine.fingerprint(im), "text found": engine.ocr(im)}
        model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        limit = int(os.getenv("MAX_COMPLETION_TOKENS", 2000))
    except Exception as e:
        return fail(str(e) if isinstance(e, ValueError) else "That file is damaged or unreadable.")
    key = hashlib.sha256(data + f"|{number}|{model}|{limit}|{engine.PROMPT}".encode()).hexdigest()
    path = CACHE / f"{key}.json"
    CACHE.mkdir(exist_ok=True)
    im.save(CACHE / f"{key}.png")
    base = {"id": key, "pages": pages, "fingerprint": fp}
    if path.exists():
        return jsonify(**base, **json.loads(path.read_text())["result"], cached=True)
    if not os.getenv("GROQ_API_KEY"):
        return fail("AI analysis is not configured: set GROQ_API_KEY.", 503, **base)
    if not lock.acquire(blocking=False):
        return fail("Another analysis is running. Try again shortly.", 429, **base)
    try:
        if time.time() - state["last"] < 5:
            return fail("Wait a few seconds before the next analysis.", 429, **base)
        state["last"] = time.time()
        state["requests"] += 1
        report, usage = engine.ask_groq(im, model, limit)
        result = {"report": report, "advice": engine.local_advice(report), "computed": engine.auto_calculations(report), "usage": {**usage, "requests since restart": state["requests"]}}
        path.write_text(json.dumps({"result": result}))
        for old in CACHE.iterdir():  # delete files older than a day
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink(missing_ok=True)
        return jsonify(**base, **result, cached=False)
    except Exception as e:
        logging.exception("analysis failed")
        status = getattr(e, "status_code", None)
        if status == 429:
            return fail("Groq quota or rate limit reached. Your local checks are shown; try later.", 429, **base)
        msg = str(e) if type(e) is ValueError else explain(e, status)
        return fail(msg, 502, **base)
    finally:
        lock.release()

@bp.get("/image/<key>.png")
def image(key):
    p = CACHE / f"{key}.png"
    if not re.fullmatch(r"[0-9a-f]{64}", key) or not p.exists():
        return fail("Image expired.", 404)
    return send_file(p)

@bp.post("/ask")
def ask():
    d = request.get_json(silent=True) or {}
    key, q = str(d.get("id", "")), str(d.get("question", "")).strip()[:400]
    path = CACHE / f"{key}.json"
    if not q or not re.fullmatch(r"[0-9a-f]{64}", key) or not path.exists():
        return fail("Analyze a circuit, then type a question.")
    if not os.getenv("GROQ_API_KEY"):
        return fail("Set GROQ_API_KEY to use chat.", 503)
    if not lock.acquire(blocking=False):
        return fail("Another request is running.", 429)
    try:
        state["requests"] += 1
        report = json.loads(path.read_text())["result"]["report"]
        return jsonify(engine.follow_up(report, q, os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")))
    except Exception as e:
        logging.exception("chat failed")
        if getattr(e, "status_code", None) == 429:
            return fail("Groq limit reached. Try later.", 429)
        return fail("Chat is temporarily unavailable.", 502)
    finally:
        lock.release()

@bp.post("/calculate")
def calc():
    try:
        d = request.get_json()
        return jsonify(engine.calculate(d["name"], d["values"]))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return fail("Check the values: all are required and divisors cannot be zero.")

def to_html(v):
    if isinstance(v, dict):
        return "".join(f"<p><b>{html.escape(str(k))}:</b> {to_html(x)}</p>" for k, x in v.items())
    if isinstance(v, list):
        return "".join(f"<div>• {to_html(x)}</div>" for x in v) or "None reported"
    return html.escape(str(v))

@bp.get("/report/<key>.pdf")
def report(key):
    path = CACHE / f"{key}.json"
    if not re.fullmatch(r"[0-9a-f]{64}", key) or not path.exists():
        return fail("Report expired. Analyze the file again.", 404)
    body = ("<h1>Circuit DNA report</h1><p><b>Visual AI analysis, not an electrical simulation. "
            "Verify by simulation and hardware testing before building or changing anything.</b></p>")
    for name, value in json.loads(path.read_text())["result"]["report"].items():
        if name != "calculations":
            body += f"<h2>{html.escape(name.title())}</h2>{to_html(value)}"
    saved = json.loads(path.read_text())["result"]
    body += f"<h2>Calculations</h2>{to_html(saved['computed'])}<h2>Local checks</h2>{to_html(saved['advice'])}"
    out = io.BytesIO()
    writer, story = fitz.DocumentWriter(out), fitz.Story(body)
    box = fitz.paper_rect("a4")
    dev = writer.begin_page(box)  # page 1: the circuit image
    writer.end_page()
    more = True
    while more:
        dev = writer.begin_page(box)
        more, _ = story.place(box + (40, 40, -40, -40))
        story.draw(dev)
        writer.end_page()
    writer.close()
    doc = fitz.open(stream=out.getvalue(), filetype="pdf")
    doc[0].insert_image(box + (40, 40, -40, -40), filename=str(CACHE / f"{key}.png"))
    return send_file(io.BytesIO(doc.tobytes()), as_attachment=True, download_name="circuit-dna.pdf")
