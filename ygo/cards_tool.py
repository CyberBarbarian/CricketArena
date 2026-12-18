"""Self-contained YGOPro / MyCard card database & archetype explorer.

Pure Python 3.12+ stdlib + sqlite3. Works on Windows (.cache/mycard or
workspace rules/) and WSL2/Linux (~/.local/share/cricketarena-mycard/current).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tarfile
from typing import Any
import zipfile

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent if HERE.name == "ygo" else HERE
DEFAULT_WSL_DISTRO = os.environ.get("CRICKETARENA_WSL_DISTRO", "Ubuntu-24.04")
DEFAULT_MYCARD_ROOT = Path(
    os.environ.get("CRICKETARENA_MYCARD", Path.home() / ".local/share/cricketarena-mycard/current")
)

# Card type bitmasks (core/common.h)
TYPE_MONSTER = 0x1
TYPE_SPELL = 0x2
TYPE_TRAP = 0x4
TYPE_NORMAL = 0x10
TYPE_EFFECT = 0x20
TYPE_FUSION = 0x40
TYPE_RITUAL = 0x80
TYPE_TRAPMONSTER = 0x100
TYPE_SPIRIT = 0x200
TYPE_UNION = 0x400
TYPE_DUAL = 0x800
TYPE_TUNER = 0x1000
TYPE_SYNCHRO = 0x2000
TYPE_TOKEN = 0x4000
TYPE_QUICKPLAY = 0x10000
TYPE_CONTINUOUS = 0x20000
TYPE_EQUIP = 0x40000
TYPE_FIELD = 0x80000
TYPE_COUNTER = 0x100000
TYPE_FLIP = 0x200000
TYPE_TOON = 0x400000
TYPE_XYZ = 0x800000
TYPE_PENDULUM = 0x1000000
TYPE_SPSUMMON = 0x2000000
TYPE_LINK = 0x4000000
TYPES_EXTRA_DECK = TYPE_FUSION | TYPE_SYNCHRO | TYPE_XYZ | TYPE_LINK

CARD_ARTWORK_VERSIONS_OFFSET = 20
EXTRA_SETCODE: dict[int, tuple[int, ...]] = {
    8512558: (0x8F, 0x54, 0x59, 0x82, 0x13A),
    55088578: (0x8F, 0x54, 0x59, 0x82, 0x13A),
}

TYPE_LABELS: list[tuple[int, str, str]] = [
    (TYPE_MONSTER, "monster", "怪兽"),
    (TYPE_SPELL, "spell", "魔法"),
    (TYPE_TRAP, "trap", "陷阱"),
    (TYPE_NORMAL, "normal", "通常"),
    (TYPE_EFFECT, "effect", "效果"),
    (TYPE_FUSION, "fusion", "融合"),
    (TYPE_RITUAL, "ritual", "仪式"),
    (TYPE_SYNCHRO, "synchro", "同调"),
    (TYPE_XYZ, "xyz", "超量"),
    (TYPE_PENDULUM, "pendulum", "灵摆"),
    (TYPE_LINK, "link", "连接"),
    (TYPE_TUNER, "tuner", "调整"),
    (TYPE_FLIP, "flip", "反转"),
    (TYPE_SPIRIT, "spirit", "灵魂"),
    (TYPE_UNION, "union", "同盟"),
    (TYPE_DUAL, "dual", "二重"),
    (TYPE_TOON, "toon", "卡通"),
    (TYPE_SPSUMMON, "spsummon", "特殊召唤"),
    (TYPE_TOKEN, "token", "衍生物"),
    (TYPE_TRAPMONSTER, "trapmonster", "陷阱怪兽"),
    (TYPE_QUICKPLAY, "quickplay", "速攻"),
    (TYPE_CONTINUOUS, "continuous", "永续"),
    (TYPE_EQUIP, "equip", "装备"),
    (TYPE_FIELD, "field", "场地"),
    (TYPE_COUNTER, "counter", "反击"),
]

TYPE_ALIASES: dict[str, int] = {}
for _bit, _en, _zh in TYPE_LABELS:
    TYPE_ALIASES[_en] = _bit
    TYPE_ALIASES[_zh] = _bit
TYPE_ALIASES.update({
    "quick-play": TYPE_QUICKPLAY,
    "quick": TYPE_QUICKPLAY,
    "gemini": TYPE_DUAL,
    "special": TYPE_SPSUMMON,
    "specialsummon": TYPE_SPSUMMON,
    "trap-monster": TYPE_TRAPMONSTER,
})

ATTRIBUTE_LABELS: list[tuple[int, str, str]] = [
    (0x01, "earth", "地"),
    (0x02, "water", "水"),
    (0x04, "fire", "炎"),
    (0x08, "wind", "风"),
    (0x10, "light", "光"),
    (0x20, "dark", "暗"),
    (0x40, "divine", "神"),
]
ATTRIBUTE_ALIASES: dict[str, int] = {}
for _bit, _en, _zh in ATTRIBUTE_LABELS:
    ATTRIBUTE_ALIASES[_en] = _bit
    ATTRIBUTE_ALIASES[_zh] = _bit
ATTRIBUTE_ALIASES["devine"] = 0x40

RACE_LABELS: list[tuple[int, str, str]] = [
    (0x1, "warrior", "战士"),
    (0x2, "spellcaster", "魔法师"),
    (0x4, "fairy", "天使"),
    (0x8, "fiend", "恶魔"),
    (0x10, "zombie", "不死"),
    (0x20, "machine", "机械"),
    (0x40, "aqua", "水"),
    (0x80, "pyro", "炎"),
    (0x100, "rock", "岩石"),
    (0x200, "wingedbeast", "鸟兽"),
    (0x400, "plant", "植物"),
    (0x800, "insect", "昆虫"),
    (0x1000, "thunder", "雷"),
    (0x2000, "dragon", "龙"),
    (0x4000, "beast", "兽"),
    (0x8000, "beastwarrior", "兽战士"),
    (0x10000, "dinosaur", "恐龙"),
    (0x20000, "fish", "鱼"),
    (0x40000, "seaserpent", "海龙"),
    (0x80000, "reptile", "爬虫类"),
    (0x100000, "psychic", "念动力"),
    (0x200000, "divinebeast", "幻神兽"),
    (0x400000, "creatorgod", "创造神"),
    (0x800000, "wyrm", "幻龙"),
    (0x1000000, "cyberse", "电子界"),
    (0x2000000, "illusion", "幻想魔"),
]
RACE_ALIASES: dict[str, int] = {}
for _bit, _en, _zh in RACE_LABELS:
    RACE_ALIASES[_en] = _bit
    RACE_ALIASES[_zh] = _bit
    RACE_ALIASES[_zh + "族"] = _bit
RACE_ALIASES.update({
    "windbeast": 0x200,
    "winged-beast": 0x200,
    "beast-warrior": 0x8000,
    "sea-serpent": 0x40000,
    "psycho": 0x100000,
    "devine": 0x200000,
    "divine-beast": 0x200000,
    "creator-god": 0x400000,
    "dino": 0x10000,
    "reptiles": 0x80000,
})

LINK_MARKER_LABELS: list[tuple[int, str, str]] = [
    (0x040, "↖", "TL"),
    (0x080, "↑", "T"),
    (0x100, "↗", "TR"),
    (0x008, "←", "L"),
    (0x020, "→", "R"),
    (0x001, "↙", "BL"),
    (0x002, "↓", "B"),
    (0x004, "↘", "BR"),
]

_SELECT_SQL = (
    "SELECT datas.id, datas.ot, datas.alias, datas.setcode, datas.type, "
    "datas.atk, datas.def, datas.level, datas.race, datas.attribute, datas.category, "
    "texts.name, texts.desc, "
    "texts.str1, texts.str2, texts.str3, texts.str4, texts.str5, texts.str6, "
    "texts.str7, texts.str8, texts.str9, texts.str10, texts.str11, texts.str12, "
    "texts.str13, texts.str14, texts.str15, texts.str16 "
    "FROM datas INNER JOIN texts ON datas.id = texts.id"
)

_NORM_TRANS = str.maketrans({
    "〈": "<",
    "〉": ">",
    "《": "<",
    "》": ">",
    "＜": "<",
    "＞": ">",
    "－": "-",
    "―": "-",
    "—": "-",
    "・": "·",
    "•": "·",
    "　": " ",
})


def _norm(text: str) -> str:
    return text.translate(_NORM_TRANS).casefold()


def _is_alternative(code: int, alias: int) -> bool:
    return bool(
        alias
        and alias < code + CARD_ARTWORK_VERSIONS_OFFSET
        and code < alias + CARD_ARTWORK_VERSIONS_OFFSET
    )


def unpack_setcodes(raw: int) -> tuple[int, ...]:
    value = int(raw) & 0xFFFFFFFFFFFFFFFF
    out: list[int] = []
    while value:
        part = value & 0xFFFF
        if part:
            out.append(part)
        value >>= 16
    return tuple(out)


def check_setcode(card_setcode: int, target_setcode: int) -> bool:
    settype = target_setcode & 0x0FFF
    setsubtype = target_setcode & 0xF000
    return bool(
        card_setcode
        and (card_setcode & 0x0FFF) == settype
        and (card_setcode & setsubtype) == setsubtype
    )


def card_matches_setcode(card: dict[str, Any], target_setcode: int) -> bool:
    return any(check_setcode(sc, target_setcode) for sc in card["setcode"])


def duel_code(card: dict[str, Any]) -> int:
    return int(card["rule_code"] or card["alias"] or card["code"])


def _candidate_paths(rel_names: list[str]) -> list[Path]:
    roots = [
        Path.cwd() / "rules",
        HERE / "rules",
        REPO_ROOT / ".cache/mycard",
        REPO_ROOT / ".cache/mycard/client",
        DEFAULT_MYCARD_ROOT,
    ]
    out: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        for rel in rel_names:
            p = root / rel
            if p not in seen:
                seen.add(p)
                out.append(p)
    return out


def discover_db_path(explicit: Path | str | None = None) -> Path:
    if explicit is not None:
        p = Path(explicit)
        if p.is_file():
            return p
        raise FileNotFoundError(f"cards.cdb not found: {p}")
    for p in _candidate_paths(["cards.cdb"]):
        if p.is_file():
            return p
    raise FileNotFoundError(
        "Could not locate cards.cdb in ./rules, .cache/mycard, or CRICKETARENA_MYCARD"
    )


def discover_lflist_path(explicit: Path | str | None = None) -> Path | None:
    if explicit is not None:
        p = Path(explicit)
        return p if p.is_file() else None
    for p in _candidate_paths(["lflist.conf"]):
        if p.is_file():
            return p
    return None


def discover_strings_path(explicit: Path | str | None = None) -> Path | None:
    if explicit is not None:
        p = Path(explicit)
        return p if p.is_file() else None
    for p in _candidate_paths(["strings.conf"]):
        if p.is_file():
            return p
    return None


def discover_script_dir(explicit: Path | str | None = None) -> Path | None:
    if explicit is not None:
        p = Path(explicit)
        return p if p.is_dir() else None
    for p in _candidate_paths(["script"]):
        if p.is_dir() and ((p / "utility.lua").is_file() or next(p.glob("c*.lua"), None) is not None):
            return p
    return None


def discover_script_zip(explicit: Path | str | None = None) -> Path | None:
    if explicit is not None:
        p = Path(explicit)
        return p if p.is_file() else None
    for p in _candidate_paths(["scripts.zip"]):
        if p.is_file():
            return p
    return None


def build_scripts_zip(dest_zip: Path | str, *, source_tar_gz: Path | str | None = None, source_dir: Path | str | None = None) -> Path:
    """Build an O(1)-indexed `scripts.zip` from `.cache/mycard/script.tar.gz` or a `script/` directory."""
    dest = Path(dest_zip)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".zip.tmp")

    tar_path = Path(source_tar_gz) if source_tar_gz is not None else (REPO_ROOT / ".cache/mycard/script.tar.gz")
    dir_path = Path(source_dir) if source_dir is not None else discover_script_dir()

    written = 0
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if dir_path is not None and dir_path.is_dir():
            for lua_file in sorted(dir_path.glob("*.lua")):
                if lua_file.is_file():
                    zf.writestr(lua_file.name, lua_file.read_bytes())
                    written += 1
        elif tar_path.is_file():
            seen_names: set[str] = set()
            with tarfile.open(tar_path, "r:gz") as tf:
                for member in tf.getmembers():
                    if not member.isfile() or not member.name.endswith(".lua"):
                        continue
                    base = Path(member.name).name
                    if base in seen_names:
                        continue
                    extracted = tf.extractfile(member)
                    if extracted is None:
                        continue
                    seen_names.add(base)
                    zf.writestr(base, extracted.read())
                    written += 1
        else:
            raise FileNotFoundError("Neither script/ directory nor .cache/mycard/script.tar.gz is available to build scripts.zip")

    if written == 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("No .lua scripts found while building scripts.zip")
    tmp.replace(dest)
    return dest


def load_cards_db(db_path: Path | str | None = None) -> dict[int, dict[str, Any]]:
    """Load cards.cdb matching MyCard gframe/data_manager.cpp ReadDB exactly."""
    path = discover_db_path(db_path)
    uri = path.resolve().as_uri() + "?mode=ro"
    cards: dict[int, dict[str, Any]] = {}
    with sqlite3.connect(uri, uri=True) as conn:
        for row in conn.execute(_SELECT_SQL):
            code = int(row[0]) & 0xFFFFFFFF
            ot = int(row[1])
            alias = int(row[2]) & 0xFFFFFFFF
            setcodes = unpack_setcodes(int(row[3]))
            ctype = int(row[4]) & 0xFFFFFFFF
            atk = int(row[5])
            raw_def = int(row[6])
            if ctype & TYPE_LINK:
                link_marker = raw_def & 0xFFFFFFFF
                defense = 0
            else:
                link_marker = 0
                defense = raw_def
            raw_level = int(row[7]) & 0xFFFFFFFF
            level = raw_level & 0xFF
            lscale = (raw_level >> 24) & 0xFF
            rscale = (raw_level >> 16) & 0xFF
            race = int(row[8]) & 0xFFFFFFFF
            attribute = int(row[9]) & 0xFFFFFFFF
            category = int(row[10]) & 0xFFFFFFFF
            rule_code = 0
            if code == 5405695:
                rule_code = alias
                alias = 0
            elif alias and not (ctype & TYPE_TOKEN) and not _is_alternative(code, alias):
                rule_code = alias
                alias = 0
            name = row[11] or ""
            desc = (row[12] or "").replace("\r\n", "\n").replace("\r", "\n")
            strings = tuple((s or "").replace("\r\n", "\n").replace("\r", "\n") for s in row[13:29])
            cards[code] = {
                "code": code,
                "ot": ot,
                "alias": alias,
                "rule_code": rule_code,
                "setcode": setcodes,
                "type": ctype,
                "attack": atk,
                "defense": defense,
                "link_marker": link_marker,
                "level": level,
                "lscale": lscale,
                "rscale": rscale,
                "race": race,
                "attribute": attribute,
                "category": category,
                "name": name,
                "desc": desc,
                "strings": strings,
            }
    # Second pass: propagate rule_code across alt-art alias links (data_manager.cpp:89-97)
    for cd in cards.values():
        if cd["rule_code"] or not cd["alias"] or (cd["type"] & TYPE_TOKEN):
            continue
        target = cards.get(cd["alias"])
        if target is not None:
            cd["rule_code"] = target["rule_code"]
    for code, extra in EXTRA_SETCODE.items():
        if code in cards:
            cards[code]["setcode"] = extra
    return cards


def load_lflist_file(
    lflist_path: Path | str | None = None,
    name: str | None = None,
) -> tuple[str, dict[int, int]]:
    """Parse lflist.conf and return (section_header, {code: limit})."""
    path = discover_lflist_path(lflist_path)
    if path is None:
        return ("(none)", {})
    header: str | None = None
    limits: dict[int, int] = {}
    in_section = False
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            if in_section:
                break
            if name is None or line == name or line.lstrip("!") == name.lstrip("!"):
                header = line
                in_section = True
            continue
        if not in_section:
            continue
        if line.startswith("$"):
            continue
        parts = line.split()
        if len(parts) >= 2:
            try:
                code = int(parts[0])
                lim = int(parts[1])
            except ValueError:
                continue
            limits[code] = lim
    if header is None:
        if name is not None:
            raise ValueError(f"Banlist section {name!r} not found in {path}")
        return ("(none)", {})
    return (header, limits)


def load_strings_file(strings_path: Path | str | None = None) -> tuple[dict[int, str], dict[int, str]]:
    """Parse strings.conf for !setname and !system entries."""
    path = discover_strings_path(strings_path)
    setnames: dict[int, str] = {}
    sys_strings: dict[int, str] = {}
    if path is None:
        return (setnames, sys_strings)
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!setname "):
            rest = line[9:].strip()
            parts = rest.split(None, 1)
            if len(parts) == 2:
                try:
                    code = int(parts[0], 0)
                except ValueError:
                    continue
                setnames[code] = parts[1].strip()
        elif line.startswith("!system "):
            rest = line[8:].strip()
            parts = rest.split(None, 1)
            if len(parts) == 2:
                try:
                    code = int(parts[0], 0)
                except ValueError:
                    continue
                sys_strings[code] = parts[1].strip()
    return (setnames, sys_strings)


def format_types(ctype: int) -> str:
    parts = [zh for bit, _en, zh in TYPE_LABELS if ctype & bit]
    return "/".join(parts) if parts else f"0x{ctype:x}"


def format_attribute(attr: int) -> str:
    parts = [zh for bit, _en, zh in ATTRIBUTE_LABELS if attr & bit]
    return "/".join(parts) if parts else "-"


def format_race(race: int) -> str:
    parts = [zh for bit, _en, zh in RACE_LABELS if race & bit]
    return "/".join(parts) if parts else "-"


def format_link_markers(marker: int) -> str:
    return "".join(sym for bit, sym, _tag in LINK_MARKER_LABELS if marker & bit)


def format_stat(val: int) -> str:
    return "?" if val == -2 else str(val)


def deck_zone(ctype: int) -> str:
    if ctype & TYPE_TOKEN:
        return "Token"
    if ctype & TYPES_EXTRA_DECK:
        return "Extra"
    return "Main"


def banlist_tag(limit: int) -> str:
    if limit == 0:
        return "禁止(0)"
    if limit == 1:
        return "限制(1)"
    if limit == 2:
        return "准限制(2)"
    return "无限制(3)"


def _parse_type_spec(spec: str) -> tuple[int, bool, bool]:
    """Parse type filter(s) into (required_bitmask, want_extra, want_main)."""
    mask = 0
    want_extra = False
    want_main = False
    for raw_tok in re.split(r"[,+/\s]+", spec.strip()):
        tok = raw_tok.strip().casefold()
        if not tok:
            continue
        if tok in ("extra", "额外"):
            want_extra = True
            continue
        if tok in ("main", "主卡组"):
            want_main = True
            continue
        if tok in TYPE_ALIASES:
            mask |= TYPE_ALIASES[tok]
            continue
        try:
            mask |= int(tok, 0)
        except ValueError as exc:
            valid = ", ".join(sorted(en for _, en, _ in TYPE_LABELS) + ["extra", "main"])
            raise ValueError(f"Unknown card type {raw_tok!r}. Valid: {valid}") from exc
    return (mask, want_extra, want_main)


def _parse_race_spec(spec: str) -> int:
    tok = spec.strip().casefold()
    if tok in RACE_ALIASES:
        return RACE_ALIASES[tok]
    try:
        return int(tok, 0)
    except ValueError as exc:
        valid = ", ".join(en for _, en, _ in RACE_LABELS)
        raise ValueError(f"Unknown race {spec!r}. Valid: {valid}") from exc


def _parse_attribute_spec(spec: str) -> int:
    tok = spec.strip().casefold()
    if tok in ATTRIBUTE_ALIASES:
        return ATTRIBUTE_ALIASES[tok]
    try:
        return int(tok, 0)
    except ValueError as exc:
        valid = ", ".join(en for _, en, _ in ATTRIBUTE_LABELS)
        raise ValueError(f"Unknown attribute {spec!r}. Valid: {valid}") from exc


class CardCatalog:
    """In-memory indexed catalog over MyCard cards.cdb + lflist.conf + strings.conf."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        lflist_path: Path | str | None = None,
        strings_path: Path | str | None = None,
        script_dir: Path | str | None = None,
        script_zip: Path | str | None = None,
        *,
        banlist_name: str | None = None,
        allow_wsl_lua: bool = True,
    ) -> None:
        self.db_path = discover_db_path(db_path)
        self.lflist_path = discover_lflist_path(lflist_path)
        self.strings_path = discover_strings_path(strings_path)
        self.script_dir = discover_script_dir(script_dir)
        self.script_zip = discover_script_zip(script_zip)
        self.allow_wsl_lua = allow_wsl_lua

        self.cards = load_cards_db(self.db_path)
        self.banlist_name, self.banlist = load_lflist_file(self.lflist_path, name=banlist_name)
        self.setnames, self.sys_strings = load_strings_file(self.strings_path)

        # Precompute normalized text for fast search
        self._norm_name: dict[int, str] = {c: _norm(d["name"]) for c, d in self.cards.items()}
        self._norm_desc: dict[int, str] = {c: _norm(d["desc"]) for c, d in self.cards.items()}

    def limit_of(self, card: dict[str, Any]) -> int:
        dc = duel_code(card)
        if dc in self.banlist:
            return self.banlist[dc]
        return self.banlist.get(card["code"], 3)

    def setcode_names(self, setcodes: tuple[int, ...]) -> list[str]:
        out: list[str] = []
        for sc in setcodes:
            label = self.setnames.get(sc)
            if not label and (sc & 0xF000):
                label = self.setnames.get(sc & 0x0FFF)
            if label:
                zh = label.split("\t", 1)[0].strip()
                out.append(f"0x{sc:x}({zh})")
            else:
                out.append(f"0x{sc:x}")
        return out

    def resolve_setcodes(self, spec: str) -> list[int]:
        raw = spec.strip()
        if not raw:
            return []
        # Try hex or integer literal first
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", raw):
            return [int(raw, 16)]
        if re.fullmatch(r"[0-9a-fA-F]{1,4}", raw) and any(ch in "abcdefABCDEF" for ch in raw):
            return [int(raw, 16)]
        if raw.isdigit():
            val = int(raw, 10)
            if val in self.setnames:
                return [val]
            hex_val = int(raw, 16)
            if hex_val in self.setnames:
                return [hex_val]
            return [val]
        q = _norm(raw)
        exact: list[int] = []
        partial: list[int] = []
        for sc, label in self.setnames.items():
            tokens = [t.strip() for t in re.split(r"[\t|/]+", label) if t.strip()]
            norm_tokens = [_norm(t) for t in tokens]
            if any(t == q for t in norm_tokens):
                exact.append(sc)
            elif any(q in t for t in norm_tokens):
                partial.append(sc)
        return sorted(exact) if exact else sorted(partial)

    def search(
        self,
        query: str = "",
        *,
        setcode: str | int | None = None,
        card_type: str | list[str] | None = None,
        race: str | int | None = None,
        attribute: str | int | None = None,
        level: int | None = None,
        atk_min: int | None = None,
        atk_max: int | None = None,
        def_min: int | None = None,
        def_max: int | None = None,
        legal_only: bool = False,
        include_alt_arts: bool = False,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        query_str = (query or "").strip()
        exact_code = int(query_str) if query_str.isdigit() else None
        q_norm = _norm(query_str) if query_str and exact_code is None else ""

        setcode_targets: list[int] | None = None
        if setcode is not None and str(setcode).strip():
            if isinstance(setcode, int):
                setcode_targets = [setcode]
            else:
                setcode_targets = self.resolve_setcodes(str(setcode))
                if not setcode_targets:
                    return []

        type_mask = 0
        want_extra = False
        want_main = False
        if card_type:
            specs = [card_type] if isinstance(card_type, str) else list(card_type)
            for s in specs:
                if not s:
                    continue
                m, ex, mn = _parse_type_spec(s)
                type_mask |= m
                want_extra = want_extra or ex
                want_main = want_main or mn

        race_mask = 0
        if race is not None and str(race).strip():
            race_mask = race if isinstance(race, int) else _parse_race_spec(str(race))

        attr_mask = 0
        if attribute is not None and str(attribute).strip():
            attr_mask = attribute if isinstance(attribute, int) else _parse_attribute_spec(str(attribute))

        scored: list[tuple[int, int, dict[str, Any]]] = []
        for code, card in self.cards.items():
            ctype = card["type"]
            if legal_only:
                if ctype & TYPE_TOKEN:
                    continue
                if self.limit_of(card) <= 0:
                    continue
            if not include_alt_arts and exact_code is None:
                # Hide pure artwork duplicates (same name/rules as alias)
                if card["alias"] and not card["rule_code"] and card["alias"] in self.cards:
                    continue
            if type_mask and (ctype & type_mask) != type_mask:
                continue
            if want_extra and not (ctype & TYPES_EXTRA_DECK):
                continue
            if want_main and ((ctype & TYPES_EXTRA_DECK) or (ctype & TYPE_TOKEN)):
                continue
            if race_mask and not (card["race"] & race_mask):
                continue
            if attr_mask and not (card["attribute"] & attr_mask):
                continue
            if level is not None:
                if not (ctype & TYPE_MONSTER) or card["level"] != level:
                    continue
            if atk_min is not None:
                if not (ctype & TYPE_MONSTER) or card["attack"] < atk_min:
                    continue
            if atk_max is not None:
                if not (ctype & TYPE_MONSTER) or card["attack"] < 0 or card["attack"] > atk_max:
                    continue
            if def_min is not None:
                if not (ctype & TYPE_MONSTER) or (ctype & TYPE_LINK) or card["defense"] < def_min:
                    continue
            if def_max is not None:
                if not (ctype & TYPE_MONSTER) or (ctype & TYPE_LINK) or card["defense"] < 0 or card["defense"] > def_max:
                    continue
            if setcode_targets is not None:
                if not any(card_matches_setcode(card, target) for target in setcode_targets):
                    continue

            rank = 4
            if exact_code is not None:
                if code == exact_code or card["alias"] == exact_code or card["rule_code"] == exact_code:
                    rank = 0 if code == exact_code else 1
                else:
                    continue
            elif q_norm:
                n_name = self._norm_name[code]
                if n_name == q_norm:
                    rank = 0
                elif n_name.startswith(q_norm):
                    rank = 1
                elif q_norm in n_name:
                    rank = 2
                elif q_norm in self._norm_desc[code]:
                    rank = 3
                else:
                    continue
            scored.append((rank, code, card))

        scored.sort(key=lambda item: (item[0], item[1]))
        cap = max(1, int(limit)) if limit is not None else len(scored)
        return [card for _, _, card in scored[:cap]]

    def get_card(self, code_or_name: int | str) -> dict[str, Any] | None:
        if isinstance(code_or_name, int):
            return self.cards.get(code_or_name)
        raw = str(code_or_name).strip()
        if not raw:
            return None
        if raw.isdigit():
            return self.cards.get(int(raw))
        q = _norm(raw)
        # Prefer canonical (non-alt-art) exact match first
        exact: list[dict[str, Any]] = []
        partial: list[dict[str, Any]] = []
        for code, card in self.cards.items():
            n_name = self._norm_name[code]
            if n_name == q:
                exact.append(card)
            elif q in n_name:
                partial.append(card)
        for pool in (exact, partial):
            if pool:
                pool.sort(key=lambda c: (bool(c["alias"] and not c["rule_code"]), len(c["name"]), c["code"]))
                return pool[0]
        return None

    def get_lua(self, code: int) -> tuple[str | None, str | None]:
        """Return (filename, lua_source) for card code (with alias fallback)."""
        card = self.cards.get(code)
        candidates = [int(code)]
        if card and card["alias"] and int(card["alias"]) not in candidates:
            candidates.append(int(card["alias"]))

        if self.script_dir is not None and self.script_dir.is_dir():
            for cid in candidates:
                fname = f"c{cid}.lua"
                p = self.script_dir / fname
                if p.is_file():
                    return (fname, p.read_text(encoding="utf-8", errors="replace"))

        if self.script_zip is not None and self.script_zip.is_file():
            try:
                with zipfile.ZipFile(self.script_zip, "r") as zf:
                    names = set(zf.namelist())
                    for cid in candidates:
                        fname = f"c{cid}.lua"
                        if fname in names:
                            return (fname, zf.read(fname).decode("utf-8", errors="replace"))
            except (OSError, zipfile.BadZipFile):
                pass

        if os.name == "nt" and self.allow_wsl_lua:
            for cid in candidates:
                fname = f"c{cid}.lua"
                try:
                    proc = subprocess.run(
                        [
                            "wsl.exe",
                            "-d",
                            DEFAULT_WSL_DISTRO,
                            "--exec",
                            "bash",
                            "-c",
                            'f="${CRICKETARENA_MYCARD:-$HOME/.local/share/cricketarena-mycard/current}/script/c$1.lua"; '
                            'if [ -f "$f" ]; then cat "$f"; else exit 3; fi',
                            "_",
                            str(cid),
                        ],
                        capture_output=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=8,
                    )
                except (OSError, subprocess.SubprocessError):
                    break
                if proc.returncode == 0:
                    return (fname, proc.stdout)
        return (None, None)

    def effect_descriptions(self, card: dict[str, Any]) -> list[dict[str, Any]]:
        """Return all non-empty str1..str16 entries with exact ocgcore description IDs."""
        code = card["code"]
        alias = card["alias"]
        items: list[dict[str, Any]] = []
        for idx, text in enumerate(card["strings"]):
            if not text:
                continue
            entry: dict[str, Any] = {
                "slot": f"str{idx + 1}",
                "idx": idx,
                "description": (code << 4) + idx,
                "text": text,
            }
            if alias:
                entry["alias_description"] = (alias << 4) + idx
            items.append(entry)
        return items

    def card_to_dict(self, card: dict[str, Any], *, include_lua: bool = False) -> dict[str, Any]:
        ctype = card["type"]
        data: dict[str, Any] = {
            "code": card["code"],
            "name": card["name"],
            "alias": card["alias"],
            "rule_code": card["rule_code"],
            "duel_code": duel_code(card),
            "banlist": self.banlist_name,
            "limit": self.limit_of(card),
            "deck_zone": deck_zone(ctype),
            "type": ctype,
            "type_text": format_types(ctype),
            "setcodes": [f"0x{sc:x}" for sc in card["setcode"]],
            "setcode_names": self.setcode_names(card["setcode"]),
            "desc": card["desc"],
            "effect_strings": self.effect_descriptions(card),
        }
        if ctype & TYPE_MONSTER:
            data.update({
                "attribute": card["attribute"],
                "attribute_text": format_attribute(card["attribute"]),
                "race": card["race"],
                "race_text": format_race(card["race"]),
                "level": card["level"],
                "attack": card["attack"],
                "defense": None if (ctype & TYPE_LINK) else card["defense"],
            })
            if ctype & TYPE_PENDULUM:
                data["lscale"] = card["lscale"]
                data["rscale"] = card["rscale"]
            if ctype & TYPE_LINK:
                data["link_rating"] = card["level"]
                data["link_marker"] = card["link_marker"]
                data["link_markers_text"] = format_link_markers(card["link_marker"])
        if include_lua:
            fname, src = self.get_lua(card["code"])
            data["lua_file"] = fname
            data["lua_source"] = src
        return data

    def format_summary(self, card: dict[str, Any], *, compact: bool = False, max_desc: int = 220) -> str:
        ctype = card["type"]
        lim = self.limit_of(card)
        lim_s = banlist_tag(lim)
        header = f"[{card['code']}] {card['name']} | {lim_s} | {deck_zone(ctype)} | {format_types(ctype)}"
        stat_parts: list[str] = []
        if ctype & TYPE_MONSTER:
            stat_parts.append(f"{format_attribute(card['attribute'])}/{format_race(card['race'])}族")
            if ctype & TYPE_LINK:
                stat_parts.append(f"LINK-{card['level']} [{format_link_markers(card['link_marker'])}]")
                stat_parts.append(f"ATK {format_stat(card['attack'])}")
            else:
                lvl_label = "阶级" if (ctype & TYPE_XYZ) else "等级"
                stat_parts.append(f"{lvl_label}{card['level']}")
                if ctype & TYPE_PENDULUM:
                    stat_parts.append(f"刻度 {card['lscale']}/{card['rscale']}")
                stat_parts.append(f"ATK {format_stat(card['attack'])} / DEF {format_stat(card['defense'])}")
        sc_names = self.setcode_names(card["setcode"])
        if sc_names:
            stat_parts.append("字段: " + ", ".join(sc_names))
        if card["rule_code"]:
            stat_parts.append(f"规则同名: {card['rule_code']}")
        elif card["alias"]:
            stat_parts.append(f"异画原卡: {card['alias']}")
        lines = [header]
        if stat_parts:
            lines.append("  " + " | ".join(stat_parts))
        desc = " ".join(line.strip() for line in card["desc"].splitlines() if line.strip())
        if compact and len(desc) > max_desc:
            desc = desc[: max(20, max_desc - 3)] + "..."
        if desc:
            lines.append("  " + desc)
        return "\n".join(lines)

    def format_detail(
        self,
        card: dict[str, Any],
        *,
        include_lua: bool = False,
        lua_max_chars: int | None = None,
    ) -> str:
        ctype = card["type"]
        lim = self.limit_of(card)
        lines = [
            f"=== [{card['code']}] {card['name']} ===",
            f"禁限表 ({self.banlist_name}): {banlist_tag(lim)} | 分区: {deck_zone(ctype)} | 规则卡号(duel_code): {duel_code(card)}",
            f"类型: {format_types(ctype)} (0x{ctype:x})",
        ]
        if card["alias"] or card["rule_code"]:
            lines.append(f"alias: {card['alias']} | rule_code: {card['rule_code']}")
        if ctype & TYPE_MONSTER:
            if ctype & TYPE_LINK:
                lines.append(
                    f"属性: {format_attribute(card['attribute'])} | 种族: {format_race(card['race'])}族 | "
                    f"LINK-{card['level']} ({format_link_markers(card['link_marker'])}, mask=0x{card['link_marker']:x}) | "
                    f"ATK {format_stat(card['attack'])}"
                )
            else:
                lvl_label = "阶级(Rank)" if (ctype & TYPE_XYZ) else "等级(Level)"
                scale_part = f" | 灵摆刻度: {card['lscale']}/{card['rscale']}" if (ctype & TYPE_PENDULUM) else ""
                lines.append(
                    f"属性: {format_attribute(card['attribute'])} | 种族: {format_race(card['race'])}族 | "
                    f"{lvl_label}: {card['level']}{scale_part} | "
                    f"ATK {format_stat(card['attack'])} / DEF {format_stat(card['defense'])}"
                )
        sc_names = self.setcode_names(card["setcode"])
        if sc_names:
            lines.append("字段(setcode): " + ", ".join(sc_names))
        lines.append("")
        lines.append("【效果文本】")
        lines.append(card["desc"] or "(无)")
        lines.append("")
        lines.append("【效果提示串 str1..str16 (description = (code << 4) + idx)】")
        descs = self.effect_descriptions(card)
        if descs:
            for item in descs:
                extra = f" (alias_desc={item['alias_description']})" if "alias_description" in item else ""
                lines.append(f"  {item['slot']} [idx={item['idx']}, desc={item['description']}{extra}]: {item['text']}")
        else:
            lines.append("  (无自定义 str1..str16；发动提示使用默认 description=0 或系统提示)")
        if include_lua:
            lines.append("")
            fname, src = self.get_lua(card["code"])
            if src is None:
                lines.append(f"【Lua 脚本】未找到 c{card['code']}.lua")
            else:
                lines.append(f"【Lua 脚本: {fname}】")
                if lua_max_chars is not None and len(src) > lua_max_chars:
                    lines.append(src[:lua_max_chars] + f"\n... (truncated, total {len(src)} chars)")
                else:
                    lines.append(src)
        return "\n".join(lines)

    def banlist_entries(
        self,
        *,
        tier: str = "all",
        query: str = "",
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        tier_map = {"forbidden": {0}, "limited": {1}, "semi": {2}, "semi-limited": {2}, "all": {0, 1, 2}}
        allowed = tier_map.get(tier.casefold())
        if allowed is None:
            raise ValueError(f"Unknown banlist tier {tier!r}. Use: all, forbidden, limited, semi")
        q = _norm(query.strip()) if query else ""
        rows: list[dict[str, Any]] = []
        for code, lim in sorted(self.banlist.items(), key=lambda kv: (kv[1], kv[0])):
            if lim not in allowed:
                continue
            card = self.cards.get(code)
            name = card["name"] if card else f"<Unknown {code}>"
            if q and q not in _norm(name) and str(code) != query.strip():
                continue
            rows.append({
                "code": code,
                "limit": lim,
                "tier": banlist_tag(lim),
                "name": name,
                "type_text": format_types(card["type"]) if card else "-",
            })
        if limit is not None and limit > 0:
            return rows[:limit]
        return rows

    def list_archetypes(self, query: str = "", limit: int = 40) -> list[tuple[int, str, int]]:
        q = _norm(query.strip()) if query else ""
        matched: list[tuple[int, str]] = []
        for sc, label in sorted(self.setnames.items()):
            if not q or q in _norm(label) or q == f"0x{sc:x}":
                matched.append((sc, label))
        results: list[tuple[int, str, int]] = []
        for sc, label in matched[: max(1, limit)]:
            count = sum(
                1
                for c in self.cards.values()
                if not (c["type"] & TYPE_TOKEN)
                and not (c["alias"] and not c["rule_code"])
                and card_matches_setcode(c, sc)
            )
            results.append((sc, label, count))
        return results


_DEFAULT_CATALOG: CardCatalog | None = None


def get_catalog(**kwargs: Any) -> CardCatalog:
    global _DEFAULT_CATALOG
    if not kwargs and _DEFAULT_CATALOG is not None:
        return _DEFAULT_CATALOG
    cat = CardCatalog(**kwargs)
    if not kwargs:
        _DEFAULT_CATALOG = cat
    return cat


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MyCard YGOPro Card Database & Archetype Explorer")
    parser.add_argument("--db", type=Path, help="Override path to cards.cdb")
    parser.add_argument("--lflist", type=Path, help="Override path to lflist.conf")
    parser.add_argument("--strings", type=Path, help="Override path to strings.conf")
    parser.add_argument("--scripts", type=Path, help="Override path to script/ directory")
    parser.add_argument("--banlist-name", help="Override lflist section (default: first section, !2026.10)")

    sub = parser.add_subparsers(dest="cmd", required=True)

    p_search = sub.add_parser("search", help="Search cards by keyword, archetype, type, stats, and legality")
    p_search.add_argument("query", nargs="?", default="", help="Card code or name/effect substring")
    p_search.add_argument("--setcode", help="Archetype hex setcode (e.g. 0x1bf) or name (e.g. 码丽丝 / 青眼)")
    p_search.add_argument("--type", dest="card_type", action="append", help="Card type filter (e.g. monster,link,quickplay)")
    p_search.add_argument("--race", help="Monster race (e.g. dragon / 龙 / cyberse / 电子界)")
    p_search.add_argument("--attribute", help="Monster attribute (e.g. dark / 暗 / light / 光)")
    p_search.add_argument("--level", type=int, help="Level / Rank / Link rating")
    p_search.add_argument("--atk-min", type=int, help="Minimum ATK")
    p_search.add_argument("--atk-max", type=int, help="Maximum ATK")
    p_search.add_argument("--def-min", type=int, help="Minimum DEF")
    p_search.add_argument("--def-max", type=int, help="Maximum DEF")
    p_search.add_argument("--legal-only", action="store_true", help="Exclude tokens and forbidden cards")
    p_search.add_argument("--include-alt-arts", action="store_true", help="Include alternate-artwork duplicates")
    p_search.add_argument("--compact", action="store_true", help="Truncate long effect text in summaries")
    p_search.add_argument("--limit", type=int, default=20, help="Max cards to display (default: 20)")
    p_search.add_argument("--json", action="store_true", help="Emit JSON output")

    p_show = sub.add_parser("show", help="Inspect full card metadata, str1..str16 description IDs, and Lua script")
    p_show.add_argument("card", help="Card code or Chinese name")
    p_show.add_argument("--lua", action="store_true", help="Include Lua script (script/c<code>.lua)")
    p_show.add_argument("--json", action="store_true", help="Emit JSON output")

    p_ban = sub.add_parser("banlist", help="List forbidden/limited/semi-limited cards in active banlist")
    p_ban.add_argument("--tier", default="all", choices=["all", "forbidden", "limited", "semi"], help="Filter tier")
    p_ban.add_argument("--query", default="", help="Filter by card name or code")
    p_ban.add_argument("--limit", type=int, default=0, help="Limit entries (0 = all)")
    p_ban.add_argument("--json", action="store_true", help="Emit JSON output")

    p_arch = sub.add_parser("archetypes", help="List known archetype setcodes from strings.conf")
    p_arch.add_argument("query", nargs="?", default="", help="Archetype name or hex substring")
    p_arch.add_argument("--limit", type=int, default=40, help="Max archetypes to list")
    p_arch.add_argument("--json", action="store_true", help="Emit JSON output")

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = build_parser()
    args = parser.parse_args(argv)
    cat = CardCatalog(
        db_path=args.db,
        lflist_path=args.lflist,
        strings_path=args.strings,
        script_dir=args.scripts,
        banlist_name=args.banlist_name,
    )

    if args.cmd == "search":
        try:
            hits = cat.search(
                args.query,
                setcode=args.setcode,
                card_type=args.card_type,
                race=args.race,
                attribute=args.attribute,
                level=args.level,
                atk_min=args.atk_min,
                atk_max=args.atk_max,
                def_min=args.def_min,
                def_max=args.def_max,
                legal_only=args.legal_only,
                include_alt_arts=args.include_alt_arts,
                limit=args.limit,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps([cat.card_to_dict(c) for c in hits], ensure_ascii=False, indent=2))
            return 0
        if not hits:
            print("未找到符合条件的卡片。")
            return 0
        print(f"共展示 {len(hits)} 张卡片 (卡库 {len(cat.cards)} 张，禁限表 {cat.banlist_name}):")
        print("-" * 72)
        for card in hits:
            print(cat.format_summary(card, compact=args.compact))
            print("-" * 72)
        return 0

    if args.cmd == "show":
        card = cat.get_card(args.card)
        if card is None:
            print(f"未找到卡片: {args.card}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(cat.card_to_dict(card, include_lua=args.lua), ensure_ascii=False, indent=2))
            return 0
        print(cat.format_detail(card, include_lua=args.lua))
        return 0

    if args.cmd == "banlist":
        rows = cat.banlist_entries(tier=args.tier, query=args.query, limit=args.limit or None)
        if args.json:
            print(json.dumps({"banlist": cat.banlist_name, "count": len(rows), "cards": rows}, ensure_ascii=False, indent=2))
            return 0
        counts = {0: 0, 1: 0, 2: 0}
        for lim in cat.banlist.values():
            if lim in counts:
                counts[lim] += 1
        print(
            f"禁限表 {cat.banlist_name} (总计: 禁止 {counts[0]}, 限制 {counts[1]}, 准限制 {counts[2]}；当前筛选 {len(rows)} 条)"
        )
        for row in rows:
            print(f"  {row['code']:>8}  {row['tier']:<8}  {row['name']}  [{row['type_text']}]")
        return 0

    if args.cmd == "archetypes":
        items = cat.list_archetypes(args.query, limit=args.limit)
        if args.json:
            print(
                json.dumps(
                    [{"setcode": f"0x{sc:x}", "name": label, "card_count": n} for sc, label, n in items],
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        if not items:
            print("未找到匹配字段。")
            return 0
        for sc, label, n in items:
            print(f"  0x{sc:04x}  ({n:>3}张)  {label}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
