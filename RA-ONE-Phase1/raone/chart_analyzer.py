"""Raone AI chart analysis (text only): Gold and NQ charts, 30m timeframe or higher.
Resize copy for the model -> structured JSON (prices read from the chart axis) -> checked -> text."""
import io
import os
import re
import threading
import time
from typing import List, Literal

from google import genai
from google.genai import types
from PIL import Image, ImageOps
from pydantic import BaseModel

from .config import GEMINI_API_KEY

MODEL = os.getenv("CHART_MODEL", "gemini-3.5-flash-lite").strip()
FALLBACK_MODEL = os.getenv("CHART_FALLBACK_MODEL", "gemini-3.1-flash-lite").strip()
try:
    MAX_MODEL_WIDTH = max(512, int(os.getenv("CHART_MAX_WIDTH", "1024")))
except ValueError:
    MAX_MODEL_WIDTH = 1024
MIN_TIMEFRAME_MINUTES = 30
MAX_LEVELS = 12

LevelType = Literal["resistance", "support", "buy_side_liquidity", "sell_side_liquidity",
                    "order_block", "fair_value_gap", "target", "invalidation"]


class Level(BaseModel):
    type: LevelType
    price: float       # the level, or the lower edge of a zone
    price_to: float    # upper edge of a zone; same as price for a single line
    note: str


class ChartAnalysis(BaseModel):
    is_chart: bool
    instrument: Literal["GOLD", "NQ", "OTHER", "UNKNOWN"]
    timeframe_minutes: int   # 0 if it cannot be read
    chart_low: float         # lowest price label visible on the axis (0 if unreadable)
    chart_high: float        # highest price label visible on the axis (0 if unreadable)
    last_price: float        # latest price (0 if unreadable)
    bias: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    summary: str
    levels: List[Level]


PROMPT = """You are Raone AI, a price action and SMC/ICT analyst for Gold and NQ. Study the chart
screenshot and return JSON only, matching the schema.

1. is_chart: true only if the image is a price chart with candles or bars.
2. instrument: read it from the chart title or legend. GOLD = XAUUSD, GOLD, GC, GC1!, MGC.
   NQ = NQ, NQ1!, MNQ, NAS100, US100, USTEC (Nasdaq 100). Anything else readable = OTHER.
   If no symbol is visible = UNKNOWN. Do not guess the instrument from the price level alone.
3. timeframe_minutes: read the timeframe from the chart header and convert to minutes
   (30 or 30m = 30, 1h or 60 = 60, 4h or 240 = 240, 1D = 1440). Use 0 if you cannot read it.
4. chart_low and chart_high: the lowest and highest price labels visible on the price axis.
   last_price: the current price tag or the last candle close. Use 0 for anything unreadable.
5. bias: the most likely next direction. summary: at most 450 characters, plain text, no
   markdown: a short price action read, what to do next (what to wait for, where to look for
   entries) and what invalidates the idea.
6. levels: up to 12 important levels, each with type, price, price_to and a note of at most 8
   words. Types: resistance, support, buy_side_liquidity (equal highs or a prior high resting
   above price), sell_side_liquidity (equal lows or a prior low resting below price),
   order_block, fair_value_gap, target, invalidation. For a single level set price_to equal to
   price. For a zone, price is the lower edge and price_to the upper edge.

Prices must be EXACT values read from the chart's price axis and price tags. Read the axis
labels carefully and place each level by measuring its position between the labels. Never
invent a price that is not supported by what is visible. If the instrument is not GOLD or NQ,
or the timeframe is below 30 minutes, or this is not a chart, return an empty levels list."""

# ----------------------------------------------------------------------------- client
_client = None
_client_lock = threading.Lock()


def _get_client():
    global _client
    with _client_lock:
        if _client is None:
            if not GEMINI_API_KEY or GEMINI_API_KEY.startswith("PASTE_"):
                raise RuntimeError("API key missing in .env")
            _client = genai.Client(api_key=GEMINI_API_KEY)
        return _client


class BadReply(Exception):
    """The model answered, but not with valid JSON for our schema."""


def is_daily_quota_error(exc):
    text = str(exc).lower()
    return "429" in text and ("perday" in text or "per day" in text)


