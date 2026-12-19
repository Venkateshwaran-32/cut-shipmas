"""Turn a raw model reply into a bounded, self-consistent result.

``clamp_result`` never trusts the model. Every number is parsed and bounded,
every text field is cut to length, tags are filtered to the vocabulary, a
question is kept only when it is allowed and well formed, and a single drink is
rescaled to the volume the user set. Every change is listed in ``repairs``
(rounding to a field's precision and trimming surrounding whitespace are not
counted as changes). Repair messages never quote the model's text, so a
hostile string cannot travel through them.

The only reply that cannot be repaired is one without a usable ``kcal``: that
raises ``InvalidOutput``.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .backends import InvalidOutput
from .schema import (
    ASSUMPTION_MAX, CONFIDENCE_LEVELS, DEFAULT_TAGS, ITEM_GRAMS_MAX, ITEM_MACRO_MAX,
    ITEM_NAME_MAX, ITEM_NOTE_MAX, KCAL_MAX, LIQUID_SOURCES, MAX_ASSUMPTIONS, MAX_ITEMS,
    MAX_OPTIONS, MEAL_MACRO_MAX, MIN_OPTIONS, OPTION_MAX, QUESTION_TEXT_MAX, STATUSES,
    TITLE_MAX, VOLUME_MAX_ML, VOLUME_MIN_ML,
)

TOP_KEYS = (
    "title", "kcal", "kcal_low", "kcal_high", "protein", "carbs", "fat", "fibre",
    "confidence", "tags", "status", "question", "analysis",
)
ANALYSIS_KEYS = ("items", "assumptions", "not_food", "liquid")
ITEM_KEYS = ("name", "grams", "kcal", "protein", "carbs", "fat", "note")
DRINK_TITLE_ROOM = 68  # leaves space for ", 2000 ml" inside the 80-character title
_ML_IN_TITLE = re.compile(r"[,\s]*\(?\b\d+(\.\d+)?\s?ml\b\)?", re.IGNORECASE)
_MISSING = object()


def parse_number(value: Any) -> Optional[float]:
    """Read a number from a model value, or return None if it is not one.

    Numeric strings parse after commas, whitespace and a trailing "kcal" are
    removed, so ``"4,500 kcal"`` reads as 4500.0. Booleans, NaN, None and
    containers are not numbers. Infinities are returned as they are.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        try:
            number = float(value)
        except OverflowError:  # an int too large for a float
            number = math.inf if value > 0 else -math.inf
    elif isinstance(value, float):
        number = value
    elif isinstance(value, str):
        text = value.strip().lower()
        if text.endswith("kcal"):
            text = text[:-len("kcal")]
        try:
            number = float(re.sub(r"[\s,]", "", text))
        except ValueError:
            return None
    else:
        return None
    return None if math.isnan(number) else number


def num(value: Any, lo: float = 0, hi: float = KCAL_MAX, default: float = 0) -> float:
    """Bound a model value to ``[lo, hi]``.

    Numeric strings parse (see ``parse_number``), +inf becomes ``hi``, -inf
    becomes ``lo``, and NaN or anything that is not a number becomes ``default``.
    """
    number = parse_number(value)
    if number is None:
        return default
    return float(max(lo, min(hi, number)))


def valid_volume(volume_ml: Any) -> Optional[int]:
    """Return ``volume_ml`` if it is an int from 10 to 2000 ml, else None."""
    if isinstance(volume_ml, int) and not isinstance(volume_ml, bool):
        if VOLUME_MIN_ML <= volume_ml <= VOLUME_MAX_ML:
            return volume_ml
    return None


def drink_title(title: str, ml: int) -> str:
    """Replace any volume in ``title`` with ``", <ml> ml"`` at the end."""
    base = _ML_IN_TITLE.sub("", title).strip(" ,") or "Drink"
    return "%s, %d ml" % (base[:DRINK_TITLE_ROOM].rstrip(" ,"), ml)


