"""Company product catalogue + automatic pricing on SQLite (Person A).

Stainless steel sheet metal only. Tables:
  materials  - SS grades: density, price per kg, scrap allowance
  rates      - shop rates (laser per metre, per bend, weld per metre, setup ...)
  products   - catalogue parts with default features (size, thickness, bends, holes, welds ...)
  quotes     - every confirmed quote, for history

Price = material + laser + bending + welding + hardware + finishing + inspection/packing
        + setup spread over the quantity + expected rework, then margin.
All numbers are plain Python on SQL data. Gemini only supplies the RFQ values (features).
Rates and prices in the seed are PLACEHOLDERS (INR): replace them with the company's own figures.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime

from rfq import clock
from pathlib import Path

from costing import mode

DB_PATH = mode.DB_PATH      # the demo and a real factory use different files (costing/mode.py)
CURRENCY = "INR"

SCHEMA = """
CREATE TABLE IF NOT EXISTS materials (
    grade TEXT PRIMARY KEY, density_kg_m3 REAL, price_per_kg REAL, scrap_pct REAL, notes TEXT);
CREATE TABLE IF NOT EXISTS rates (
    code TEXT PRIMARY KEY, description TEXT, unit TEXT, rate REAL);
CREATE TABLE IF NOT EXISTS products (
    product_code TEXT PRIMARY KEY, name TEXT, category TEXT, keywords TEXT,
    grade TEXT, thickness_mm REAL, length_mm REAL, width_mm REAL,
    cut_length_m REAL, holes INTEGER, bends INTEGER, weld_length_m REAL,
    hardware_count INTEGER, finish TEXT, finish_area_m2 REAL, route TEXT);
CREATE TABLE IF NOT EXISTS quotes (
    quote_id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, customer TEXT, rfq_file TEXT,
    product_code TEXT, grade TEXT, thickness_mm REAL, quantity INTEGER, unit_price REAL,
    total_price REAL, requested_due_date TEXT, status TEXT);
