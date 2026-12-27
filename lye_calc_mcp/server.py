"""Lye Calc MCP: soap lye math as a read-only MCP server (Python MCP SDK 2.x).

    pip install -r requirements.txt && python server.py      # http://127.0.0.1:8000/mcp
    python server.py --stdio                                 # for Claude Desktop, Cursor and other local clients
The Dre Dev MCP host imports this package next to the other apps' servers and mounts build_app() at /lye-calc.

Pure arithmetic on the user's numbers: nothing is stored, nothing is logged with the inputs, nothing is sent anywhere.
"""
import os
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from . import core as s
from .links import AppLinks, WEBSITE_URL, app_links

MAX_WEIGHT = 1e6  # in the chosen unit: far above any batch, low enough that no call can strain the server
MAX_OILS = 30
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def _ro(title: str) -> ToolAnnotations:
    """READ_ONLY with the tool's title: directories (Claude's) read annotations.title."""
    return READ_ONLY.model_copy(update={"title": title})
SAFETY = ("Lye is caustic: goggles and gloves, add lye to water (never water to lye), and weigh on a scale that reads "
          "1 g or better. Check the numbers against a second calculator before your first batch of a new recipe.")

server = MCPServer(
    name="lye-calc",
    title="Lye Calc: Soap Lye Calculator",
    version="0.1.0",
    website_url=WEBSITE_URL,
    instructions=(
        "Cold and hot process soap math from published SAP values: how much NaOH (bar soap) or KOH (liquid soap) and "
        "water a recipe needs at a given superfat, its soap qualities (hardness, cleansing, conditioning, bubbly, "
        "creamy, iodine, INS) against SoapCalc's suggested ranges, and how much oil fills a mold or a target batch "
        "weight. Look oils up with find_soap_oil when unsure of the name. Give the user the amounts to weigh with the "
        "unit, any warnings, and the safety note; do not round lye to fewer than 0.1 g. Lye amounts are estimates "
        "from average SAP values: a supplier's certificate of analysis may differ."
    ),
)


class OilIn(BaseModel):
    oil: str = Field(min_length=1, max_length=80,
                     description="Oil id from find_soap_oil (e.g. 'olive', 'coconut76', 'shea') or its name in "
                                 "English, Ukrainian, German, Spanish, Portuguese, French, Italian, Polish, Turkish, "
                                 "Japanese, Korean or Chinese")
    amount: float = Field(gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                          description="Weight in the recipe's unit, or % of the oils when oils_in_percent is true")


class OilLineOut(BaseModel):
    oil: str
    name: str
    weight: float
    percent: float
    sap_naoh: float
    sap_koh: float


class SoapResult(BaseModel):
    unit: str
    oils_total: float
    naoh: float = Field(description="Sodium hydroxide to weigh, purity included (bar soap)")
    koh: float = Field(description="Potassium hydroxide to weigh, purity included (liquid soap)")
    water: float
    fragrance: float
    batch_total: float
    lye_concentration_percent: float
    water_to_lye_ratio: float
    oils: list[OilLineOut]
    soap_qualities: dict[str, dict[str, float | bool]] = Field(
        description="Each quality's value, SoapCalc's suggested range and whether the recipe is inside it")
    warnings: list[str]
    blocked: bool = Field(description="True when the lye can't be trusted yet: see warnings")
    safety: str
    method: str
    more: AppLinks


# Decimals per unit, 0.1 g or finer (the app's WeightUnit.digits): 45 g of NaOH given as "0.05 kg" is 11 % too much.
DIGITS = {"kg": 4, "lb": 4}


def _round(x: float, unit: str) -> float:
    return round(x, DIGITS.get(unit, 2 if x < 100 else 1))


