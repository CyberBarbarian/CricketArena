"""Offline Commander card encyclopedia CLI & helper for CricketArena contestants.

Uses only the Python 3.12 standard library. Works inside an isolated contestant
workspace containing `rules/cards.json`, `rules/pool.json`, and `legality.py`.
"""
from __future__ import annotations

import argparse
from collections import Counter
import difflib
import importlib.util
import json
from pathlib import Path
import re
import sys
import unicodedata

VALID_COLORS = frozenset("WUBRG")
WUBRG_ORDER = "WUBRG"
TYPE_CATEGORIES = (
    ("Lands", "Land"),
    ("Creatures", "Creature"),
    ("Instants", "Instant"),
    ("Sorceries", "Sorcery"),
    ("Artifacts", "Artifact"),
    ("Enchantments", "Enchantment"),
    ("Planeswalkers", "Planeswalker"),
)


def _candidate_roots(explicit_catalog: Path | None = None) -> list[Path]:
    roots: list[Path] = []
    if explicit_catalog is not None:
        resolved = explicit_catalog.resolve()
        roots.append(resolved.parent.parent if resolved.parent.name == "rules" else resolved.parent)
    here = Path(__file__).resolve().parent
    for base in (Path.cwd(), here, here.parent):
        if base not in roots:
            roots.append(base)
    return roots


def find_catalog_path(explicit: Path | None = None) -> Path:
    if explicit is not None:
        if explicit.is_file():
            return explicit
        raise FileNotFoundError(f"catalog file not found: {explicit}")
    for root in _candidate_roots():
        candidate = root / "rules" / "cards.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("could not locate rules/cards.json in workspace")


def find_pool_path(explicit_catalog: Path | None = None) -> Path | None:
    for root in _candidate_roots(explicit_catalog):
        candidate = root / "rules" / "pool.json"
        if candidate.is_file():
            return candidate
    return None


def find_format_path(explicit_catalog: Path | None = None) -> Path | None:
    for root in _candidate_roots(explicit_catalog):
        candidate = root / "rules" / "format.json"
        if candidate.is_file():
            return candidate
    return None


def load_catalog(path: Path | None = None) -> dict[str, dict]:
    catalog_path = find_catalog_path(path)
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    return data["cards"] if isinstance(data, dict) and "cards" in data else data


def load_pool(explicit_catalog: Path | None = None) -> dict | None:
    pool_path = find_pool_path(explicit_catalog)
    if pool_path is None:
        return None
    return json.loads(pool_path.read_text(encoding="utf-8"))


_LEGALITY_CACHE: dict[Path, tuple[int, object]] = {}


def load_legality_module(explicit_catalog: Path | None = None):
    for root in _candidate_roots(explicit_catalog):
        for candidate in (root / "legality.py", root / "src" / "legality.py"):
            mod_path = candidate.resolve()
            if mod_path.is_file():
                mtime_ns = mod_path.stat().st_mtime_ns
                cached = _LEGALITY_CACHE.get(mod_path)
                if cached is not None and cached[0] == mtime_ns:
                    return cached[1]
                spec = importlib.util.spec_from_file_location("_cricket_legality", mod_path)
                if spec and spec.loader:
                    module = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(module)
                    _LEGALITY_CACHE[mod_path] = (mtime_ns, module)
                    return module
    raise FileNotFoundError("could not locate legality.py in workspace")


def _load_bracket_context(explicit_catalog: Path | None = None, legality_mod=None) -> dict:
    if legality_mod is None:
        try:
            legality_mod = load_legality_module(explicit_catalog)
        except Exception:
            legality_mod = None

    game_changers = dict(getattr(legality_mod, "GAME_CHANGERS", {})) if legality_mod else {}
    fast_mana = frozenset(getattr(legality_mod, "PERMANENT_FAST_MANA", ())) if legality_mod else frozenset()
    mld = frozenset(getattr(legality_mod, "MASS_LAND_DENIAL", ())) if legality_mod else frozenset()
    extra_turns = frozenset(getattr(legality_mod, "EXTRA_TURNS", ())) if legality_mod else frozenset()
    one_card_engines = (
        frozenset(getattr(legality_mod, "ONE_CARD_COMBO_ENGINES", ())) if legality_mod else frozenset()
    )
    default_bracket = 5
    extra_banned: tuple[str, ...] = ()
    load_defaults = getattr(legality_mod, "load_format_defaults", None) if legality_mod else None
    if callable(load_defaults):
        try:
            default_bracket, extra_banned = load_defaults(find_format_path(explicit_catalog))
        except Exception:
            default_bracket, extra_banned = 5, ()

    return {
        "game_changers": game_changers,
        "fast_mana": fast_mana,
        "mld": mld,
        "extra_turns": extra_turns,
        "one_card_engines": one_card_engines,
        "default_bracket": default_bracket,
        "extra_banned": frozenset(extra_banned),
    }