"""

# grade, density, INR/kg (placeholder), scrap %, notes
MATERIALS = [
    ("SS 304", 7930, 260, 15, "General purpose austenitic stainless"),
    ("SS 316", 7980, 380, 15, "Marine / food / pharma grade"),
    ("SS 430", 7700, 170, 15, "Ferritic, lower cost, indoor use"),
]

# code, description, unit, INR rate (placeholders)
RATES = [
    ("laser_per_m_per_mm", "Laser cutting per metre, per mm of thickness", "INR/m/mm", 12),
    ("laser_min_per_m", "Laser cutting minimum per metre", "INR/m", 15),
    ("pierce_each", "Laser pierce per hole/start", "INR/each", 2),
    ("bend_each", "Press-brake bend", "INR/bend", 8),
    ("weld_per_m", "TIG welding", "INR/m", 180),
    ("hardware_each", "PEM insert, fitted", "INR/each", 12),
    ("grind_polish_per_m2", "Grinding and polishing", "INR/m2", 250),
    ("passivation_per_m2", "Passivation", "INR/m2", 150),
    ("inspection_per_part", "Quality inspection", "INR/part", 10),
    ("packing_per_part", "Packing", "INR/part", 8),
    ("setup_programming", "CAD/CAM programming per order", "INR/order", 800),
    ("setup_laser", "Laser set-up per order", "INR/order", 600),
    ("setup_per_bend", "Press-brake set-up per distinct bend", "INR/bend/order", 150),
    ("rework_prob_default", "Chance a batch needs rework", "fraction", 0.08),
    ("rework_prob_thin_weld", "Rework chance: welded parts at or under the thin-sheet limit", "fraction", 0.30),
    ("thin_sheet_limit_mm", "Thin-sheet limit for weld distortion", "mm", 1.5),
]

# code, name, category, keywords, grade, t, L, W, cut m, holes, bends, weld m, hardware, finish, finish m2, route
_FULL = "Order Entry|Engineering Review|Material Procurement|Laser Cutting|Deburring|CNC Bending"
PRODUCTS = [
    ("ENC-300", "Wall-mount electrical enclosure 300x400x200", "Enclosure", "enclosure electrical box cabinet wall mount",
     "SS 304", 1.2, 1000, 800, 4.2, 12, 8, 1.6, 6, "No.4 brushed", 0.8,
     _FULL + "|Hardware Insertion|TIG Welding|Grinding and Polishing|Passivation|Quality Inspection|Packing and Shipping"),
    ("JB-150", "Junction box 150x150x100", "Enclosure", "junction box terminal box small enclosure",
     "SS 304", 1.2, 400, 400, 1.8, 4, 4, 0.4, 4, "2B", 0.16,
     _FULL + "|Hardware Insertion|TIG Welding|Grinding and Polishing|Quality Inspection|Packing and Shipping"),
    ("DOOR-600", "Control panel door 600x800", "Panel", "door panel control cabinet front",
     "SS 304", 1.5, 700, 900, 3.4, 6, 4, 0.4, 4, "No.4 brushed", 0.63,
     _FULL + "|Hardware Insertion|TIG Welding|Grinding and Polishing|Quality Inspection|Packing and Shipping"),
    ("PNL-FOOD", "Food equipment side panel 1200x600", "Panel", "food processing equipment side panel cladding hygienic",
     "SS 316", 1.2, 1200, 600, 3.6, 8, 4, 0.3, 0, "Polished Ra 0.8", 0.72,
     _FULL + "|TIG Welding|Grinding and Polishing|Passivation|Quality Inspection|Packing and Shipping"),
    ("HOOD-K", "Kitchen exhaust hood section 1200x900", "Panel", "kitchen hood exhaust canopy",
     "SS 430", 1.0, 1200, 900, 4.5, 6, 6, 1.2, 0, "No.4 brushed", 1.08,
     _FULL + "|TIG Welding|Grinding and Polishing|Quality Inspection|Packing and Shipping"),
    ("BRK-L50", "L mounting bracket 50x50x100", "Bracket", "l bracket angle mounting bracket",
     "SS 304", 2.0, 100, 110, 0.45, 4, 1, 0.0, 0, "2B", 0.011,
     _FULL + "|Quality Inspection|Packing and Shipping"),
    ("BRK-Z80", "Z bracket 80x150", "Bracket", "z bracket offset bracket",
     "SS 304", 3.0, 150, 80, 0.48, 2, 2, 0.0, 0, "2B", 0.012,
     _FULL + "|Quality Inspection|Packing and Shipping"),
    ("TRAY-1000", "Perforated cable tray, 1 m section", "Tray", "cable tray perforated trunking ladder",
     "SS 316", 1.5, 1000, 400, 2.8, 24, 4, 0.0, 0, "2B", 0.4,
     _FULL + "|Passivation|Quality Inspection|Packing and Shipping"),
    ("GUARD-P", "Pump coupling guard", "Guard", "guard coupling guard safety cover pump",
     "SS 304", 1.5, 600, 400, 2.2, 30, 3, 0.5, 4, "2B", 0.24,
     _FULL + "|Hardware Insertion|TIG Welding|Quality Inspection|Packing and Shipping"),
    ("BASE-400", "Base plate 400x400", "Plate", "base plate mounting plate flat plate",
     "SS 430", 5.0, 400, 400, 1.7, 8, 0, 0.0, 0, "2B", 0.16,
     "Order Entry|Engineering Review|Material Procurement|Laser Cutting|Deburring|Quality Inspection|Packing and Shipping"),
]

FEATURE_KEYS = ["grade", "thickness_mm", "length_mm", "width_mm", "cut_length_m", "holes", "bends",
                "weld_length_m", "hardware_count", "finish", "finish_area_m2"]


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open the DB, creating and seeding it on first use."""
    p = path or DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    if con.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        con.executemany("INSERT INTO materials VALUES (?,?,?,?,?)", MATERIALS)
        con.executemany("INSERT INTO rates VALUES (?,?,?,?)", RATES)
        con.executemany("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", PRODUCTS)
        con.commit()
    return con


def grades(con: sqlite3.Connection) -> list[str]:
    return [r["grade"] for r in con.execute("SELECT grade FROM materials ORDER BY grade")]


