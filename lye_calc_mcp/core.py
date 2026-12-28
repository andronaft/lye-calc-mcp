"""Soap lye math: a Python port of the Lye Calc app's calculator (lib/feature/soap_calc.dart, Dart → Python).

    lye = Σ oil × SAP(KOH) × (1 − superfat) ÷ purity, with KOH converted to NaOH by molar mass (39.997 / 56.106).

SAP values, iodine, INS and fatty acids are SoapCalc's published numbers (data/oils.json). Pure functions, no I/O
except loading that table once.
"""
import json
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

NAOH_MOLAR_MASS = 39.997
KOH_MOLAR_MASS = 56.106
NAOH_PER_KOH = NAOH_MOLAR_MASS / KOH_MOLAR_MASS
GRAMS_PER = {"g": 1.0, "kg": 1000.0, "oz": 28.349523125, "lb": 453.59237}
ACIDS = ("lauric", "myristic", "palmitic", "stearic", "ricinoleic", "oleic", "linoleic", "linolenic")

# SoapCalc's suggested ranges for a balanced bar (https://soapcalc.net/soapqualities).
QUALITY_RANGES = {
    "hardness": (29, 54),
    "cleansing": (12, 22),
    "conditioning": (44, 69),
    "bubbly": (14, 46),
    "creamy": (16, 48),
    "iodine": (41, 70),
    "ins": (136, 165),
}

# The app's own warning texts (lib/l10n/app_en.arb).
WARNINGS = {
    "no_oils": "Add oils with an amount to see how much lye to use.",
    "percent_not_100": "The oils must add up to 100% before lye can be calculated.",
    "purity_out_of_range": "Enter a lye purity between 50 and 100% to see the lye.",
    "unknown_oil": "An oil was not found in the table and was left out. Look it up with find_soap_oil and use its id.",
    "low_superfat": "Superfat under 2% leaves almost no margin for scale errors and SAP variation.",
    "high_superfat": "Superfat over 20% makes a soft, oily bar. Fine for salt bars, unusual otherwise.",
    "weak_solution": "A lye solution under 25% means a lot of water: a soft bar that takes longer to cure.",
    "strong_solution": "A lye solution over 40% is very strong: it heats up more and can trace fast.",
    "high_fragrance": "Check your fragrance supplier's maximum usage rate for soap (IFRA).",
    "soft_bar": "Hardness is under 29, below the suggested range: expect a soft bar that needs a longer cure "
                "(high-olive castile is known for it). More coconut, palm, butters, lard or tallow make a harder bar.",
    "cloudy_liquid_soap": "Liquid soap usually keeps the superfat at 3% or less: more tends to turn the diluted soap "
                          "cloudy and the extra oil floats to the top.",
    "weak_koh_solution": "A KOH solution under 20% is a lot of water even for liquid soap paste (25%, 3 : 1, is "
                         "usual): it can take very long to trace.",
}
BLOCKERS = ("purity_out_of_range", "percent_not_100", "no_oils")


@dataclass(frozen=True)
class Oil:
    id: str
    names: dict
    common: bool
    sap_koh: float
    iodine: float
    ins: float
    fatty_acids: dict
    inci: str
    soapcalc_id: int

    @property
    def sap_naoh(self) -> float:
        return self.sap_koh * NAOH_PER_KOH

    @property
    def name(self) -> str:
        return self.names["en"]


def _load() -> dict:
    raw = json.loads((Path(__file__).parent / "data" / "oils.json").read_text(encoding="utf-8"))
    return {o["id"]: Oil(o["id"], o["name"], o["common"], o["sap_koh"], o["iodine"], o["ins"], o["fatty_acids"],
                         o["inci"] or "", o["soapcalc_id"]) for o in raw["oils"]}


OILS = _load()


def fold(s: str) -> str:
    """Lower case without accents or apostrophes, so 'huile d'olive' finds 'Huile d’olive'."""
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch) and ch not in "'’`´").strip()


# Every searchable text of every oil, folded once: folding 78 oils × 12 names per lookup is slow.
_FOLDED_NAMES = {o.id: frozenset(fold(n) for n in o.names.values()) for o in OILS.values()}
_FOLDED = {o.id: (fold(o.id), fold(o.inci), *_FOLDED_NAMES[o.id]) for o in OILS.values()}


def find_oils(query: str, limit: int = 10) -> list[Oil]:
    """Oils whose name in any of the 12 languages, id or INCI contains the query; common oils first."""
    q = fold(query)
    hits = [o for o in OILS.values()
            if not q or any(q in text for text in _FOLDED[o.id])]
    # An exact name match first, then the common oils, then A–Z.
    hits.sort(key=lambda o: (q not in _FOLDED_NAMES[o.id] and _FOLDED[o.id][0] != q,
                             not o.common, o.name.lower()))
    return hits[:limit]


def resolve(ref: str) -> Oil | None:
    """An oil by id, or by a name that matches exactly one oil (or exactly, in any language)."""
    if ref in OILS:
        return OILS[ref]
    hits = find_oils(ref, limit=len(OILS))
    q = fold(ref)
    exact = [o for o in hits if q in _FOLDED_NAMES[o.id]]
    if len(exact) == 1:
        return exact[0]
    return hits[0] if len(hits) == 1 else None


@dataclass
class Recipe:
    oils: list  # [(oil id or name, amount in grams or percent)]
    by_percent: bool = False
    total_oils_g: float = 1000
    lye: str = "naoh"  # naoh | koh | dual
    koh_share: float = 10  # % of the lye that is KOH, dual only
    naoh_purity: float = 100
    koh_purity: float = 90
    superfat: float = 5
    water_mode: str = "concentration"  # concentration | percent_of_oils | ratio
    lye_concentration: float = 33
    water_percent: float = 38
    water_ratio: float = 2
    fragrance_percent: float = 3