@server.tool(title="Calculate a soap recipe (lye and water)", annotations=_ro("Calculate a soap recipe (lye and water)"))
def calculate_soap_recipe(
    oils: list[OilIn] = Field(min_length=1, max_length=MAX_OILS, description="The oils and butters in the recipe"),
    unit: Literal["g", "oz", "lb", "kg"] = Field("g", description="Unit of the weights, in and out"),
    oils_in_percent: bool = Field(False, description="Amounts are % of the oils (must add up to 100)"),
    total_oil_weight: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                           description="Total oil weight, needed when oils_in_percent is true"),
    lye_type: Literal["naoh", "koh", "dual"] = Field("naoh", description="naoh = bar soap, koh = liquid soap"),
    koh_share_percent: float = Field(10, ge=0, le=100, allow_inf_nan=False,
                                     description="Share of KOH in dual-lye soap, %"),
    superfat_percent: float = Field(5, ge=0, le=100, allow_inf_nan=False),
    naoh_purity_percent: float = Field(100, ge=1, le=100, allow_inf_nan=False),
    koh_purity_percent: float = Field(90, ge=1, le=100, allow_inf_nan=False,
                                      description="KOH flakes are usually 90 % pure"),
    water_mode: Literal["concentration", "percent_of_oils", "ratio"] = "concentration",
    lye_concentration_percent: float = Field(33, gt=0, lt=100, allow_inf_nan=False,
                                             description="Lye ÷ (lye + water), %, for water_mode=concentration"),
    water_percent_of_oils: float = Field(38, ge=0, le=100, allow_inf_nan=False,
                                         description="SoapCalc's default 38 %, for water_mode=percent_of_oils"),
    water_to_lye_ratio: float = Field(2, gt=0, le=10, allow_inf_nan=False, description="For water_mode=ratio"),
    fragrance_percent: float = Field(3, ge=0, le=20, allow_inf_nan=False, description="% of the oils"),
) -> SoapResult:
    """Lye (NaOH or KOH) and water to weigh for a soap recipe, with soap qualities and warnings.
    lye = Σ oil × SAP × (1 − superfat) ÷ purity, the same formula as SoapCalc."""
    g = s.GRAMS_PER[unit]
    if oils_in_percent and total_oil_weight is None:
        total_oil_weight = 1000 / g
    recipe = s.Recipe(
        oils=[(o.oil, o.amount if oils_in_percent else o.amount * g) for o in oils],
        by_percent=oils_in_percent,
        total_oils_g=(total_oil_weight or 0) * g,
        lye=lye_type, koh_share=koh_share_percent, naoh_purity=naoh_purity_percent, koh_purity=koh_purity_percent,
        superfat=superfat_percent, water_mode=water_mode, lye_concentration=lye_concentration_percent,
        water_percent=water_percent_of_oils, water_ratio=water_to_lye_ratio, fragrance_percent=fragrance_percent,
    )
    r = s.calculate(recipe)
    blocked = r.blocker is not None
    warnings = [s.WARNINGS[w] for w in r.warnings]
    if r.unknown:
        warnings.append("Not found: " + ", ".join(r.unknown))

    def out(x: float) -> float:
        return 0.0 if blocked else _round(x / g, unit)

    qualities = {
        k: {"value": round(v, 1), "low": s.QUALITY_RANGES[k][0], "high": s.QUALITY_RANGES[k][1],
            "in_range": s.QUALITY_RANGES[k][0] <= v <= s.QUALITY_RANGES[k][1]}
        for k, v in r.qualities.items()
    }
    return SoapResult(
        unit=unit,
        oils_total=_round(r.oils_g / g, unit),
        naoh=out(r.naoh_g), koh=out(r.koh_g), water=out(r.water_g), fragrance=_round(r.fragrance_g / g, unit),
        batch_total=out(r.batch_g),
        lye_concentration_percent=0.0 if blocked else round(r.concentration, 1),
        water_to_lye_ratio=0.0 if blocked else round(r.ratio, 2),
        oils=[OilLineOut(oil=l.oil.id, name=l.oil.name, weight=_round(l.grams / g, unit),
                         percent=round(l.grams / r.oils_g * 100, 1) if r.oils_g else 0,
                         sap_naoh=round(l.oil.sap_naoh, 4), sap_koh=l.oil.sap_koh) for l in r.lines],
        soap_qualities=qualities,
        warnings=warnings,
        blocked=blocked,
        safety=SAFETY,
        method="SAP values as published by SoapCalc; KOH → NaOH by molar mass 39.997 / 56.106. Superfat is taken "
               "off the lye, purity added back. Acid additives (citric, lactic) are not counted here.",
        more=app_links("calculate"),
    )