def _card_bracket_tags(name: str, bracket_ctx: dict | None = None) -> list[str]:
    ctx = bracket_ctx if bracket_ctx is not None else _load_bracket_context()
    tags: list[str] = []
    gc_cat = ctx["game_changers"].get(name)
    if gc_cat is not None:
        short_cat = "Fast Mana" if gc_cat == "Permanent Fast Mana" else gc_cat
        tags.append(f"[GC: {short_cat}]")
    if name in ctx["mld"]:
        tags.append("[MLD]")
    if name in ctx.get("extra_turns", ()):
        tags.append("[Extra Turn]")
    if name in ctx["one_card_engines"]:
        tags.append("[1-Card Combo]")
    if name in ctx["extra_banned"]:
        tags.append("[Season Banned]")
    return tags


def _annotate_card_json(name: str, card: dict, bracket_ctx: dict | None = None) -> dict:
    ctx = bracket_ctx if bracket_ctx is not None else _load_bracket_context()
    gc_cat = ctx["game_changers"].get(name)
    return {
        **card,
        "game_changer": gc_cat is not None,
        "game_changer_category": gc_cat,
        "fast_mana": name in ctx["fast_mana"],
        "mld": name in ctx["mld"],
        "extra_turn": name in ctx.get("extra_turns", ()),
        "bracket_tags": _card_bracket_tags(name, ctx),
    }


def parse_color_identity(raw: str) -> frozenset[str]:
    """Parse a color identity specifier like 'RG', 'W,U', '{B}{G}', or 'C'/'' for colorless."""
    cleaned = raw.strip().upper()
    if not cleaned or cleaned in {"C", "COLORLESS", "NONE"}:
        return frozenset()
    stripped = re.sub(r"[\s,{}/|+-]+", "", cleaned)
    if stripped == "C":
        return frozenset()
    bad = set(stripped) - VALID_COLORS
    if bad:
        bad_str = ", ".join(sorted(bad))
        raise ValueError(f"invalid color identity letter(s): {bad_str} (expected subset of WUBRG or C)")
    return frozenset(stripped)


def format_ci(ci_str: str) -> str:
    if not ci_str:
        return "C"
    present = set(ci_str)
    ordered = "".join(c for c in WUBRG_ORDER if c in present)
    return ordered or "C"


def fold_name(name: str) -> str:
    """Fold diacritics, ligatures, punctuation, and case for forgiving card lookup."""
    text = name.replace("Æ", "AE").replace("æ", "ae").replace("œ", "oe").replace("Œ", "OE")
    norm = unicodedata.normalize("NFKD", text)
    ascii_only = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", ascii_only.lower())


def _compile_matcher(pattern: str) -> re.Pattern[str]:
    try:
        return re.compile(pattern, re.IGNORECASE)
    except re.error:
        return re.compile(re.escape(pattern), re.IGNORECASE)


def _compile_type_matcher(type_query: str):
    if re.search(r"[|^$()\[\]\\*+?{}]", type_query):
        pat = _compile_matcher(type_query)
        return lambda card_types: bool(pat.search(card_types))
    token_pats = [
        re.compile(rf"(?<![a-z0-9-]){re.escape(tok.lower())}(?![a-z0-9-])")
        for tok in type_query.split()
        if tok
    ]
    return lambda card_types: all(p.search(card_types.lower()) for p in token_pats)


def _matches_type(card_types: str, type_query: str) -> bool:
    return _compile_type_matcher(type_query)(card_types)


def _is_partner_capable(card: dict) -> bool:
    return any(k in card for k in ("partner", "with", "choose", "background", "doctor", "companion"))


def _can_pair_with(name_a: str, card_a: dict, name_b: str, card_b: dict) -> bool:
    if name_a == name_b:
        return False
    for left_name, left, right_name, right in (
        (name_a, card_a, name_b, card_b),
        (name_b, card_b, name_a, card_a),
    ):
        if not left.get("leader"):
            continue
        if left.get("choose") and right.get("background"):
            return True
        if not right.get("leader"):
            continue
        if left.get("doctor") and right.get("companion"):
            return True
        if left.get("with") == right_name and right.get("with") == left_name:
            return True
        if "partner" in left and left["partner"] == right.get("partner"):
            return True
    return False