def is_temporary_error(exc):
    text = str(exc).lower()
    return any(m in text for m in (
        "503", "unavailable", "high demand", "429", "resource_exhausted", "rate limit",
        "500", "502", "504", "deadline exceeded", "timed out", "timeout", "temporarily",
        "internal server error"))


def _parse(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    try:
        result = ChartAnalysis.model_validate_json(text.strip())
    except Exception as exc:
        raise BadReply(str(exc)[:200])
    result.summary = " ".join(result.summary.split())[:600]
    for level in result.levels:
        level.note = " ".join(level.note.split())[:60]
    return result


def _call_model(model, contents):
    """One model, with exponential backoff. No temperature/top_p/top_k/penalties are set."""
    use_schema = True
    attempt = 0
    while attempt < 3:
        started = time.monotonic()
        try:
            kwargs = dict(
                response_mime_type="application/json",
                max_output_tokens=2048,
                http_options=types.HttpOptions(timeout=45000),
            )
            if use_schema:
                kwargs["response_schema"] = ChartAnalysis
            print(f"[chart] asking {model} (attempt {attempt + 1}, "
                  f"schema {'on' if use_schema else 'off'})...", flush=True)
            response = _get_client().models.generate_content(
                model=model, contents=contents,
                config=types.GenerateContentConfig(**kwargs))
            result = _parse(response.text)
            print(f"[chart] {model} answered in {time.monotonic() - started:.1f}s", flush=True)
            return result
        except BadReply as exc:
            print(f"[chart] {model} returned unusable JSON: {exc}", flush=True)
            attempt += 1
            if attempt >= 3:
                raise
        except Exception as exc:
            text = str(exc).lower()
            print(f"[chart] {model} failed after {time.monotonic() - started:.1f}s: "
                  f"{str(exc)[:250]}", flush=True)
            if use_schema and ("invalid_argument" in text or "400" in text):
                use_schema = False  # schema rejected: plain JSON described in the prompt
                continue
            if is_daily_quota_error(exc) or not is_temporary_error(exc) or attempt >= 2:
                raise
            time.sleep(1.5 * (2 ** attempt))
            attempt += 1


def analyze(jpeg_bytes):
    contents = [types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"), PROMPT]
    try:
        return _call_model(MODEL, contents)
    except Exception as primary_error:
        if not FALLBACK_MODEL or FALLBACK_MODEL == MODEL:
            raise
        print(f"[chart] switching to backup model after: {str(primary_error)[:150]}", flush=True)
        return _call_model(FALLBACK_MODEL, contents)


def model_jpeg(raw):
    """Smaller copy for the model only (max width JPEG). Nothing is returned to Discord."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGBA")
    rgb = Image.new("RGB", img.size, (255, 255, 255))
    rgb.paste(img, mask=img.getchannel("A"))
    if rgb.width > MAX_MODEL_WIDTH:
        resample = getattr(Image, "Resampling", Image).LANCZOS
        rgb = rgb.resize((MAX_MODEL_WIDTH, max(1, round(rgb.height * MAX_MODEL_WIDTH / rgb.width))),
                         resample)
    out = io.BytesIO()
    rgb.save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()


# ----------------------------------------------------------------------------- text output
def _tf_label(minutes):
    if minutes % 1440 == 0:
        return f"{minutes // 1440}D"
    if minutes % 60 == 0:
        return f"{minutes // 60}H"
    return f"{minutes}m"


def _fmt(value):
    return f"{value:,.2f}"


def _check_levels(a):
    """Drop levels outside the visible price range, so invented prices never get through."""
    span = a.chart_high - a.chart_low
    lo, hi = a.chart_low - 0.1 * span, a.chart_high + 0.1 * span
    kept, seen = [], set()
    for lv in a.levels:
        p1, p2 = sorted((lv.price, lv.price_to))
        if not (lo <= p1 and p2 <= hi):
            continue
        key = (lv.type, round(p1, 2), round(p2, 2))
        if key in seen:
            continue
        seen.add(key)
        lv.price, lv.price_to = p1, p2
        kept.append(lv)
    return kept[:MAX_LEVELS]


_NUMBER = re.compile(r"\d[\d,]*\.?\d*")


def _clean_summary(a):
    """Remove summary sentences that quote a price outside the visible chart range."""
    span = a.chart_high - a.chart_low
    lo, hi = a.chart_low - 0.1 * span, a.chart_high + 0.1 * span
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+", a.summary):
        bad = False
        for token in _NUMBER.findall(sentence):
            digits = token.replace(",", "").rstrip(".")
            if len(digits.split(".")[0]) < 3:
                continue  # small numbers (timeframes, ratios) are not prices
            try:
                value = float(digits)
            except ValueError:
                continue
            if not lo <= value <= hi:
                bad = True
        if not bad:
            kept.append(sentence)
    return " ".join(kept).strip() or "See the levels below."


GROUPS = [
    ("Resistance", ("resistance",)),
    ("Support", ("support",)),
    ("Liquidity", ("buy_side_liquidity", "sell_side_liquidity")),
    ("Zones", ("order_block", "fair_value_gap")),
    ("Targets", ("target",)),
    ("Invalidation", ("invalidation",)),
]
TYPE_NAME = {
    "buy_side_liquidity": "Buy-side", "sell_side_liquidity": "Sell-side",
    "order_block": "Order block", "fair_value_gap": "FVG",
}
ICON = {"BULLISH": "\U0001F7E2", "BEARISH": "\U0001F534", "NEUTRAL": "\u26AA"}
FOOTER = "-# Levels are read from the chart's price axis. Educational analysis, not financial advice."


def build_reply(a):
    """Returns (text, accepted). Rejections are plain messages; accepted is the analysis."""
    if not a.is_chart:
        return "That doesn't look like a price chart. Upload a Gold or NQ chart (30m, 1H or 4H).", False
    if a.instrument == "UNKNOWN":
        return "I can't see the symbol. Keep the chart title (Gold or NQ) visible in the screenshot.", False
    if a.instrument == "OTHER":
        return "I only analyse Gold and NQ charts.", False
    if a.timeframe_minutes <= 0:
        return "I can't see the timeframe. Keep it visible in the screenshot (30m, 1H or 4H).", False
    if a.timeframe_minutes < MIN_TIMEFRAME_MINUTES:
        return (f"I only analyse 30m and higher timeframes. This chart looks like "
                f"{_tf_label(a.timeframe_minutes)}."), False
    if a.chart_low <= 0 or a.chart_high <= a.chart_low:
        return "I can't read the price axis. Upload a screenshot with the price labels visible.", False

    levels = _check_levels(a)
    last = a.last_price if a.chart_low <= a.last_price <= a.chart_high else 0.0

    def order(lv):
        mid = (lv.price + lv.price_to) / 2
        return abs(mid - last) if last else -mid

    name = "GOLD" if a.instrument == "GOLD" else "NQ"
    head = [f"**{name} \u00b7 {_tf_label(a.timeframe_minutes)}** \u2014 "
            f"{ICON.get(a.bias, chr(0x26AA))} **{a.bias}**"]
    if last:
        head.append(f"Last price: {_fmt(last)}")
    head.append(_clean_summary(a))

    def render(with_notes):
        lines = list(head)
        for title, kinds in GROUPS:
            items = sorted((lv for lv in levels if lv.type in kinds), key=order)
            if not items:
                continue
            lines.append(f"\n**{title}**")
            for lv in items:
                price = (_fmt(lv.price) if abs(lv.price_to - lv.price) < 1e-9
                         else f"{_fmt(lv.price)} \u2013 {_fmt(lv.price_to)}")
                label = TYPE_NAME.get(lv.type)
                note = f" \u2014 {lv.note}" if with_notes and lv.note else ""
                lines.append(f"\u2022 {(label + ': ') if label else ''}{price}{note}")
        if not levels:
            lines.append("\nNo clearly readable levels on this chart.")
        lines.append("\n" + FOOTER)
        return "\n".join(lines)

    text = render(True)
    if len(text) > 1900:
        text = render(False)
    return text[:1900], True


def analyze_chart(raw):
    """Full pipeline. Returns (discord_text, accepted)."""
    return build_reply(analyze(model_jpeg(raw)))