class OilInfo(BaseModel):
    id: str
    name: str
    names: dict[str, str]
    inci: str
    sap_naoh: float = Field(description="g NaOH per g of oil")
    sap_koh: float = Field(description="g KOH per g of oil")
    iodine: float
    ins: float
    fatty_acids: dict[str, float]


class OilSearch(BaseModel):
    oils: list[OilInfo]
    total_in_table: int
    source: str
    more: AppLinks


@server.tool(title="Find a soap oil and its SAP value", annotations=_ro("Find a soap oil and its SAP value"))
def find_soap_oil(
    query: str = Field("", max_length=80,
                       description="Part of the oil's name in any of 12 languages, its id or INCI name; empty lists "
                                   "the common oils"),
    limit: int = Field(10, ge=1, le=80),
) -> OilSearch:
    """SAP values (NaOH and KOH), iodine, INS and fatty acid profile of soapmaking oils, butters and fats."""
    hits = s.find_oils(query, limit) if query.strip() else [o for o in s.OILS.values() if o.common][:limit]
    return OilSearch(
        oils=[OilInfo(id=o.id, name=o.name, names=o.names, inci=o.inci, sap_naoh=round(o.sap_naoh, 4),
                      sap_koh=o.sap_koh, iodine=o.iodine, ins=o.ins, fatty_acids=o.fatty_acids) for o in hits],
        total_in_table=len(s.OILS),
        source="SoapCalc oil list (soapcalc.net), snapshot 2026-10-25",
        more=app_links("find_oil"),
    )


class BatchSize(BaseModel):
    oil_weight: float
    unit: str
    how: str
    oils: list[OilLineOut] = Field(description="Each oil's weight when the recipe's percentages are given")
    more: AppLinks


@server.tool(title="Oil weight for a mold or a batch size", annotations=_ro("Oil weight for a mold or a batch size"))
def size_soap_batch(
    mold_length: float | None = Field(None, gt=0, le=1000, allow_inf_nan=False),
    mold_width: float | None = Field(None, gt=0, le=1000, allow_inf_nan=False),
    fill_height: float | None = Field(None, gt=0, le=1000, allow_inf_nan=False,
                                      description="Height the soap fills, not the mold's wall"),
    dimension_unit: Literal["in", "cm"] = "in",
    target_batch_weight: float | None = Field(None, gt=0, le=MAX_WEIGHT, allow_inf_nan=False,
                                              description="Whole batch (oils + lye + water + fragrance), instead "
                                                          "of mold size; needs oils_percent"),
    oils_percent: list[OilIn] | None = Field(None, max_length=MAX_OILS,
                                             description="The recipe in % of oils, to split the weight per oil"),
    unit: Literal["g", "oz", "lb", "kg"] = "g",
    superfat_percent: float = Field(5, ge=0, le=100, allow_inf_nan=False),
    lye_concentration_percent: float = Field(33, gt=0, lt=100, allow_inf_nan=False),
    fragrance_percent: float = Field(3, ge=0, le=20, allow_inf_nan=False),
) -> BatchSize:
    """How much oil a recipe needs: from mold dimensions (length × width × fill height in inches × 0.4 = ounces of
    oil, the soapers' rule of thumb) or from a target total batch weight (exact, everything scales with the oils)."""
    g = s.GRAMS_PER[unit]
    pct = [(o.oil, o.amount) for o in oils_percent or []]
    if target_batch_weight is not None:
        if not pct:
            raise ToolError("target_batch_weight needs oils_percent: the lye and water depend on the oils.")
        grams = s.oils_for_batch(s.Recipe(oils=pct, superfat=superfat_percent,
                                          lye_concentration=lye_concentration_percent,
                                          fragrance_percent=fragrance_percent), target_batch_weight * g)
        if grams is None:
            raise ToolError("The percentages must add up to 100 and every oil must be known (find_soap_oil).")
        how = (f"Oils that make a {target_batch_weight:g} {unit} batch at {superfat_percent:g} % superfat, "
               f"{lye_concentration_percent:g} % lye solution, {fragrance_percent:g} % fragrance (NaOH).")
    elif None not in (mold_length, mold_width, fill_height):
        grams = s.mold_oil_grams(mold_length, mold_width, fill_height, inches=dimension_unit == "in")
        how = "Mold volume in cubic inches × 0.4 = ounces of oil (rule of thumb; fills the mold to the given height)."
    else:
        raise ToolError("Give mold_length, mold_width and fill_height, or target_batch_weight with oils_percent.")
    lines = []
    if pct:
        if abs(sum(a for _, a in pct) - 100) > 0.05:
            raise ToolError("oils_percent must add up to 100.")
        for ref, p in pct:
            oil = s.resolve(ref)
            if oil is None:
                raise ToolError(f"Unknown oil: {ref}. Look it up with find_soap_oil.")
            w = grams * p / 100
            lines.append(OilLineOut(oil=oil.id, name=oil.name, weight=_round(w / g, unit), percent=p,
                                    sap_naoh=round(oil.sap_naoh, 4), sap_koh=oil.sap_koh))
    return BatchSize(oil_weight=_round(grams / g, unit), unit=unit, how=how, oils=lines, more=app_links("size_batch"))