def _lookup_canonical_name(query: str, cards: dict[str, dict]) -> str | None:
    """Fast O(N) single-pass lookup (exact, case-insensitive, or folded) without fuzzy suggestions."""
    if query in cards:
        return query
    lower_query = query.strip().lower()
    if not lower_query:
        return None
    for name in cards:
        if name.lower() == lower_query:
            return name
    folded_query = fold_name(query)
    if folded_query:
        hits = [name for name in cards if fold_name(name) == folded_query]
        if len(hits) == 1:
            return hits[0]
    return None


def _build_partner_predicate(partner_spec: str | None, cards: dict[str, dict]):
    if partner_spec is None:
        return lambda _name, card: bool(card.get("leader"))
    spec = partner_spec.strip()
    lower = spec.lower()
    if lower in {"", "any", "true", "1", "yes"}:
        return lambda _name, card: _is_partner_capable(card)
    if lower == "ordinary":
        return lambda _name, card: card.get("partner") == "ordinary"
    if lower == "partner":
        return lambda _name, card: "partner" in card or "with" in card
    if lower == "with":
        return lambda _name, card: "with" in card
    if lower in {"background", "choose"}:
        return lambda _name, card: bool(card.get("background") or card.get("choose"))
    if lower in {"doctor", "companion"}:
        return lambda _name, card: bool(card.get("doctor") or card.get("companion"))
    target_name = _lookup_canonical_name(spec, cards)
    if target_name is not None:
        target_card = cards[target_name]
        return lambda name, card: _can_pair_with(target_name, target_card, name, card)
    # Fallback: substring match on partner subtype (e.g. "Friends forever", "Survivors").
    return lambda _name, card: isinstance(card.get("partner"), str) and lower in card["partner"].lower()


def filter_cards(
    cards: dict[str, dict],
    *,
    commanders_only: bool = False,
    ci: str | None = None,
    exact_ci: bool = False,
    types: list[str] | None = None,
    texts: list[str] | None = None,
    name_query: str | None = None,
    cmc_min: int | None = None,
    cmc_max: int | None = None,
    partner: str | None = None,
    max_bracket: int | None = None,
    extra_banned: tuple[str, ...] | list[str] | set[str] | frozenset[str] | None = None,
    bracket_ctx: dict | None = None,
    sort_by: str = "cmc",
) -> list[tuple[str, dict]]:
    """Filter catalog cards and return deterministically sorted (name, card) pairs."""
    target_ci = parse_color_identity(ci) if ci is not None else None
    text_matchers = [_compile_matcher(t) for t in (texts or [])]
    name_matcher = _compile_matcher(name_query) if name_query else None
    type_matchers = [_compile_type_matcher(q) for q in (types or [])]
    partner_predicate = _build_partner_predicate(partner, cards) if commanders_only else None

    excluded: set[str] = set()
    if max_bracket is not None:
        if type(max_bracket) is not int or not 1 <= max_bracket <= 5:
            raise ValueError(f"invalid max_bracket: {max_bracket!r} (expected integer 1..5)")
        ctx = bracket_ctx if bracket_ctx is not None else _load_bracket_context()
        excluded.update(ctx["extra_banned"] if extra_banned is None else extra_banned)
        if max_bracket <= 3:
            excluded |= ctx["fast_mana"] | ctx["mld"] | ctx["one_card_engines"]
        if max_bracket <= 2:
            excluded |= set(ctx["game_changers"])
        if max_bracket == 1:
            excluded |= ctx.get("extra_turns", frozenset())
    elif extra_banned is not None:
        excluded.update(extra_banned)

    results: list[tuple[str, dict]] = []
    for name, card in cards.items():
        if excluded and name in excluded:
            continue
        if partner_predicate is not None and not partner_predicate(name, card):
            continue
        if target_ci is not None:
            card_ci = frozenset(card.get("id", ""))
            if exact_ci:
                if card_ci != target_ci:
                    continue
            elif not card_ci <= target_ci:
                continue
        cmc = card.get("cmc", 0)
        if cmc_min is not None and cmc < cmc_min:
            continue
        if cmc_max is not None and cmc > cmc_max:
            continue
        if name_matcher is not None and not name_matcher.search(name):
            continue
        if type_matchers:
            card_types = card.get("types", "")
            if not all(m(card_types) for m in type_matchers):
                continue
        if text_matchers:
            card_text = card.get("text", "")
            if not all(m.search(card_text) for m in text_matchers):
                continue
        results.append((name, card))

    if commanders_only and target_ci is not None and not exact_ci:
        # Rank exact color-identity matches before subset commanders, then CMC, then name.
        results.sort(
            key=lambda item: (
                frozenset(item[1].get("id", "")) != target_ci,
                item[1].get("cmc", 0) if sort_by == "cmc" else 0,
                item[0].lower(),
            )
        )
    elif sort_by == "name":
        results.sort(key=lambda item: item[0].lower())
    else:
        results.sort(key=lambda item: (item[1].get("cmc", 0), item[0].lower()))
    return results


