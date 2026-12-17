# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real renders from the hub for the P5b mockups: the Classic label (the rc.2 label, through ``LayoutEngine.render`` with
``kept_label`` as the print path does) for every kind, content type and preset on QL 62 across and along and PT 24, and the Kept
cell turned by ``across`` (``render_kept_cell``). Invented data only. Run from ``backend/`` with its virtualenv:
    PYTHONPATH=. python ../docs/designs/1.9.0/src/render_hub.py
Writes ``docs/designs/1.9.0/renders/*.png`` and ``docs/designs/1.9.0/src/renders.json`` (name -> data URI)."""
import base64, io, json
from pathlib import Path

from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import ClassicLayout, KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation
from app.services.kept_label.cell import render_kept_cell
from app.services.layout_engine import LayoutEngine
from app.sheets.geometry import Geometry
from app.sheets.cell_render import content_box

ADDRESS = "https://kept.example.invalid/l/"
ITEMS = {
    "thing": dict(kind="thing", code="K7D2QX", name="Akkuschrauber 18 V", place_path=("Keller", "Regal 2")),
    "container": dict(kind="container", code="B4N9TW", name="Kiste Weihnachtsdeko", brand_model="IKEA SAMLA 22 l"),
    "place": dict(kind="place", code="R2H6VC", name="Regal 2", place_path=("Keller",)),
}
TYPES = ("qr_three_lines", "qr_two_lines", "qr_one_line", "qr_only")
PRESETS = ("compact", "small_qr", "standard")
out = Path(__file__).resolve().parent.parent / "renders"
index: dict[str, str] = {}
engine = LayoutEngine()

def save(name, img):
    im = img.convert("1")
    im.save(out / f"{name}.png", optimize=True)
    buf = io.BytesIO(); im.save(buf, "PNG", optimize=True)
    index[name] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

def facts(item, **kw):
    return KeptFacts(style=KeptStyle.CLASSIC, orientation=kw.pop("orientation", None), **ITEMS[item], **kw)

for item in ITEMS:
    code = ITEMS[item]["code"]
    for tape, dirs in ((62, ("across", "along")), (24, (None,)), (12, (None,))):
        for d in dirs:
            for t in TYPES:
                for p in (PRESETS if tape == 62 else ("compact",)):
                    k = facts(item, orientation=LabelOrientation(d) if d else None, classic=ClassicLayout(content_type=t, layout_preset=p))
                    data = LabelData(source_app="kept", kept=k, qr_payload=ADDRESS + code)
                    save(f"classic-{tape}-{d or 'along'}-{item}-{t}-{p}", engine.render(tape, ContentType.KEPT_LABEL, data))

def geometry(w, h):
    return Geometry(page_size="A4", page_w=21000, page_h=29700, label_w=w, label_h=h, cols=1, rows=1, pitch_x=w, pitch_y=h, margin_top=0, margin_left=0, corner_radius=None, shape="rectangle")

for item in ITEMS:
    for cname, (w, h) in {"portrait": (6350, 8890), "a4_24": (7000, 3600)}.items():
        g = geometry(w, h); box = content_box(g, 1)
        k = KeptFacts(style=KeptStyle.CLASSIC, **ITEMS[item])
        if cname == "a4_24":
            save(f"cell-{cname}-classic-{item}", render_kept_cell(k, ADDRESS + ITEMS[item]["code"], box.w / 100, box.h / 100, 300, None, allow_qr=True, geometry=g))
        for d in ("across", "along"):
            k = KeptFacts(style=KeptStyle.KEPT, orientation=LabelOrientation(d), **ITEMS[item])
            save(f"cell-{cname}-{d}-{item}", render_kept_cell(k, ADDRESS + ITEMS[item]["code"], box.w / 100, box.h / 100, 300, LabelOrientation(d), allow_qr=True, geometry=g))
(out.parent / "src" / "renders.json").write_text(json.dumps(index))
print(len(index), "renders")
