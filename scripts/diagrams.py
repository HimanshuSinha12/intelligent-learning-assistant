"""Flow diagrams shared by the PDF guides and the PowerPoint.

Each diagram is described once on a 100 x 60 grid (boxes + arrows) and rendered
either as a reportlab Drawing (PDF) or as native PowerPoint shapes (PPTX).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

BLUE, GREEN, ORANGE, PURPLE, GREY, RED, TEAL = (
    "#2F6FDE", "#2E9E5B", "#E8892B", "#7A4FC9", "#5B6573", "#C94040", "#1A8C99")


@dataclass
class Box:
    key: str
    x: float
    y: float          # top-left, grid units (0..100 wide, 0..60 high, y grows downwards)
    w: float
    h: float
    label: str
    color: str = BLUE


@dataclass
class Diagram:
    title: str
    boxes: List[Box]
    arrows: List[Tuple[str, str, str]] = field(default_factory=list)  # (from, to, label)

    def box(self, key: str) -> Box:
        return next(b for b in self.boxes if b.key == key)


def _anchor(a: Box, b: Box) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """Connect the closest sides of two boxes."""
    acx, acy, bcx, bcy = a.x + a.w / 2, a.y + a.h / 2, b.x + b.w / 2, b.y + b.h / 2
    dx, dy = bcx - acx, bcy - acy
    if abs(dx) * 0.6 >= abs(dy):  # mostly horizontal
        start = (a.x + a.w, acy) if dx > 0 else (a.x, acy)
        end = (b.x, bcy) if dx > 0 else (b.x + b.w, bcy)
    else:
        start = (acx, a.y + a.h) if dy > 0 else (acx, a.y)
        end = (bcx, b.y) if dy > 0 else (bcx, b.y + b.h)
    return start, end


# --------------------------------------------------------------------------- diagrams
def architecture() -> Diagram:
    return Diagram("System architecture (layers)", [
        Box("ui", 30, 1, 40, 8, "Streamlit UI\napp.py + pages/ (7 screens)", BLUE),
        Box("orch", 30, 15, 40, 8, "Orchestrator + WorkflowState\norchestration/", PURPLE),
        Box("ing", 0, 30, 18, 10, "Ingestion\nPDF · DOCX · text\nYouTube captions", GREEN),
        Box("rag", 20.5, 30, 18, 10, "RAG\nchunker · embeddings\nvector store · retriever", GREEN),
        Box("agents", 41, 30, 18, 10, "4 Agents\nnotes · quiz\nevaluation · plan", ORANGE),
        Box("tools", 61.5, 30, 18, 10, "Tool registry\nallowlist · Pydantic args\nownership checks", TEAL),
        Box("mem", 82, 30, 18, 10, "Memory\nprogress service\ntopic mastery", TEAL),
        Box("llm", 41, 48, 18, 10, "LLM provider\nOpenAI (optional)\nor offline mode", GREY),
        Box("db", 63, 48, 37, 10, "SQLite database (database/)\nusers · sources · chunks · embeddings · notes\nquizzes · attempts · progress · plans · cache · logs", RED),
    ], [("ui", "orch", ""), ("orch", "ing", ""), ("orch", "rag", ""), ("orch", "agents", ""),
        ("orch", "tools", ""), ("orch", "mem", ""), ("agents", "llm", ""), ("tools", "db", ""),
        ("mem", "db", "")])


def rag_pipeline() -> Diagram:
    w, h, y1, y2 = 14.5, 9, 4, 36
    top = ["Upload / paste\n/ YouTube", "Validate\ntype · size", "Extract text\n+ page numbers",
           "Clean +\ninjection scan", "Chunk\n800 / 120 tokens", "Embed\n(OpenAI or local)"]
    bot = ["Cited output\nnotes / quiz", "Pydantic\nvalidation", "Agent\n(LLM / offline)",
           "Prompt with\nchunks as data", "Top-k cosine\nsearch (k=5)", "Embed the\nquestion/topic"]
    boxes = [Box(f"t{i}", 1 + i * 16.6, y1, w, h, t, GREEN if i < 4 else BLUE) for i, t in enumerate(top)]
    boxes += [Box(f"b{i}", 1 + i * 16.6, y2, w, h, t, ORANGE if i < 3 else BLUE) for i, t in enumerate(bot)]
    boxes.append(Box("store", 76.5, 20, 22, 8, "SQLite: chunks +\nembedding vectors", RED))
    arrows = [(f"t{i}", f"t{i+1}", "") for i in range(5)]
    arrows += [("t5", "store", "save"), ("store", "b4", "load"), ("b5", "b4", "")]
    arrows += [(f"b{i+1}", f"b{i}", "") for i in range(4)]
    return Diagram("RAG pipeline: indexing (top) and retrieval + generation (bottom)", boxes, arrows)


def workflow_states() -> Diagram:
    names = ["START", "INGESTED", "INDEXED", "NOTES_READY", "QUIZ_READY",
             "ANSWERED", "EVALUATED", "MEMORY_UPDATED", "PLAN_READY"]
    boxes, w, h = [], 18, 7
    for i, n in enumerate(names[:5]):
        boxes.append(Box(n, 1 + i * 20, 6, w, h, n, PURPLE))
    for i, n in enumerate(names[5:]):
        boxes.append(Box(n, 81 - i * 20, 26, w, h, n, PURPLE))
    boxes.append(Box("FAILED", 1, 46, 98, 8, "FAILED – any step can fail safely\nerror logged · friendly message to the user · "
                     "nothing half-done shown · max 12 steps per task", RED))
    arrows = [(names[i], names[i + 1], "") for i in range(len(names) - 1)]
    return Diagram("Workflow state machine (orchestration/workflow_state.py)", boxes, arrows)


def agent_flow() -> Diagram:
    return Diagram("How every agent call runs (agents/base_agent.py)", [
        Box("in", 1, 4, 17, 9, "Typed input\n(Pydantic model)", BLUE),
        Box("cache", 21, 4, 17, 9, "Cache lookup\nsha256 key", TEAL),
        Box("hit", 21, 22, 17, 8, "Cache hit ->\nreturn saved result", TEAL),
        Box("budget", 41, 4, 17, 9, "Budget + key\ncheck", GREY),
        Box("llm", 61, 4, 17, 9, "LLM call\ntimeout + retries", ORANGE),
        Box("val", 81, 4, 18, 9, "Parse JSON +\nPydantic validate", PURPLE),
        Box("off", 41, 22, 37, 8, "Offline fallback (extractive)\nlabelled 'offline-extractive-v1'", GREY),
        Box("post", 81, 22, 18, 8, "Post-process\nkeep real citations", PURPLE),
        Box("log", 41, 42, 37, 9, "Log to agent_runs: tokens, cost, latency,\nretries, status  -> save via tools", RED),
        Box("out", 81, 42, 18, 9, "Validated, cited\noutput", GREEN),
    ], [("in", "cache", ""), ("cache", "hit", "hit"), ("cache", "budget", "miss"), ("budget", "llm", "ok"),
        ("budget", "off", "no key"), ("llm", "val", ""), ("llm", "off", "error"),
        ("val", "post", ""), ("post", "out", ""), ("off", "log", ""), ("post", "log", "")])


def learning_loop() -> Diagram:
    return Diagram("The personalised learning loop", [
        Box("mat", 1, 22, 15, 10, "Study\nmaterial", GREEN),
        Box("notes", 20, 4, 17, 10, "Notes Agent\ncited notes", ORANGE),
        Box("quiz", 42, 4, 17, 10, "Question Agent\nMCQ · T/F · short", ORANGE),
        Box("ans", 64, 4, 17, 10, "Student\nanswers quiz", BLUE),
        Box("eval", 83, 22, 16, 10, "Evaluation\nAgent: score +\nfeedback", ORANGE),
        Box("mem", 64, 42, 17, 10, "Memory: topic\nmastery, weak\nconcepts", TEAL),
        Box("plan", 42, 42, 17, 10, "Learning Plan\nAgent: daily\ntasks", ORANGE),
        Box("dash", 20, 42, 17, 10, "Dashboard +\nperformance\ncharts", BLUE),
    ], [("mat", "notes", ""), ("notes", "quiz", ""), ("quiz", "ans", ""), ("ans", "eval", ""),
        ("eval", "mem", ""), ("mem", "plan", ""), ("plan", "dash", ""), ("dash", "quiz", "practise again")])


def database_er() -> Diagram:
    return Diagram("Database tables (SQLite, database/migrations/001_initial.sql)", [
        Box("users", 1, 4, 18, 8, "users\n(PBKDF2 password hash)", RED),
        Box("src", 24, 4, 18, 8, "content_sources", RED),
        Box("chunks", 47, 4, 18, 8, "document_chunks", RED),
        Box("emb", 70, 4, 18, 8, "embeddings", RED),
        Box("notes", 24, 22, 18, 8, "notes", ORANGE),
        Box("quiz", 47, 22, 18, 8, "quizzes -> questions", ORANGE),
        Box("att", 70, 22, 28, 8, "quiz_attempts ->\nanswer_evaluations", ORANGE),
        Box("prog", 1, 40, 22, 8, "student_topic_progress", TEAL),
        Box("plans", 27, 40, 18, 8, "learning_plans", TEAL),
        Box("cache", 49, 40, 20, 8, "generation_cache", GREY),
        Box("runs", 73, 40, 25, 8, "agent_runs (logs, cost)", GREY),
    ], [("users", "src", "owns"), ("src", "chunks", ""), ("chunks", "emb", ""), ("src", "notes", ""),
        ("src", "quiz", ""), ("quiz", "att", ""), ("users", "prog", ""), ("prog", "plans", "")])


ALL = [architecture, rag_pipeline, agent_flow, workflow_states, learning_loop, database_er]


# --------------------------------------------------------------------------- reportlab
def to_reportlab(d: Diagram, width: float = 500):
    from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
    from reportlab.lib.colors import HexColor, white

    s = width / 100.0
    height = 60 * s
    dr = Drawing(width, height)

    def X(x: float) -> float:
        return x * s

    def Y(y: float) -> float:
        return height - y * s

    for b in d.boxes:
        dr.add(Rect(X(b.x), Y(b.y + b.h), b.w * s, b.h * s, rx=4, ry=4,
                    fillColor=HexColor(b.color), strokeColor=HexColor(b.color)))
        lines = b.label.split("\n")
        fs = 7.2 if b.w >= 14 else 6.5
        top = Y(b.y + b.h / 2) + (len(lines) - 1) * fs * 0.6
        for i, line in enumerate(lines):
            dr.add(String(X(b.x + b.w / 2), top - i * fs * 1.2 - fs * 0.35, line, fontName="Helvetica-Bold" if i == 0
                          else "Helvetica", fontSize=fs, fillColor=white, textAnchor="middle"))
    for a, b, label in d.arrows:
        (x1, y1), (x2, y2) = _anchor(d.box(a), d.box(b))
        x1, y1, x2, y2 = X(x1), Y(y1), X(x2), Y(y2)
        dr.add(Line(x1, y1, x2, y2, strokeColor=HexColor("#333333"), strokeWidth=1.1))
        import math
        ang = math.atan2(y2 - y1, x2 - x1)
        L = 5
        p1 = (x2 - L * math.cos(ang - 0.4), y2 - L * math.sin(ang - 0.4))
        p2 = (x2 - L * math.cos(ang + 0.4), y2 - L * math.sin(ang + 0.4))
        dr.add(Polygon([x2, y2, p1[0], p1[1], p2[0], p2[1]], fillColor=HexColor("#333333"),
                       strokeColor=HexColor("#333333")))
        if label:
            dr.add(String((x1 + x2) / 2 + 2, (y1 + y2) / 2 + 2, label, fontName="Helvetica-Oblique", fontSize=6.3,
                          fillColor=HexColor("#333333")))
    return dr


# --------------------------------------------------------------------------- python-pptx
def to_pptx(slide, d: Diagram, left: float, top: float, width: float) -> None:
    """Draw the diagram on a slide. left/top/width in inches."""
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.oxml.ns import qn
    from pptx.util import Inches, Pt

    s = width / 100.0
    shapes: Dict[str, object] = {}

    def rgb(hex_color: str) -> RGBColor:
        return RGBColor.from_string(hex_color.lstrip("#"))

    for b in d.boxes:
        shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left + b.x * s), Inches(top + b.y * s),
                                     Inches(b.w * s), Inches(b.h * s))
        shp.adjustments[0] = 0.12
        shp.fill.solid()
        shp.fill.fore_color.rgb = rgb(b.color)
        shp.line.fill.background()
        shp.shadow.inherit = False
        tf = shp.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
            setattr(tf, m, Inches(0.03))
        for i, line in enumerate(b.label.split("\n")):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = PP_ALIGN.CENTER
            r = p.add_run()
            r.text = line
            r.font.size = Pt(11 if i == 0 else 9.5)
            r.font.bold = i == 0
            r.font.color.rgb = RGBColor(255, 255, 255)
        shapes[b.key] = shp

    for a, b, label in d.arrows:
        (x1, y1), (x2, y2) = _anchor(d.box(a), d.box(b))
        con = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(left + x1 * s), Inches(top + y1 * s),
                                         Inches(left + x2 * s), Inches(top + y2 * s))
        con.line.color.rgb = RGBColor(0x33, 0x33, 0x33)
        con.line.width = Pt(1.5)
        ln = con.line._get_or_add_ln()
        tail = ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})
        ln.append(tail)
        if label:
            tb = slide.shapes.add_textbox(Inches(left + (x1 + x2) / 2 * s + 0.03), Inches(top + (y1 + y2) / 2 * s - 0.25),
                                          Inches(1.8), Inches(0.25))
            r = tb.text_frame.paragraphs[0].add_run()
            r.text = label
            r.font.size = Pt(9)
            r.font.italic = True
            r.font.color.rgb = RGBColor(0x33, 0x33, 0x33)


def caption(d: Optional[Diagram]) -> str:
    return d.title if d else ""