def _flags_summary(card: dict) -> list[str]:
    flags: list[str] = []
    if card.get("leader"):
        flags.append("leader")
    if "partner" in card:
        flags.append(f"partner:{card['partner']}" if card["partner"] != "ordinary" else "partner")
    if "with" in card:
        flags.append(f"partner-with:{card['with']}")
    if card.get("choose"):
        flags.append("choose-background")
    if card.get("background"):
        flags.append("background")
    if card.get("doctor"):
        flags.append("doctor")
    if card.get("companion"):
        flags.append("doctor's-companion")
    if card.get("choice"):
        flags.append("choose-color")
    if "rule" in card:
        flags.append(f"rulebreaker:{card['rule']}")
    if "max" in card:
        flags.append(f"max:{card['max']}")
    return flags


def format_card_line(
    name: str,
    card: dict,
    *,
    show_preview: bool = True,
    bracket_ctx: dict | None = None,
) -> str:
    mc = card.get("mc") or "-"
    cmc = card.get("cmc", 0)
    ci = format_ci(card.get("id", ""))
    parts = [name, f"{mc} (CMC {cmc})", f"CI:{ci}", card.get("types", "")]
    if "pt" in card:
        parts.append(card["pt"])
    if "loyalty" in card:
        parts.append(f"L:{card['loyalty']}")
    if "defense" in card:
        parts.append(f"D:{card['defense']}")
    line = " | ".join(parts)
    flags = _flags_summary(card)
    if flags:
        line += f" [{', '.join(flags)}]"
    btags = _card_bracket_tags(name, bracket_ctx)
    if btags:
        line += " " + " ".join(btags)
    if not show_preview:
        return line
    raw_text = card.get("text", "").strip()
    if raw_text:
        preview = " / ".join(s.strip() for s in raw_text.splitlines() if s.strip())
        if len(preview) > 150:
            preview = preview[:147].rstrip() + "..."
        return f"{line}\n  {preview}"
    return line


def resolve_card_name(query: str, cards: dict[str, dict]) -> tuple[str | None, list[str]]:
    """Resolve a card name (exact, case-insensitive, or folded) or return suggestions."""
    if query in cards:
        return query, []

    lower_query = query.strip().lower()
    lower_map = {n.lower(): n for n in cards}
    if lower_query in lower_map:
        return lower_map[lower_query], []

    folded_query = fold_name(query)
    if folded_query:
        folded_hits = [n for n in cards if fold_name(n) == folded_query]
        if len(folded_hits) == 1:
            return folded_hits[0], []

    # Build close-match suggestions combining substring hits and fuzzy matches.
    suggestions: list[str] = []
    if lower_query:
        sub_hits = [n for n in cards if lower_query in n.lower()]
        sub_hits.sort(key=lambda n: (not n.lower().startswith(lower_query), len(n), n.lower()))
        suggestions.extend(sub_hits[:5])

    fuzzy_lower = difflib.get_close_matches(lower_query, lower_map.keys(), n=6, cutoff=0.55)
    for key in fuzzy_lower:
        canonical = lower_map[key]
        if canonical not in suggestions:
            suggestions.append(canonical)

    if not suggestions and folded_query:
        folded_map = {fold_name(n): n for n in cards}
        for key in difflib.get_close_matches(folded_query, folded_map.keys(), n=5, cutoff=0.55):
            canonical = folded_map[key]
            if canonical not in suggestions:
                suggestions.append(canonical)

    return None, suggestions[:6]