# Plain-text routes next to /mcp: the OpenAI domain check and a health check for the proxy and uptime monitors.
from starlette.requests import Request
from starlette.responses import PlainTextResponse


@server.custom_route("/.well-known/openai-apps-challenge", methods=["GET"])
async def openai_apps_challenge(request: Request) -> PlainTextResponse:
    token = os.environ.get("OPENAI_APPS_CHALLENGE", "").strip()
    return PlainTextResponse(token, status_code=200 if token else 404)


@server.custom_route("/health", methods=["GET"])
async def health(request: Request) -> PlainTextResponse:
    return PlainTextResponse("ok")


def build_app():
    """PUBLIC_HOST (e.g. mcp.zhukovskyi.space) is the Host the proxy passes; other hosts are refused (DNS rebinding
    protection). Without it only localhost works."""
    from mcp.server.transport_security import TransportSecuritySettings

    port = os.environ.get("PORT", "8000")
    hosts = ["127.0.0.1", f"127.0.0.1:{port}", "localhost", f"localhost:{port}"]
    origins = ["https://chatgpt.com", "https://chat.openai.com", "https://platform.openai.com", "https://claude.ai"]
    origins += [o.strip() for o in os.environ.get("EXTRA_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    public = os.environ.get("PUBLIC_HOST", "").strip()
    if public:
        hosts.append(public)
        origins.append(f"https://{public}")
    security = TransportSecuritySettings(allowed_hosts=hosts, allowed_origins=origins)
    app = server.streamable_http_app(stateless_http=True, json_response=True, transport_security=security,
                                     host=os.environ.get("HOST", "127.0.0.1"),
                                     streamable_http_path=os.environ.get("MCP_PATH", "/mcp"))
    return NoStreamOnGet(app)  # .app is the inner Starlette app; the multi-server host starts its lifespan


class NoStreamOnGet:
    """Stateless JSON server: GET on the MCP path answers 405 at once instead of holding an event stream open."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "GET" and scope["path"].rstrip("/").endswith("/mcp"):
            await PlainTextResponse("MCP endpoint: send JSON-RPC with POST.", status_code=405,
                                    headers={"Allow": "POST"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def main():
    if "--stdio" in sys.argv:
        server.run("stdio")
    else:
        import uvicorn

        uvicorn.run(build_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1", access_log=True)