@dataclass
class OilLine:
    oil: Oil
    grams: float


@dataclass
class Result:
    oils_g: float
    naoh_g: float
    koh_g: float
    water_g: float
    fragrance_g: float
    lines: list = field(default_factory=list)
    qualities: dict = field(default_factory=dict)
    fatty_acids: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    unknown: list = field(default_factory=list)

    @property
    def lye_g(self) -> float:
        return self.naoh_g + self.koh_g

    @property
    def concentration(self) -> float:
        return self.lye_g / (self.lye_g + self.water_g) * 100 if self.lye_g + self.water_g > 0 else 0

    @property
    def ratio(self) -> float:
        return self.water_g / self.lye_g if self.lye_g > 0 else 0

    @property
    def batch_g(self) -> float:
        return self.oils_g + self.lye_g + self.water_g + self.fragrance_g

    @property
    def blocker(self) -> str | None:
        return next((w for w in BLOCKERS if w in self.warnings), None)


def calculate(r: Recipe) -> Result:
    warnings: list[str] = []
    pct_sum = sum(a for _, a in r.oils)
    total = r.total_oils_g if r.by_percent else pct_sum
    if not r.oils or total <= 0:
        warnings.append("no_oils")
    if r.by_percent and r.oils and abs(pct_sum - 100) > 0.05:
        warnings.append("percent_not_100")

    def bad(p):
        return p < 50 or p > 100

    if (r.lye != "koh" and bad(r.naoh_purity)) or (r.lye != "naoh" and bad(r.koh_purity)):
        warnings.append("purity_out_of_range")

    lines, unknown = [], []
    for ref, amount in r.oils:
        grams = total * amount / 100 if r.by_percent else amount
        oil = resolve(ref)
        if oil is None:
            unknown.append(ref)
        elif grams > 0:
            lines.append(OilLine(oil, grams))
    if unknown:
        warnings.append("unknown_oil")

    koh_pure = sum(l.grams * l.oil.sap_koh for l in lines)
    profiled = sum(l.grams for l in lines)
    fa = {a: 0.0 for a in ACIDS}
    iodine = ins = 0.0
    for l in lines:
        share = l.grams / profiled
        for a in ACIDS:
            fa[a] += l.oil.fatty_acids[a] * share
        iodine += l.oil.iodine * share
        ins += l.oil.ins * share

    discount = 1 - min(max(r.superfat, 0), 100) / 100
    koh_share = {"naoh": 0.0, "koh": 1.0}.get(r.lye, min(max(r.koh_share, 0), 100) / 100)

    def purity(p):
        return min(max(p, 1), 100) / 100

    pure = koh_pure * discount
    naoh = pure * NAOH_PER_KOH * (1 - koh_share) / purity(r.naoh_purity)
    koh = pure * koh_share / purity(r.koh_purity)
    lye = naoh + koh
    if r.water_mode == "percent_of_oils":
        water = total * r.water_percent / 100
    elif r.water_mode == "ratio":
        water = lye * r.water_ratio
    else:
        c = r.lye_concentration
        water = lye * (100 - c) / c if 0 < c < 100 else 0.0

    res = Result(total, naoh, koh, water, total * r.fragrance_percent / 100, lines, {}, fa, warnings, unknown)
    if lines:
        res.qualities = {
            "hardness": fa["lauric"] + fa["myristic"] + fa["palmitic"] + fa["stearic"],
            "cleansing": fa["lauric"] + fa["myristic"],
            "conditioning": fa["oleic"] + fa["linoleic"] + fa["linolenic"] + fa["ricinoleic"],
            "bubbly": fa["lauric"] + fa["myristic"] + fa["ricinoleic"],
            "creamy": fa["palmitic"] + fa["stearic"] + fa["ricinoleic"],
            "iodine": iodine,
            "ins": ins,
        }
    if res.blocker is None:
        sf, c, liquid = r.superfat, res.concentration, r.lye == "koh"
        if sf < 2:
            warnings.append("low_superfat")
        if sf > 20:
            warnings.append("high_superfat")
        if liquid and 3 < sf <= 20:
            warnings.append("cloudy_liquid_soap")
        if liquid and 0 < c < 20:
            warnings.append("weak_koh_solution")
        if not liquid and 0 < c < 25:
            warnings.append("weak_solution")
        if c > 40:
            warnings.append("strong_solution")
        if r.fragrance_percent > 6:
            warnings.append("high_fragrance")
        if r.lye == "naoh" and res.qualities and res.qualities["hardness"] < QUALITY_RANGES["hardness"][0]:
            warnings.append("soft_bar")
    return res


CUBIC_CM_PER_CUBIC_INCH = 16.387064


def mold_oil_grams(length: float, width: float, height: float, inches: bool) -> float:
    """Oil a mold holds by the soapers' rule of thumb (The Nerdy Farm Wife, "How to Resize a Soap Recipe to Fit
    Your Mold"): length × width × fill height in inches × 0.4 = ounces of oil."""
    cubic_inches = length * width * height if inches else length * width * height / CUBIC_CM_PER_CUBIC_INCH
    return cubic_inches * 0.4 * GRAMS_PER["oz"]


def oils_for_batch(r: Recipe, batch_g: float) -> float | None:
    """Oil weight that makes the whole batch (oils + lye + water + fragrance) weigh batch_g: everything scales with
    the oils, so one proportion is exact. Needs the oils in percent."""
    res = calculate(Recipe(**{**r.__dict__, "by_percent": True, "total_oils_g": 1000}))
    if res.blocker or res.batch_g <= 0 or batch_g <= 0:
        return None
    return 1000 * batch_g / res.batch_g