def format_card_detail(name: str, card: dict, *, bracket_ctx: dict | None = None) -> str:
    lines = [
        f"=== {name} ===",
        f"Mana Cost: {card.get('mc') or '(none)'} (CMC {card.get('cmc', 0)})",
        f"Color Identity: {format_ci(card.get('id', ''))}",
        f"Types: {card.get('types', '')}",
    ]
    if "pt" in card:
        lines.append(f"P/T: {card['pt']}")
    if "loyalty" in card:
        lines.append(f"Loyalty: {card['loyalty']}")
    if "defense" in card:
        lines.append(f"Defense: {card['defense']}")

    legality_parts = _flags_summary(card)
    if "max" not in card:
        legality_parts.append("max:1")
    if "exceptions" in card:
        legality_parts.append(f"exceptions:{','.join(card['exceptions'])}")
    lines.append(f"Legality: {', '.join(legality_parts)}")
    btags = _card_bracket_tags(name, bracket_ctx)
    if btags:
        lines.append(f"Bracket Tags: {' '.join(btags)}")

    text = card.get("text", "").strip()
    if text:
        lines.append("Oracle Text:")
        for tline in text.splitlines():
            lines.append(f"  {tline}")
    else:
        lines.append("Oracle Text: (none)")
    return "\n".join(lines)


def _read_unique_json(path: Path):
    def _hook(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate JSON key")
        return obj

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_hook)


def analyze_deck(
    deck_obj,
    cards: dict[str, dict],
    legality_mod,
    *,
    bracket: int | None = None,
    extra_banned: tuple[str, ...] | list[str] | set[str] | frozenset[str] | None = None,
    format_path: Path | None = None,
) -> dict:
    """Validate deck via legality.validate_deck and compute bracket, color identity, curve, and types."""
    default_bracket = 5
    default_extra: tuple[str, ...] = ()
    load_defaults = getattr(legality_mod, "load_format_defaults", None)
    if callable(load_defaults):
        default_bracket, default_extra = load_defaults(format_path)
    target_bracket = default_bracket if bracket is None else bracket
    target_extra = default_extra if extra_banned is None else tuple(extra_banned)

    legal = True
    error: str | None = None
    suggestions: list[str] = []
    try:
        try:
            legality_mod.validate_deck(deck_obj, bracket=target_bracket, extra_banned=target_extra)
        except TypeError:
            legality_mod.validate_deck(deck_obj)
    except Exception as exc:
        legal = False
        error = str(exc)
        # Offer close-match suggestions only when the error names an unknown card.
        if ":" in error and "unknown" in error.lower():
            maybe_name = error.split(":", 1)[1].strip()
            _, suggestions = resolve_card_name(maybe_name, cards)

    classify_fn = getattr(legality_mod, "classify_deck_bracket", None)
    if callable(classify_fn) and isinstance(deck_obj, dict):
        bracket_info = classify_fn(deck_obj)
    else:
        bracket_info = {
            "min_bracket": 2,
            "game_changers": [],
            "fast_mana": [],
            "mld": [],
            "two_card_combos": [],
            "one_card_engines": [],
        }

    commanders = deck_obj.get("commanders", []) if isinstance(deck_obj, dict) else []
    main = deck_obj.get("main", {}) if isinstance(deck_obj, dict) else {}
    if not isinstance(commanders, list):
        commanders = []
    if not isinstance(main, dict):
        main = {}

    cmd_count = len(commanders)
    main_count = sum(v for v in main.values() if isinstance(v, int) and not isinstance(v, bool))
    total_count = cmd_count + main_count

    ci_letters: set[str] = set()
    extra_choices = 0
    rulebreaker: str | None = None
    commander_info: list[dict] = []
    for name in commanders:
        if isinstance(name, str) and name in cards:
            c = cards[name]
            ci_letters.update(c.get("id", ""))
            if c.get("choice"):
                extra_choices += 1
            if "rule" in c and rulebreaker is None:
                rulebreaker = c["rule"]
            commander_info.append({
                "name": name,
                "mc": c.get("mc", ""),
                "cmc": c.get("cmc", 0),
                "id": format_ci(c.get("id", "")),
                "types": c.get("types", ""),
            })
        else:
            commander_info.append({"name": str(name), "unknown": True})

    ci_display = format_ci("".join(sorted(ci_letters)))
    if extra_choices:
        ci_display = f"{ci_display} (+{extra_choices} chosen color)"

    counts: Counter[str] = Counter()
    for name in commanders:
        if isinstance(name, str):
            counts[name] += 1
    for name, qty in main.items():
        if isinstance(name, str) and isinstance(qty, int) and not isinstance(qty, bool) and qty > 0:
            counts[name] += qty

    type_counts: dict[str, int] = {label: 0 for label, _ in TYPE_CATEGORIES}
    other_types = 0
    unknown_cards: list[str] = []
    curve: dict[str, int] = {"0": 0, "1": 0, "2": 0, "3": 0, "4": 0, "5": 0, "6": 0, "7+": 0}
    nonland_total = 0
    nonland_cmc_sum = 0

    for name, qty in counts.items():
        card = cards.get(name)
        if card is None:
            unknown_cards.append(name)
            continue
        type_words = set(card.get("types", "").split())
        matched_any = False
        for label, keyword in TYPE_CATEGORIES:
            if keyword in type_words:
                type_counts[label] += qty
                matched_any = True
        if not matched_any:
            other_types += qty

        if "Land" not in type_words:
            cmc = card.get("cmc", 0)
            bucket = "7+" if cmc >= 7 else str(cmc)
            curve[bucket] += qty
            nonland_total += qty
            nonland_cmc_sum += cmc * qty

    avg_cmc = round(nonland_cmc_sum / nonland_total, 2) if nonland_total else 0.0

    return {
        "legal": legal,
        "error": error,
        "suggestions": suggestions,
        "target_bracket": target_bracket,
        "extra_banned": list(target_extra),
        "estimated_bracket": bracket_info["min_bracket"],
        "game_changers": bracket_info["game_changers"],
        "fast_mana": bracket_info["fast_mana"],
        "mld": bracket_info["mld"],
        "extra_turns": bracket_info.get("extra_turns", []),
        "two_card_combos": bracket_info["two_card_combos"],
        "spellbook_combos": bracket_info.get("spellbook_combos", []),
        "one_card_engines": bracket_info["one_card_engines"],
        "bracket": bracket_info,
        "commanders": commander_info,
        "color_identity": ci_display,
        "rulebreaker": rulebreaker,
        "total_cards": total_count,
        "commander_cards": cmd_count,
        "main_cards": main_count,
        "nonland_cards": nonland_total,
        "avg_nonland_cmc": avg_cmc,
        "mana_curve": curve,
        "types": type_counts,
        "other_types": other_types,
        "unknown_cards": sorted(unknown_cards),
    }