def clamp_result(
    raw: Any,
    *,
    answered: bool = False,
    volume_ml: Optional[int] = None,
    vocab: Sequence[str] = DEFAULT_TAGS,
) -> Tuple[Dict[str, Any], List[str]]:
    """Clamp a parsed model reply into the result contract.

    Args:
        raw: the JSON object the model returned.
        answered: True when the user already answered a question; any new
            question is then refused.
        volume_ml: the drink volume the user set, if any (ignored outside 10 to 2000).
        vocab: the allowed tags.

    Returns:
        ``(result, repairs)``: the result always matches ``result_schema(vocab)``
        and has ``kcal_low <= kcal <= kcal_high``; ``repairs`` lists each change.

    Raises:
        InvalidOutput: ``raw`` is not an object, or ``kcal`` is missing or not a number.
    """
    clamp = _Clamp(answered, valid_volume(volume_ml), tuple(vocab))
    return clamp.run(raw), clamp.repairs


def _fmt(number: float) -> str:
    return "%g" % number


def _round(number: float, digits: int) -> float:
    return int(round(number)) if digits == 0 else round(number, digits)


class _Clamp:
    """One clamp pass. Collects a repair line for every change it makes."""

    def __init__(self, answered: bool, volume_ml: Optional[int], vocab: Tuple[str, ...]):
        self.answered = answered
        self.volume_ml = volume_ml
        self.vocab = vocab
        self.repairs: List[str] = []

    def note(self, path: str, message: str) -> None:
        self.repairs.append("%s: %s" % (path, message))

    # ----- the whole reply -----

    def run(self, raw: Any) -> Dict[str, Any]:
        if not isinstance(raw, dict):
            raise InvalidOutput("reply is not a JSON object")
        self.drop_unknown_keys("reply", raw, TOP_KEYS)
        kcal = self.kcal(raw.get("kcal", _MISSING))
        low, high = self.kcal_range(raw, kcal)
        analysis = self.analysis_object(raw.get("analysis", _MISSING))
        tags = self.tags(raw.get("tags", _MISSING))
        not_food = self.not_food_flag(analysis.get("not_food", _MISSING)) or "not-food" in tags
        result = {
            "title": self.text("title", raw.get("title", _MISSING), TITLE_MAX, default="Meal"),
            "kcal": kcal,
            "kcal_low": low,
            "kcal_high": high,
        }
        for key, high_bound in MEAL_MACRO_MAX.items():
            result[key] = self.number(key, raw.get(key, _MISSING), high_bound)
        result["confidence"] = self.confidence(raw.get("confidence", _MISSING))
        result["tags"] = tags
        result["status"], result["question"] = self.status_and_question(
            raw.get("status", _MISSING), raw.get("question", _MISSING))
        result["analysis"] = {
            "items": self.items(analysis.get("items", _MISSING)),
            "assumptions": self.assumptions(analysis.get("assumptions", _MISSING)),
            "not_food": not_food,
            "liquid": None,
        }
        drink = self.liquid(analysis.get("liquid", _MISSING))
        if not_food:
            self.clear_for_not_food(result, had_drink=drink is not None)
        elif drink is not None:
            self.apply_drink(result, drink)
        return result

    def drop_unknown_keys(self, path: str, obj: Dict[str, Any], allowed: Sequence[str]) -> None:
        unknown = [key for key in obj if key not in allowed]
        if unknown:
            self.note(path, "dropped %d unknown key(s)" % len(unknown))

    def analysis_object(self, value: Any) -> Dict[str, Any]:
        if isinstance(value, dict):
            self.drop_unknown_keys("analysis", value, ANALYSIS_KEYS)
            return value
        self.note("analysis", "missing" if value is _MISSING else "not an object, ignored")
        return {}

    # ----- scalars -----

    def number(self, path: str, value: Any, high: float, default: float = 0, digits: int = 1) -> float:
        """Parse and bound one number to ``[0, high]``, noting every change."""
        if value is _MISSING:
            self.note(path, "missing, set to %s" % _fmt(default))
            return _round(default, digits)
        parsed = parse_number(value)
        if parsed is None:
            self.note(path, "not a number, set to %s" % _fmt(default))
            return _round(default, digits)
        if isinstance(value, str):
            self.note(path, "number read from text")
        bounded = max(0.0, min(float(high), parsed))
        if bounded != parsed:
            self.note(path, "%s outside 0 to %s, set to %s" % (_fmt(parsed), high, _fmt(bounded)))
        return _round(bounded, digits)

    def text(self, path: str, value: Any, limit: int, default: str = "") -> str:
        """Return a stripped string cut to ``limit`` characters, or ``default``."""
        if value is _MISSING:
            self.note(path, "missing, set to %r" % default)
            return default
        if not isinstance(value, str):
            self.note(path, "not text, set to %r" % default)
            return default
        cleaned = value.strip()
        if len(cleaned) > limit:
            self.note(path, "cut from %d to %d characters" % (len(cleaned), limit))
            cleaned = cleaned[:limit].rstrip()
        if not cleaned and default:
            self.note(path, "empty, set to %r" % default)
        return cleaned or default

    def kcal(self, value: Any) -> int:
        if parse_number(value) is None:
            raise InvalidOutput("kcal is missing or not a number")
        return self.number("kcal", value, KCAL_MAX, digits=0)

    def kcal_range(self, raw: Dict[str, Any], kcal: int) -> Tuple[int, int]:
        """Bound the range, put it in order, then widen it to contain ``kcal``."""
        low = self.number("kcal_low", raw.get("kcal_low", _MISSING), KCAL_MAX, default=kcal, digits=0)
        high = self.number("kcal_high", raw.get("kcal_high", _MISSING), KCAL_MAX, default=kcal, digits=0)
        if low > high:
            self.note("kcal_low/kcal_high", "swapped into order")
            low, high = high, low
        if low > kcal:
            self.note("kcal_low", "above kcal, lowered to %d" % kcal)
            low = kcal
        if high < kcal:
            self.note("kcal_high", "below kcal, raised to %d" % kcal)
            high = kcal
        return low, high

    def confidence(self, value: Any) -> str:
        if isinstance(value, str) and value.strip().lower() in CONFIDENCE_LEVELS:
            level = value.strip().lower()
            if level != value:
                self.note("confidence", "normalised to %r" % level)
            return level
        reason = "missing" if value is _MISSING else "not low, medium or high"
        self.note("confidence", reason + ", set to 'low'")
        return "low"

    def not_food_flag(self, value: Any) -> bool:
        if isinstance(value, bool):
            return value
        self.note("analysis.not_food", "missing" if value is _MISSING else "not a boolean, read as false")
        return False

    # ----- lists -----

    def tags(self, value: Any) -> List[str]:
        if not isinstance(value, list):
            self.note("tags", "missing" if value is _MISSING else "not a list, emptied")
            return []
        kept: List[str] = []
        for tag in value:
            if isinstance(tag, str) and tag in self.vocab and tag not in kept:
                kept.append(tag)
        if len(kept) < len(value):
            self.note("tags", "dropped %d unknown or repeated tag(s)" % (len(value) - len(kept)))
        return kept

    def items(self, value: Any) -> List[Dict[str, Any]]:
        path = "analysis.items"
        if not isinstance(value, list):
            self.note(path, "missing" if value is _MISSING else "not a list, emptied")
            return []
        named = [it for it in value
                 if isinstance(it, dict) and isinstance(it.get("name"), str) and it["name"].strip()]
        if len(named) < len(value):
            self.note(path, "dropped %d entry(s) without a name" % (len(value) - len(named)))
        if len(named) > MAX_ITEMS:
            self.note(path, "cut from %d to %d items" % (len(named), MAX_ITEMS))
            named = named[:MAX_ITEMS]
        return [self.item("%s[%d]" % (path, index), raw) for index, raw in enumerate(named)]

    def item(self, path: str, raw: Dict[str, Any]) -> Dict[str, Any]:
        self.drop_unknown_keys(path, raw, ITEM_KEYS)
        item = {
            "name": self.text(path + ".name", raw["name"], ITEM_NAME_MAX),
            "grams": self.number(path + ".grams", raw.get("grams", _MISSING), ITEM_GRAMS_MAX, digits=0),
            "kcal": self.number(path + ".kcal", raw.get("kcal", _MISSING), KCAL_MAX, digits=0),
        }
        for key, high in ITEM_MACRO_MAX.items():
            item[key] = self.number("%s.%s" % (path, key), raw.get(key, _MISSING), high)
        item["note"] = self.text(path + ".note", raw.get("note", _MISSING), ITEM_NOTE_MAX)
        return item

    def assumptions(self, value: Any) -> List[str]:
        path = "analysis.assumptions"
        if not isinstance(value, list):
            self.note(path, "missing" if value is _MISSING else "not a list, emptied")
            return []
        kept = [entry for entry in value if isinstance(entry, str) and entry.strip()]
        if len(kept) < len(value):
            self.note(path, "dropped %d empty or non-text entry(s)" % (len(value) - len(kept)))
        if len(kept) > MAX_ASSUMPTIONS:
            self.note(path, "cut from %d to %d entries" % (len(kept), MAX_ASSUMPTIONS))
            kept = kept[:MAX_ASSUMPTIONS]
        return [self.text("%s[%d]" % (path, index), entry, ASSUMPTION_MAX)
                for index, entry in enumerate(kept)]

    # ----- question -----

    def status_and_question(self, status: Any, question: Any) -> Tuple[str, Optional[Dict[str, Any]]]:
        """Keep a question only if none was answered yet and it is well formed."""
        if question is _MISSING:
            self.note("question", "missing, set to null")
            question = None
        if status not in STATUSES:
            self.note("status", "missing" if status is _MISSING else "not done or needs_info")
            status = "done"
        if status == "done":
            if question is not None:
                self.note("question", "dropped because status is done")
            return "done", None
        if self.answered:
            self.note("question", "refused: the user already answered one")
            return "done", None
        parsed = self.question(question)
        if parsed is None:
            self.note("status", "set to done: no usable question")
            return "done", None
        return "needs_info", parsed

    def question(self, value: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(value, dict):
            self.note("question", "not an object, dropped")
            return None
        self.drop_unknown_keys("question", value, ("text", "options"))
        text, options = value.get("text"), value.get("options")
        if not isinstance(text, str) or not text.strip():
            self.note("question.text", "missing or empty, question dropped")
            return None
        if not isinstance(options, list):
            self.note("question.options", "not a list, question dropped")
            return None
        kept = [option for option in options if isinstance(option, str) and option.strip()]
        if len(kept) < len(options):
            self.note("question.options", "dropped %d empty or non-text option(s)" % (len(options) - len(kept)))
        if len(kept) > MAX_OPTIONS:
            self.note("question.options", "cut from %d to %d options" % (len(kept), MAX_OPTIONS))
            kept = kept[:MAX_OPTIONS]
        if len(kept) < MIN_OPTIONS:
            self.note("question.options", "fewer than %d options, question dropped" % MIN_OPTIONS)
            return None
        return {
            "text": self.text("question.text", text, QUESTION_TEXT_MAX),
            "options": [self.text("question.options[%d]" % index, option, OPTION_MAX)
                        for index, option in enumerate(kept)],
        }

    # ----- not food and drinks -----

    def liquid(self, value: Any) -> Optional[Dict[str, Any]]:
        """Return ``{ml, source}`` for a single drink of at least 10 ml, else None."""
        path = "analysis.liquid"
        if value is _MISSING:
            self.note(path, "missing, set to null")
            return None
        if value is None:
            return None
        if not isinstance(value, dict):
            self.note(path, "not an object, set to null")
            return None
        self.drop_unknown_keys(path, value, ("ml", "source"))
        ml = self.number(path + ".ml", value.get("ml", _MISSING), VOLUME_MAX_ML, digits=0)
        if ml < VOLUME_MIN_ML:
            self.note(path, "under %d ml, set to null" % VOLUME_MIN_ML)
            return None
        source = value.get("source")
        if source not in LIQUID_SOURCES:
            self.note(path + ".source", "not label or typical, set to 'typical'")
            source = "typical"
        return {"ml": ml, "source": source}

    def clear_for_not_food(self, result: Dict[str, Any], had_drink: bool) -> None:
        """Zero every number and drop items, tags and question for a not-food entry."""
        tags = ["not-food"] if "not-food" in self.vocab else []
        numbers = ["kcal", "kcal_low", "kcal_high"] + list(MEAL_MACRO_MAX)
        changed = (any(result[key] for key in numbers) or result["analysis"]["items"]
                   or result["tags"] != tags or result["question"] is not None)
        for key in numbers:
            result[key] = 0 if key.startswith("kcal") else 0.0
        result["tags"] = tags
        result["status"], result["question"] = "done", None
        result["analysis"]["items"] = []
        if changed:
            self.note("analysis.not_food", "calories, macros, items, tags and question cleared")
        if had_drink:
            self.note("analysis.liquid", "set to null for a not-food entry")

    def apply_drink(self, result: Dict[str, Any], drink: Dict[str, Any]) -> None:
        """Scale a single drink to the user's volume, then mark it as a drink."""
        ml = drink["ml"]
        if self.volume_ml is not None and self.volume_ml != ml:
            factor = self.volume_ml / ml
            self.note("analysis.liquid.ml", "model said %d ml, user set %d ml: numbers scaled by %s"
                      % (ml, self.volume_ml, _fmt(factor)))
            self.scale(result, factor)
        final_ml = self.volume_ml if self.volume_ml is not None else ml
        result["analysis"]["liquid"] = {
            "ml": final_ml,
            "by": "you" if self.volume_ml is not None else "guess",
            "source": drink["source"],
        }
        title = drink_title(result["title"], final_ml)
        if title != result["title"]:
            self.note("title", "rewritten to end with the drink volume")
            result["title"] = title
        if "drink" in self.vocab and "drink" not in result["tags"]:
            self.note("tags", "added 'drink'")
            result["tags"].append("drink")

    def scale(self, result: Dict[str, Any], factor: float) -> None:
        """Multiply every amount by ``factor`` and bound the products again."""
        for key in ("kcal", "kcal_low", "kcal_high"):
            result[key] = self.scaled(key, result[key], factor, KCAL_MAX, digits=0)
        for key, high in MEAL_MACRO_MAX.items():
            result[key] = self.scaled(key, result[key], factor, high, digits=1)
        for index, item in enumerate(result["analysis"]["items"]):
            path = "analysis.items[%d]" % index
            item["grams"] = self.scaled(path + ".grams", item["grams"], factor, ITEM_GRAMS_MAX, digits=0)
            item["kcal"] = self.scaled(path + ".kcal", item["kcal"], factor, KCAL_MAX, digits=0)
            for key, high in ITEM_MACRO_MAX.items():
                item[key] = self.scaled("%s.%s" % (path, key), item[key], factor, high, digits=1)

    def scaled(self, path: str, value: float, factor: float, high: float, digits: int) -> float:
        product = value * factor
        if product > high:
            self.note(path, "%s after scaling, set to %s" % (_fmt(product), high))
            product = high
        return _round(product, digits)