def products(con: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM products ORDER BY category, product_code")]


def product(con: sqlite3.Connection, code: str) -> dict | None:
    r = con.execute("SELECT * FROM products WHERE product_code = ?", (code,)).fetchone()
    return dict(r) if r else None


def rates(con: sqlite3.Connection) -> dict[str, float]:
    return {r["code"]: r["rate"] for r in con.execute("SELECT code, rate FROM rates")}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 1}


def match_product(con: sqlite3.Connection, description: str, hint_code: str | None = None) -> tuple[str | None, float]:
    """(product_code, score 0..1). A valid code suggested by Gemini wins; otherwise keyword overlap."""
    if hint_code and product(con, hint_code):
        return hint_code, 1.0
    want = _words(description)
    best, best_score = None, 0.0
    for p in products(con):
        keys = _words(p["keywords"] + " " + p["name"] + " " + p["category"])
        score = len(want & keys) / max(len(want), 1)
        if score > best_score:
            best, best_score = p["product_code"], score
    return (best, round(best_score, 2)) if best_score >= 0.2 else (None, round(best_score, 2))


def merge_features(base: dict | None, rfq: dict) -> dict:
    """Catalogue defaults, overridden by numbers found in the RFQ. A different size scales cut length,
    weld length and finish area from the catalogue part."""
    f = {k: (base or {}).get(k) for k in FEATURE_KEYS}
    if base and rfq.get("length_mm") and rfq.get("width_mm") and base["length_mm"] and base["width_mm"]:
        per = (rfq["length_mm"] + rfq["width_mm"]) / (base["length_mm"] + base["width_mm"])
        area = (rfq["length_mm"] * rfq["width_mm"]) / (base["length_mm"] * base["width_mm"])
        f["cut_length_m"] = round(base["cut_length_m"] * per, 3)
        f["weld_length_m"] = round(base["weld_length_m"] * per, 3)
        f["finish_area_m2"] = round(base["finish_area_m2"] * area, 4)
    for k in FEATURE_KEYS:
        if rfq.get(k) not in (None, ""):
            f[k] = rfq[k]
    if not f.get("cut_length_m") and f.get("length_mm") and f.get("width_mm"):  # custom part: outline only
        f["cut_length_m"] = round(2 * (f["length_mm"] + f["width_mm"]) / 1000, 3)
    if not f.get("finish_area_m2") and f.get("length_mm") and f.get("width_mm"):
        f["finish_area_m2"] = round(f["length_mm"] * f["width_mm"] / 1e6, 4)
    for k in ["holes", "bends", "hardware_count"]:
        f[k] = int(f.get(k) or 0)
    for k in ["cut_length_m", "weld_length_m", "finish_area_m2", "thickness_mm", "length_mm", "width_mm"]:
        f[k] = float(f.get(k) or 0.0)
    return f


@dataclass
class PriceLine:
    item: str
    basis: str
    per_part: float


@dataclass
class Price:
    lines: list[PriceLine]
    setup_total: float
    cost_per_part: float
    rework_probability: float
    rework_per_part: float
    margin_pct: float
    unit_price: float
    total_price: float
    quantity: int
    mass_kg_per_part: float
    warnings: list[str] = field(default_factory=list)