def format_deck_report(path: Path, report: dict) -> str:
    lines = [f"Deck: {path}"]
    if report["legal"]:
        lines.append("Status: LEGAL")
    else:
        lines.append(f"Status: ILLEGAL ({report['error']})")
        if report["suggestions"]:
            lines.append(f"  Did you mean: {', '.join(report['suggestions'])}")

    lines.append(f"Commander Color Identity: {report['color_identity']}")
    if report["rulebreaker"]:
        lines.append(f"Rulebreaker Exception: {report['rulebreaker']}")
    for cmd in report["commanders"]:
        if cmd.get("unknown"):
            lines.append(f"  Commander: {cmd['name']} (not in catalog)")
        else:
            lines.append(f"  Commander: {cmd['name']} | {cmd['mc'] or '-'} | CI:{cmd['id']} | {cmd['types']}")
    lines.append(
        f"Total Cards: {report['total_cards']}/100 "
        f"({report['commander_cards']} commander + {report['main_cards']} main)"
    )
    if report["unknown_cards"]:
        lines.append(f"Unknown Cards: {', '.join(report['unknown_cards'])}")
    if "estimated_bracket" in report:
        target_b = report.get("target_bracket", 5)
        lines.append(f"Estimated Bracket: {report['estimated_bracket']} (Target Bracket: {target_b})")
        gcs = report.get("game_changers", [])
        lines.append(f"Game Changers ({len(gcs)}): {', '.join(gcs) if gcs else 'none'}")
        fms = report.get("fast_mana", [])
        lines.append(f"Permanent Fast Mana ({len(fms)}): {', '.join(fms) if fms else 'none'}")
        mlds = report.get("mld", [])
        lines.append(f"Mass Land Denial ({len(mlds)}): {', '.join(mlds) if mlds else 'none'}")
        ets = report.get("extra_turns", [])
        lines.append(f"Extra Turns ({len(ets)}): {', '.join(ets) if ets else 'none'}")
        sb_combos = report.get("spellbook_combos", [])
        if sb_combos:
            combos = [f"{' + '.join(c['cards'])} [{c['bracket_tag']}:{c['id']}]" for c in sb_combos[:10]]
            if len(sb_combos) > 10:
                combos.append(f"... (+{len(sb_combos) - 10} more)")
        else:
            combos = [f"{a} + {b}" for a, b in report.get("two_card_combos", [])]
        combos.extend(f"{e} (1-card engine)" for e in report.get("one_card_engines", []))
        lines.append(f"Detected Combos ({len(combos)}): {'; '.join(combos) if combos else 'none'}")

    lines.append("")
    lines.append("Type Breakdown:")
    type_sum = 0
    for label, _ in TYPE_CATEGORIES:
        count = report["types"][label]
        type_sum += count
        lines.append(f"  {label:<14} {count:>3}")
    if report["other_types"]:
        lines.append(f"  {'Other':<14} {report['other_types']:>3}")
    if type_sum > report["total_cards"]:
        lines.append("  (multi-type cards such as Artifact Creatures are counted in each matching type)")

    lines.append("")
    lines.append(
        f"Mana Curve (nonlands: {report['nonland_cards']}, avg CMC: {report['avg_nonland_cmc']:.2f}):"
    )
    max_bucket = max(report["mana_curve"].values(), default=0)
    scale = 30 / max_bucket if max_bucket > 30 else 1.0
    for bucket in ("0", "1", "2", "3", "4", "5", "6", "7+"):
        count = report["mana_curve"][bucket]
        bar = "#" * max(1, round(count * scale)) if count else ""
        lines.append(f"  {bucket:>2} | {count:>3} | {bar}")

    return "\n".join(lines)


def _cmd_search(args, cards: dict[str, dict], *, commanders_only: bool) -> int:
    ctx = _load_bracket_context(args.catalog)
    try:
        matches = filter_cards(
            cards,
            commanders_only=commanders_only,
            ci=args.ci,
            exact_ci=args.exact_ci,
            types=args.type,
            texts=args.text,
            name_query=args.name,
            cmc_min=args.cmc_min,
            cmc_max=args.cmc_max,
            partner=getattr(args, "partner", None),
            max_bracket=getattr(args, "max_bracket", None),
            bracket_ctx=ctx,
            sort_by=args.sort,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    total = len(matches)
    shown = matches if args.limit <= 0 else matches[: args.limit]
    if args.json:
        payload = {
            "total": total,
            "shown": len(shown),
            "results": [{"name": n, **_annotate_card_json(n, c, ctx)} for n, c in shown],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if not shown:
        print("Found 0 matches.")
        return 0

    print(f"Found {total} match{'es' if total != 1 else ''} (showing {len(shown)}):")
    for name, card in shown:
        print(format_card_line(name, card, bracket_ctx=ctx))
    return 0


def _cmd_show(args, cards: dict[str, dict], pool: dict | None) -> int:
    ctx = _load_bracket_context(args.catalog)
    banned = set(pool.get("banned", ())) if pool else set()
    unavailable = set(pool.get("unavailable", ())) if pool else set()
    banned_lower = {n.lower(): n for n in banned}
    unavail_lower = {n.lower(): n for n in unavailable}

    found_records: list[dict] = []
    missing_records: list[dict] = []
    exit_code = 0

    for query in args.names:
        canonical, suggestions = resolve_card_name(query, cards)
        if canonical is not None:
            card = cards[canonical]
            found_records.append({"query": query, "name": canonical, **_annotate_card_json(canonical, card, ctx)})
            if not args.json:
                if canonical != query:
                    print(f'(Matched "{query}" -> "{canonical}")')
                print(format_card_detail(canonical, card, bracket_ctx=ctx))
                print()
            continue

        exit_code = 1
        lower_q = query.strip().lower()
        exact_status = False
        reason = "not found in legal Commander catalog"
        if lower_q in banned_lower:
            reason = f'banned in Commander: "{banned_lower[lower_q]}"'
            exact_status = True
        elif lower_q in unavail_lower:
            reason = f'unavailable (no playable SA-engine script): "{unavail_lower[lower_q]}"'
            exact_status = True
        shown_suggestions = [] if exact_status else suggestions
        missing_records.append({"query": query, "reason": reason, "suggestions": shown_suggestions})
        if not args.json:
            print(f'Card "{query}": {reason}', file=sys.stderr)
            if shown_suggestions:
                print(f"  Close matches: {', '.join(shown_suggestions)}", file=sys.stderr)

    if args.json:
        print(
            json.dumps(
                {"found": found_records, "missing": missing_records},
                ensure_ascii=False,
                indent=2,
            )
        )
    return exit_code


def _cmd_deck(args, cards: dict[str, dict]) -> int:
    deck_path: Path = args.deck_file
    if not deck_path.is_file():
        print(f"Error: deck file not found: {deck_path}", file=sys.stderr)
        return 2
    try:
        deck_obj = _read_unique_json(deck_path)
    except (OSError, ValueError) as exc:
        print(f"Error reading {deck_path}: {exc}", file=sys.stderr)
        return 1

    legality_mod = load_legality_module(args.catalog)
    try:
        report = analyze_deck(
            deck_obj,
            cards,
            legality_mod,
            bracket=getattr(args, "bracket", None),
            format_path=find_format_path(args.catalog),
        )
    except (OSError, ValueError) as exc:
        print(f"Error reading format rules: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_deck_report(deck_path, report))
    return 0 if report["legal"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="card_search.py",
        description="Offline Commander card catalog search, lookup, and deck validation.",
    )
    parser.add_argument(
        "--catalog",
        type=Path,
        default=None,
        help="Optional explicit path to rules/cards.json",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    cmd_p = sub.add_parser("commanders", help="Search legal commanders")
    cmd_p.add_argument("--ci", help="Max color identity (e.g. WUBRG, UG, R, or C for colorless)")
    cmd_p.add_argument("--exact-ci", action="store_true", help="Require exact color identity match")
    cmd_p.add_argument("--type", action="append", help="Type line filter (repeatable; regex or words)")
    cmd_p.add_argument("--text", action="append", help="Oracle text regex/substring filter (repeatable)")
    cmd_p.add_argument("--name", help="Card name regex/substring filter")
    cmd_p.add_argument("--cmc-min", type=int, help="Minimum mana value (CMC)")
    cmd_p.add_argument("--cmc-max", type=int, help="Maximum mana value (CMC)")
    cmd_p.add_argument(
        "--partner",
        nargs="?",
        const="any",
        default=None,
        help="Filter to partner-capable commanders (or specify kind / exact commander name to pair with)",
    )
    cmd_p.add_argument(
        "--max-bracket",
        type=int,
        choices=(1, 2, 3, 4, 5),
        default=None,
        help="Exclude cards illegal in the given Commander Bracket (1..5) or season extra_banned",
    )
    cmd_p.add_argument("--sort", choices=("cmc", "name"), default="cmc", help="Sort order")
    cmd_p.add_argument("--limit", type=int, default=25, help="Max results (0 = unlimited)")
    cmd_p.add_argument("--json", action="store_true", help="Output JSON")

    search_p = sub.add_parser("search", help="Search legal cards fitting a commander color identity")
    search_p.add_argument("--ci", help="Commander color identity (e.g. BG, WU, or C for colorless)")
    search_p.add_argument("--exact-ci", action="store_true", help="Require exact color identity match")
    search_p.add_argument("--type", action="append", help="Type line filter (repeatable; regex or words)")
    search_p.add_argument("--text", action="append", help="Oracle text regex/substring filter (repeatable)")
    search_p.add_argument("--name", help="Card name regex/substring filter")
    search_p.add_argument("--cmc-min", type=int, help="Minimum mana value (CMC)")
    search_p.add_argument("--cmc-max", type=int, help="Maximum mana value (CMC)")
    search_p.add_argument(
        "--max-bracket",
        type=int,
        choices=(1, 2, 3, 4, 5),
        default=None,
        help="Exclude cards illegal in the given Commander Bracket (1..5) or season extra_banned",
    )
    search_p.add_argument("--sort", choices=("cmc", "name"), default="cmc", help="Sort order")
    search_p.add_argument("--limit", type=int, default=30, help="Max results (0 = unlimited)")
    search_p.add_argument("--json", action="store_true", help="Output JSON")

    show_p = sub.add_parser("show", help="Show full card details and legality metadata")
    show_p.add_argument("names", nargs="+", help="One or more card names to look up")
    show_p.add_argument("--json", action="store_true", help="Output JSON")

    deck_p = sub.add_parser("deck", help="Validate deck.json and print curve & type stats")
    deck_p.add_argument("deck_file", nargs="?", type=Path, default=Path("deck.json"))
    deck_p.add_argument(
        "--bracket",
        type=int,
        choices=(1, 2, 3, 4, 5),
        default=None,
        help="Validate against Commander Bracket 1..5 (defaults to rules/format.json or 5)",
    )
    deck_p.add_argument("--json", action="store_true", help="Output JSON")

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = build_parser()
    args = parser.parse_args(argv)
    cards = load_catalog(args.catalog)

    if args.command == "commanders":
        return _cmd_search(args, cards, commanders_only=True)
    if args.command == "search":
        return _cmd_search(args, cards, commanders_only=False)
    if args.command == "show":
        return _cmd_show(args, cards, load_pool(args.catalog))
    if args.command == "deck":
        return _cmd_deck(args, cards)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