def price(con: sqlite3.Connection, features: dict, quantity: int, margin_pct: float = 20.0,
          route: str = "") -> Price:
    r = rates(con)
    warnings: list[str] = []
    mat = con.execute("SELECT * FROM materials WHERE grade = ?", (features.get("grade"),)).fetchone()
    if mat is None:
        raise ValueError(f"Unknown grade {features.get('grade')!r}: choose one of {grades(con)}.")
    t = features["thickness_mm"] or 1.0
    if not features["thickness_mm"]:
        warnings.append("No thickness given; priced at 1.0 mm.")
    L, W = features["length_mm"], features["width_mm"]
    if not (L and W):
        warnings.append("No blank size; material cost is zero. Enter length and width.")
    q = max(int(quantity), 1)

    mass = (L / 1000) * (W / 1000) * (t / 1000) * mat["density_kg_m3"]
    material = mass * mat["price_per_kg"] * (1 + mat["scrap_pct"] / 100)
    laser_rate = max(r["laser_per_m_per_mm"] * t, r["laser_min_per_m"])
    laser = features["cut_length_m"] * laser_rate + features["holes"] * r["pierce_each"]
    bending = features["bends"] * r["bend_each"]
    welding = features["weld_length_m"] * r["weld_per_m"]
    hardware = features["hardware_count"] * r["hardware_each"]
    area = features["finish_area_m2"]
    polish = area * r["grind_polish_per_m2"] if ("Grinding" in route or "polish" in str(features["finish"]).lower()) else 0.0
    passivate = area * r["passivation_per_m2"] if ("Passivation" in route or "passiv" in str(features["finish"]).lower()) else 0.0
    insp_pack = r["inspection_per_part"] + r["packing_per_part"]
    setup = r["setup_programming"] + r["setup_laser"] + features["bends"] * r["setup_per_bend"]

    thin = features["weld_length_m"] > 0 and t <= r["thin_sheet_limit_mm"]
    p_rework = r["rework_prob_thin_weld"] if thin else r["rework_prob_default"]
    rework = p_rework * (welding + polish + r["inspection_per_part"])

    lines = [
        PriceLine(f"Material ({mat['grade']})", f"{mass:.3f} kg x {mat['price_per_kg']:.0f}/kg + {mat['scrap_pct']:.0f}% scrap", material),
        PriceLine("Laser cutting", f"{features['cut_length_m']:.2f} m x {laser_rate:.1f}/m + {features['holes']} pierces", laser),
        PriceLine("Bending", f"{features['bends']} bends x {r['bend_each']:.0f}", bending),
        PriceLine("TIG welding", f"{features['weld_length_m']:.2f} m x {r['weld_per_m']:.0f}/m", welding),
        PriceLine("Hardware", f"{features['hardware_count']} x {r['hardware_each']:.0f}", hardware),
        PriceLine("Grinding and polishing", f"{area:.3f} m2", polish),
        PriceLine("Passivation", f"{area:.3f} m2", passivate),
        PriceLine("Inspection and packing", "per part", insp_pack),
        PriceLine("Set-up (spread over quantity)", f"{setup:.0f} / {q} parts", setup / q),
        PriceLine("Expected rework", f"{p_rework:.0%} x (weld + polish + inspection)" + (" [thin sheet]" if thin else ""), rework),
    ]
    cost = sum(l.per_part for l in lines)
    unit = cost * (1 + margin_pct / 100)
    return Price(lines=lines, setup_total=setup, cost_per_part=cost, rework_probability=p_rework,
                 rework_per_part=rework, margin_pct=margin_pct, unit_price=unit, total_price=unit * q,
                 quantity=q, mass_kg_per_part=mass, warnings=warnings)


def price_ladder(con: sqlite3.Connection, features: dict, quantities: list[int], margin_pct: float = 20.0,
                 route: str = "") -> list[tuple[int, float, float]]:
    """(quantity, unit price, total) for several quantities: shows how set-up spreads out."""
    out = []
    for qty in quantities:
        p = price(con, features, qty, margin_pct, route)
        out.append((qty, p.unit_price, p.total_price))
    return out


def save_quote(con: sqlite3.Connection, customer: str, rfq_file: str, product_code: str | None,
               features: dict, p: Price, due: str) -> int:
    cur = con.execute(
        "INSERT INTO quotes (created_at, customer, rfq_file, product_code, grade, thickness_mm, quantity,"
        " unit_price, total_price, requested_due_date, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (clock.now().isoformat(timespec="seconds"), customer, rfq_file, product_code, features.get("grade"),
         features.get("thickness_mm"), p.quantity, round(p.unit_price, 2), round(p.total_price, 2), due, "quoted"),
    )
    con.commit()
    return int(cur.lastrowid)


def recent_quotes(con: sqlite3.Connection, limit: int = 10) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM quotes ORDER BY quote_id DESC LIMIT ?", (limit,))]


def as_dict(p: Price) -> dict:
    return asdict(p)
