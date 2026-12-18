"""Native ctypes binding for MyCard YGOPro ``libocgcore.so``.

Implements the MyCard card database loader (matching ``gframe/data_manager.cpp``),
the ``Duel`` wrapper around ``ocgapi.h``, strict per-viewer state queries, and
uncompressed ``.yrp2`` replay export + deterministic verification.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import ctypes
import hashlib
import lzma
import os
from pathlib import Path
import sqlite3
import struct
import sys
import time
from typing import Any


MYCARD_ROOT = Path(
    os.environ.get(
        "CRICKETARENA_MYCARD",
        Path.home() / ".local/share/cricketarena-mycard/current",
    )
)

# ---------------------------------------------------------------------------
# Constants from core/common.h, core/card_data.h, gframe/config.h, gframe/replay.h
# ---------------------------------------------------------------------------

SIZE_MESSAGE_BUFFER = 0x2000
SIZE_QUERY_BUFFER = 0x10000
SIZE_RETURN_VALUE = 256
SIZE_SETCODE = 16
SEED_COUNT = 8
LEN_EMPTY = 4
LEN_HEADER = 8

PROCESSOR_BUFFER_LEN = 0x0FFFFFFF
PROCESSOR_FLAG = 0xF0000000
PROCESSOR_NONE = 0
PROCESSOR_WAITING = 0x10000000
PROCESSOR_END = 0x20000000

# Locations
LOCATION_DECK = 0x01
LOCATION_HAND = 0x02
LOCATION_MZONE = 0x04
LOCATION_SZONE = 0x08
LOCATION_GRAVE = 0x10
LOCATION_REMOVED = 0x20
LOCATION_EXTRA = 0x40
LOCATION_OVERLAY = 0x80
LOCATION_ONFIELD = LOCATION_MZONE | LOCATION_SZONE

# Positions
POS_FACEUP_ATTACK = 0x1
POS_FACEDOWN_ATTACK = 0x2
POS_FACEUP_DEFENSE = 0x4
POS_FACEDOWN_DEFENSE = 0x8
POS_FACEUP = 0x5
POS_FACEDOWN = 0xA
POS_REVEAL = 0x80

# Card types
TYPE_MONSTER = 0x1
TYPE_SPELL = 0x2
TYPE_TRAP = 0x4
TYPE_NORMAL = 0x10
TYPE_EFFECT = 0x20
TYPE_FUSION = 0x40
TYPE_RITUAL = 0x80
TYPE_SYNCHRO = 0x2000
TYPE_TOKEN = 0x4000
TYPE_XYZ = 0x800000
TYPE_PENDULUM = 0x1000000
TYPE_LINK = 0x4000000
TYPES_EXTRA_DECK = TYPE_FUSION | TYPE_SYNCHRO | TYPE_XYZ | TYPE_LINK

# Duel options
DUEL_TEST_MODE = 0x01
DUEL_ATTACK_FIRST_TURN = 0x02
DUEL_OBSOLETE_RULING = 0x08
DUEL_PSEUDO_SHUFFLE = 0x10
DUEL_TAG_MODE = 0x20
DUEL_SIMPLE_AI = 0x40
DUEL_RETURN_DECK_TOP = 0x80
DUEL_REVEAL_DECK_SEQ = 0x100

# Query flags (core/common.h)
QUERY_CODE = 0x1
QUERY_POSITION = 0x2
QUERY_ALIAS = 0x4
QUERY_TYPE = 0x8
QUERY_LEVEL = 0x10
QUERY_RANK = 0x20
QUERY_ATTRIBUTE = 0x40
QUERY_RACE = 0x80
QUERY_ATTACK = 0x100
QUERY_DEFENSE = 0x200
QUERY_BASE_ATTACK = 0x400
QUERY_BASE_DEFENSE = 0x800
QUERY_REASON = 0x1000
QUERY_REASON_CARD = 0x2000
QUERY_EQUIP_CARD = 0x4000
QUERY_TARGET_CARD = 0x8000
QUERY_OVERLAY_CARD = 0x10000
QUERY_COUNTERS = 0x20000
QUERY_OWNER = 0x40000
QUERY_STATUS = 0x80000
QUERY_LSCALE = 0x200000
QUERY_RSCALE = 0x400000
QUERY_LINK = 0x800000

_VIEW_QUERY_FLAG = (
    QUERY_CODE
    | QUERY_POSITION
    | QUERY_ALIAS
    | QUERY_TYPE
    | QUERY_LEVEL
    | QUERY_RANK
    | QUERY_ATTRIBUTE
    | QUERY_RACE
    | QUERY_ATTACK
    | QUERY_DEFENSE
    | QUERY_BASE_ATTACK
    | QUERY_BASE_DEFENSE
    | QUERY_OVERLAY_CARD
    | QUERY_COUNTERS
    | QUERY_OWNER
    | QUERY_STATUS
    | QUERY_LSCALE
    | QUERY_RSCALE
    | QUERY_LINK
)

# Replay constants (gframe/replay.h, gframe/config.h)
PRO_VERSION = 0x1362
REPLAY_COMPRESSED = 0x1
REPLAY_TAG = 0x2
REPLAY_DECODED = 0x4
REPLAY_SINGLE_MODE = 0x8
REPLAY_UNIFORM = 0x10
REPLAY_ID_YRP1 = 0x31707279
REPLAY_ID_YRP2 = 0x32707279
SHUFFLE_VERSION_NONE = 1

# Message IDs used by verify_yrp2 / MSG_RETRY detection
MSG_RETRY = 1
MSG_HINT = 2
MSG_WIN = 5
MSG_SELECT_BATTLECMD = 10
MSG_SELECT_IDLECMD = 11
MSG_SELECT_EFFECTYN = 12
MSG_SELECT_YESNO = 13
MSG_SELECT_OPTION = 14
MSG_SELECT_CARD = 15
MSG_SELECT_CHAIN = 16
MSG_SELECT_PLACE = 18
MSG_SELECT_POSITION = 19
MSG_SELECT_TRIBUTE = 20
MSG_SELECT_COUNTER = 22
MSG_SELECT_SUM = 23
MSG_SELECT_DISFIELD = 24
MSG_SORT_CARD = 25
MSG_SELECT_UNSELECT_CARD = 26
MSG_CONFIRM_DECKTOP = 30
MSG_CONFIRM_CARDS = 31
MSG_SHUFFLE_DECK = 32
MSG_SHUFFLE_HAND = 33
MSG_REFRESH_DECK = 34
MSG_SWAP_GRAVE_DECK = 35
MSG_SHUFFLE_SET_CARD = 36
MSG_REVERSE_DECK = 37
MSG_DECK_TOP = 38
MSG_SHUFFLE_EXTRA = 39
MSG_NEW_TURN = 40
MSG_NEW_PHASE = 41
MSG_CONFIRM_EXTRATOP = 42
MSG_MOVE = 50
MSG_POS_CHANGE = 53
MSG_SET = 54
MSG_SWAP = 55
MSG_FIELD_DISABLED = 56
MSG_SUMMONING = 60
MSG_SUMMONED = 61
MSG_SPSUMMONING = 62
MSG_SPSUMMONED = 63
MSG_FLIPSUMMONING = 64
MSG_FLIPSUMMONED = 65
MSG_CHAINING = 70
MSG_CHAINED = 71
MSG_CHAIN_SOLVING = 72
MSG_CHAIN_SOLVED = 73
MSG_CHAIN_END = 74
MSG_CHAIN_NEGATED = 75
MSG_CHAIN_DISABLED = 76
MSG_CARD_SELECTED = 80
MSG_RANDOM_SELECTED = 81
MSG_BECOME_TARGET = 83
MSG_DRAW = 90
MSG_DAMAGE = 91
MSG_RECOVER = 92
MSG_EQUIP = 93
MSG_LPUPDATE = 94
MSG_UNEQUIP = 95
MSG_CARD_TARGET = 96
MSG_CANCEL_TARGET = 97
MSG_PAY_LPCOST = 100
MSG_ADD_COUNTER = 101
MSG_REMOVE_COUNTER = 102
MSG_ATTACK = 110
MSG_BATTLE = 111
MSG_ATTACK_DISABLED = 112
MSG_DAMAGE_STEP_START = 113
MSG_DAMAGE_STEP_END = 114
MSG_MISSED_EFFECT = 120
MSG_TOSS_COIN = 130
MSG_TOSS_DICE = 131
MSG_ROCK_PAPER_SCISSORS = 132
MSG_HAND_RES = 133
MSG_ANNOUNCE_RACE = 140
MSG_ANNOUNCE_ATTRIB = 141
MSG_ANNOUNCE_CARD = 142
MSG_ANNOUNCE_NUMBER = 143
MSG_CARD_HINT = 160
MSG_TAG_SWAP = 161
MSG_RELOAD_FIELD = 162
MSG_AI_NAME = 163
MSG_SHOW_HINT = 164
MSG_PLAYER_HINT = 165
MSG_MATCH_KILL = 170

_CARD_ARTWORK_VERSIONS_OFFSET = 20
EXTRA_SETCODE: dict[int, tuple[int, ...]] = {
    8512558: (0x8F, 0x54, 0x59, 0x82, 0x13A),
    55088578: (0x8F, 0x54, 0x59, 0x82, 0x13A),
}

_SELECT_CARDS_SQL = (
    "SELECT datas.id, datas.ot, datas.alias, datas.setcode, datas.type, "
    "datas.atk, datas.def, datas.level, datas.race, datas.attribute, datas.category, "
    "texts.name, texts.desc, "
    "texts.str1, texts.str2, texts.str3, texts.str4, texts.str5, texts.str6, "
    "texts.str7, texts.str8, texts.str9, texts.str10, texts.str11, texts.str12, "
    "texts.str13, texts.str14, texts.str15, texts.str16 "
    "FROM datas INNER JOIN texts ON datas.id = texts.id"
)


class LuaError(RuntimeError):
    """Raised when ocgcore reports a Lua script error via message_handler."""


def _is_alternative(code: int, alias: int) -> bool:
    return bool(
        alias
        and (alias < code + _CARD_ARTWORK_VERSIONS_OFFSET)
        and (code < alias + _CARD_ARTWORK_VERSIONS_OFFSET)
    )


def _unpack_setcode(raw_value: int) -> tuple[int, ...]:
    value = int(raw_value or 0) & 0xFFFFFFFFFFFFFFFF
    out: list[int] = []
    while value:
        part = value & 0xFFFF
        if part:
            out.append(part)
        value >>= 16
    return tuple(out)


def _default_db_path() -> Path:
    primary = MYCARD_ROOT / "cards.cdb"
    if primary.is_file():
        return primary
    repo_cache = Path(__file__).resolve().parent.parent / ".cache/mycard/cards.cdb"
    if repo_cache.is_file():
        return repo_cache
    return primary


def load_cards(db_path: Path | str | None = None) -> dict[int, dict[str, Any]]:
    """Load ``cards.cdb`` matching ``gframe/data_manager.cpp`` (``ReadDB``)."""
    path = Path(db_path) if db_path is not None else _default_db_path()
    if not path.is_file():
        raise FileNotFoundError(f"cards.cdb not found: {path}")

    uri = path.resolve().as_uri() + "?mode=ro"
    cards: dict[int, dict[str, Any]] = {}
    con = sqlite3.connect(uri, uri=True)
    try:
        cur = con.execute(_SELECT_CARDS_SQL)
        for row in cur:
            code = int(row[0]) & 0xFFFFFFFF
            ot = int(row[1] or 0)
            alias = int(row[2] or 0) & 0xFFFFFFFF
            setcode = _unpack_setcode(row[3])
            ctype = int(row[4] or 0) & 0xFFFFFFFF
            attack = int(row[5] or 0)
            raw_def = int(row[6] or 0)
            if ctype & TYPE_LINK:
                link_marker = raw_def & 0xFFFFFFFF
                defense = 0
            else:
                link_marker = 0
                defense = raw_def
            raw_level = int(row[7] or 0) & 0xFFFFFFFF
            level = raw_level & 0xFF
            lscale = (raw_level >> 24) & 0xFF
            rscale = (raw_level >> 16) & 0xFF
            race = int(row[8] or 0) & 0xFFFFFFFF
            attribute = int(row[9] or 0) & 0xFFFFFFFF
            category = int(row[10] or 0) & 0xFFFFFFFF
            name = row[11] if row[11] is not None else ""
            desc = row[12] if row[12] is not None else ""
            strings = tuple(s if s is not None else "" for s in row[13:29])

            rule_code = 0
            if code == 5405695:
                rule_code = alias
                alias = 0
            elif alias and not (ctype & TYPE_TOKEN) and not _is_alternative(code, alias):
                rule_code = alias
                alias = 0

            cards[code] = {
                "code": code,
                "ot": ot,
                "alias": alias,
                "rule_code": rule_code,
                "setcode": setcode,
                "type": ctype,
                "attack": attack,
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
    finally:
        con.close()

    # Second pass: propagate rule_code onto alt-art cards (data_manager.cpp lines 89-97)
    for cd in cards.values():
        if cd["rule_code"] or not cd["alias"] or (cd["type"] & TYPE_TOKEN):
            continue
        base = cards.get(cd["alias"])
        if base is not None:
            cd["rule_code"] = base["rule_code"]

    # Apply extra_setcode overrides (data_manager.cpp lines 26-29, 98-107)
    for code, extra_sc in EXTRA_SETCODE.items():
        if code in cards:
            cards[code]["setcode"] = extra_sc

    return cards


def seed_sequence_from_int(seed: int | Sequence[int]) -> list[int]:
    """Deterministically derive 8 uint32 words from an int, or pass through 8 uint32s."""
    if isinstance(seed, bool):
        raise TypeError("seed must be an int or a sequence of 8 uint32 ints, not bool")
    if isinstance(seed, int):
        digest = hashlib.sha256(f"cricketarena-ygo-seed:{seed}".encode("ascii")).digest()
        return list(struct.unpack("<8I", digest))
    if isinstance(seed, Sequence) and not isinstance(seed, (str, bytes, bytearray)):
        if len(seed) != SEED_COUNT:
            raise ValueError(f"seed_sequence must have length {SEED_COUNT}, got {len(seed)}")
        out: list[int] = []
        for idx, word in enumerate(seed):
            if isinstance(word, bool) or not isinstance(word, int):
                raise TypeError(f"seed_sequence[{idx}] must be int, got {type(word).__name__}")
            if not 0 <= word <= 0xFFFFFFFF:
                raise ValueError(f"seed_sequence[{idx}] out of uint32 range: {word}")
            out.append(int(word))
        return out
    raise TypeError(f"Unsupported seed type: {type(seed).__name__}")


# ---------------------------------------------------------------------------
# ctypes declarations for ocgapi.h / card_data.h
# ---------------------------------------------------------------------------

class CardData(ctypes.Structure):
    """Exact 80-byte layout of ``struct card_data`` in ``core/card_data.h``."""

    _fields_ = [
        ("code", ctypes.c_uint32),
        ("alias", ctypes.c_uint32),
        ("setcode", ctypes.c_uint16 * SIZE_SETCODE),
        ("type", ctypes.c_uint32),
        ("level", ctypes.c_uint32),
        ("attribute", ctypes.c_uint32),
        ("race", ctypes.c_uint32),
        ("attack", ctypes.c_int32),
        ("defense", ctypes.c_int32),
        ("lscale", ctypes.c_uint32),
        ("rscale", ctypes.c_uint32),
        ("link_marker", ctypes.c_uint32),
        ("rule_code", ctypes.c_uint32),
    ]


if ctypes.sizeof(CardData) != 80:
    raise AssertionError(f"CardData size mismatch: expected 80, got {ctypes.sizeof(CardData)}")

_SCRIPT_READER_CB = ctypes.CFUNCTYPE(
    ctypes.c_void_p,
    ctypes.c_char_p,
    ctypes.POINTER(ctypes.c_int),
)
_CARD_READER_CB = ctypes.CFUNCTYPE(
    ctypes.c_uint32,
    ctypes.c_uint32,
    ctypes.POINTER(CardData),
)
_MESSAGE_HANDLER_CB = ctypes.CFUNCTYPE(
    ctypes.c_uint32,
    ctypes.c_ssize_t,
    ctypes.c_uint32,
)

# Module-level retained native state so C function pointers & buffers are never GC'd.
_LIB_CACHE: dict[Path, ctypes.CDLL] = {}
_SCRIPT_BUFFER_SIZE = 0x100000
_SCRIPT_BUFFER = (ctypes.c_uint8 * _SCRIPT_BUFFER_SIZE)()
_SCRIPT_BUFFER_ADDR = ctypes.addressof(_SCRIPT_BUFFER)
_LOG_BUFFER = ctypes.create_string_buffer(1024)

_ACTIVE_SCRIPT_ROOT: Path = MYCARD_ROOT
_ACTIVE_CARDS: Mapping[int, Mapping[str, Any]] = {}
_ACTIVE_CARD_CACHE: dict[int, CardData] = {}
_ACTIVE_DUELS: dict[int, Duel] = {}
_INIT_LOG_CAPTURE: list[tuple[int, str]] | None = None


def _build_card_struct(card: Mapping[str, Any]) -> CardData:
    cd = CardData()
    cd.code = int(card["code"]) & 0xFFFFFFFF
    cd.alias = int(card.get("alias", 0)) & 0xFFFFFFFF
    raw_sc = card.get("setcode", ())
    if isinstance(raw_sc, int):
        sc_iter = _unpack_setcode(raw_sc)
    else:
        sc_iter = tuple(raw_sc)
    for i, part in enumerate(sc_iter[:SIZE_SETCODE]):
        cd.setcode[i] = int(part) & 0xFFFF
    cd.type = int(card.get("type", 0)) & 0xFFFFFFFF
    cd.level = int(card.get("level", 0)) & 0xFFFFFFFF
    cd.attribute = int(card.get("attribute", 0)) & 0xFFFFFFFF
    cd.race = int(card.get("race", 0)) & 0xFFFFFFFF
    cd.attack = int(card.get("attack", 0))
    cd.defense = int(card.get("defense", 0))
    cd.lscale = int(card.get("lscale", 0)) & 0xFFFFFFFF
    cd.rscale = int(card.get("rscale", 0)) & 0xFFFFFFFF
    cd.link_marker = int(card.get("link_marker", 0)) & 0xFFFFFFFF
    cd.rule_code = int(card.get("rule_code", 0)) & 0xFFFFFFFF
    return cd


@_SCRIPT_READER_CB
def _cb_script_reader(script_name_ptr: bytes | None, slen_ptr: Any) -> int:
    if not script_name_ptr:
        return 0
    try:
        raw_name = script_name_ptr.decode("utf-8", errors="surrogateescape")
        rel = raw_name.replace("\\", "/")
        while rel.startswith("./"):
            rel = rel[2:]
        rel = rel.lstrip("/")
        base = _ACTIVE_SCRIPT_ROOT.resolve()
        candidate = (base / rel).resolve()
        try:
            candidate.relative_to(base)
        except ValueError:
            return 0
        if not candidate.is_file():
            return 0
        data = candidate.read_bytes()
        if len(data) >= _SCRIPT_BUFFER_SIZE:
            return 0
        ctypes.memmove(_SCRIPT_BUFFER_ADDR, data, len(data))
        if slen_ptr:
            slen_ptr[0] = len(data)
        return _SCRIPT_BUFFER_ADDR
    except OSError:
        return 0


@_CARD_READER_CB
def _cb_card_reader(code: int, pdata: Any) -> int:
    if not pdata:
        return 0
    cached = _ACTIVE_CARD_CACHE.get(code)
    if cached is not None:
        ctypes.memmove(pdata, ctypes.byref(cached), 80)
        return 0
    card = _ACTIVE_CARDS.get(code)
    if card is None:
        ctypes.memset(pdata, 0, 80)
        return 0
    cd = _build_card_struct(card)
    _ACTIVE_CARD_CACHE[code] = cd
    ctypes.memmove(pdata, ctypes.byref(cd), 80)
    return 0


@_MESSAGE_HANDLER_CB
def _cb_message_handler(pduel: int, msg_type: int) -> int:
    duel_obj = _ACTIVE_DUELS.get(pduel)
    lib = duel_obj._lib if duel_obj is not None else _LAST_LOADED_LIB
    msg = ""
    if lib is not None and pduel:
        _LOG_BUFFER[0] = b"\x00"
        lib.get_log_message(pduel, _LOG_BUFFER)
        msg = _LOG_BUFFER.value.decode("utf-8", errors="replace")
    if duel_obj is not None:
        duel_obj.log_messages.append((int(msg_type), msg))
        if msg_type != 2:
            duel_obj.lua_errors.append(msg or f"ocgcore error (type={msg_type})")
    elif _INIT_LOG_CAPTURE is not None:
        _INIT_LOG_CAPTURE.append((int(msg_type), msg))
    return 0


_LAST_LOADED_LIB: ctypes.CDLL | None = None


def _load_ocgcore(root: Path | None = None) -> ctypes.CDLL:
    global _LAST_LOADED_LIB
    base = Path(root) if root is not None else MYCARD_ROOT
    so_path = (base / "libocgcore.so").resolve()
    cached = _LIB_CACHE.get(so_path)
    if cached is not None:
        _LAST_LOADED_LIB = cached
        return cached
    if not so_path.is_file():
        raise FileNotFoundError(
            f"libocgcore.so not found at {so_path} (platform={sys.platform})"
        )
    lib = ctypes.CDLL(str(so_path))

    lib.set_script_reader.argtypes = [_SCRIPT_READER_CB]
    lib.set_script_reader.restype = None
    lib.set_card_reader.argtypes = [_CARD_READER_CB]
    lib.set_card_reader.restype = None
    lib.set_message_handler.argtypes = [_MESSAGE_HANDLER_CB]
    lib.set_message_handler.restype = None

    lib.create_duel.argtypes = [ctypes.c_ulong]
    lib.create_duel.restype = ctypes.c_ssize_t
    lib.create_duel_v2.argtypes = [ctypes.POINTER(ctypes.c_uint32)]
    lib.create_duel_v2.restype = ctypes.c_ssize_t
    lib.start_duel.argtypes = [ctypes.c_ssize_t, ctypes.c_uint32]
    lib.start_duel.restype = None
    lib.end_duel.argtypes = [ctypes.c_ssize_t]
    lib.end_duel.restype = None

    lib.set_player_info.argtypes = [
        ctypes.c_ssize_t,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_int32,
    ]
    lib.set_player_info.restype = None

    lib.get_log_message.argtypes = [ctypes.c_ssize_t, ctypes.c_char_p]
    lib.get_log_message.restype = None
    lib.get_message.argtypes = [ctypes.c_ssize_t, ctypes.POINTER(ctypes.c_uint8)]
    lib.get_message.restype = ctypes.c_int32
    lib.process.argtypes = [ctypes.c_ssize_t]
    lib.process.restype = ctypes.c_uint32

    lib.new_card.argtypes = [
        ctypes.c_ssize_t,
        ctypes.c_uint32,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint8,
    ]
    lib.new_card.restype = None

    lib.query_card.argtypes = [
        ctypes.c_ssize_t,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_int32,
    ]
    lib.query_card.restype = ctypes.c_int32

    lib.query_field_count.argtypes = [ctypes.c_ssize_t, ctypes.c_uint8, ctypes.c_uint8]
    lib.query_field_count.restype = ctypes.c_int32

    lib.query_field_card.argtypes = [
        ctypes.c_ssize_t,
        ctypes.c_uint8,
        ctypes.c_uint8,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint8),
        ctypes.c_int32,
    ]
    lib.query_field_card.restype = ctypes.c_int32

    lib.query_field_info.argtypes = [ctypes.c_ssize_t, ctypes.POINTER(ctypes.c_uint8)]
    lib.query_field_info.restype = ctypes.c_int32

    lib.set_responsei.argtypes = [ctypes.c_ssize_t, ctypes.c_int32]
    lib.set_responsei.restype = None
    lib.set_responseb.argtypes = [ctypes.c_ssize_t, ctypes.POINTER(ctypes.c_uint8)]
    lib.set_responseb.restype = None

    lib.preload_script.argtypes = [ctypes.c_ssize_t, ctypes.c_char_p]
    lib.preload_script.restype = ctypes.c_int32

    # Register persistent module-level callbacks once on load.
    lib.set_script_reader(_cb_script_reader)
    lib.set_card_reader(_cb_card_reader)
    lib.set_message_handler(_cb_message_handler)

    _LIB_CACHE[so_path] = lib
    _LAST_LOADED_LIB = lib
    return lib


# ---------------------------------------------------------------------------
# Query buffer decoding & privacy masking
# ---------------------------------------------------------------------------

def _should_hide_card(
    owner_player: int,
    viewer: int | None,
    location: int,
    raw_position: int,
) -> bool:
    if viewer is not None and owner_player == viewer:
        return False
    if location == LOCATION_GRAVE:
        return False
    if location & LOCATION_ONFIELD:
        # Match NetServer::ShouldHideFacedownCode (netserver.h lines 37-39)
        if raw_position & POS_REVEAL:
            return False
        return bool((raw_position & POS_FACEDOWN) or not (raw_position & POS_FACEUP))
    # Hand, Removed (Banished), Extra: visible to opponent only if POS_FACEUP
    return not bool(raw_position & POS_FACEUP)


def _decode_card_entry(
    raw: memoryview,
    offset: int,
    clen: int,
    owner_player: int,
    viewer: int | None,
    expected_location: int,
) -> dict[str, Any]:
    end = offset + clen
    (flag,) = struct.unpack_from("<I", raw, offset + 4)
    pos = offset + 8

    code = 0
    controller = owner_player
    location = expected_location
    sequence = 0
    raw_position = 0
    position = 0
    alias = 0
    ctype = 0
    level = 0
    rank = 0
    attribute = 0
    race = 0
    attack = 0
    defense = 0
    base_attack = 0
    base_defense = 0
    overlay: list[int] = []
    counters: list[dict[str, int]] = []
    owner = owner_player
    status = 0
    lscale = 0
    rscale = 0
    link = 0
    link_marker = 0

    if flag & QUERY_CODE:
        (code,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_POSITION:
        (info_loc,) = struct.unpack_from("<I", raw, pos)
        pos += 4
        controller = info_loc & 0xFF
        location = (info_loc >> 8) & 0xFF
        sequence = (info_loc >> 16) & 0xFF
        raw_position = (info_loc >> 24) & 0xFF
        position = raw_position & ~POS_REVEAL
    if flag & QUERY_ALIAS:
        (alias,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_TYPE:
        (ctype,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_LEVEL:
        (level,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_RANK:
        (rank,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_ATTRIBUTE:
        (attribute,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_RACE:
        (race,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_ATTACK:
        (attack,) = struct.unpack_from("<i", raw, pos)
        pos += 4
    if flag & QUERY_DEFENSE:
        (defense,) = struct.unpack_from("<i", raw, pos)
        pos += 4
    if flag & QUERY_BASE_ATTACK:
        (base_attack,) = struct.unpack_from("<i", raw, pos)
        pos += 4
    if flag & QUERY_BASE_DEFENSE:
        (base_defense,) = struct.unpack_from("<i", raw, pos)
        pos += 4
    if flag & QUERY_REASON:
        pos += 4
    if flag & QUERY_REASON_CARD:
        pos += 4
    if flag & QUERY_EQUIP_CARD:
        pos += 4
    if flag & QUERY_TARGET_CARD:
        (tcount,) = struct.unpack_from("<i", raw, pos)
        pos += 4 + 4 * max(0, tcount)
    if flag & QUERY_OVERLAY_CARD:
        (ocount,) = struct.unpack_from("<i", raw, pos)
        pos += 4
        if ocount > 0:
            overlay = list(struct.unpack_from(f"<{ocount}I", raw, pos))
            pos += 4 * ocount
    if flag & QUERY_COUNTERS:
        (ccount,) = struct.unpack_from("<i", raw, pos)
        pos += 4
        for _ in range(max(0, ccount)):
            (packed_c,) = struct.unpack_from("<I", raw, pos)
            pos += 4
            counters.append({"type": packed_c & 0xFFFF, "count": (packed_c >> 16) & 0xFFFF})
    if flag & QUERY_OWNER:
        (owner,) = struct.unpack_from("<i", raw, pos)
        pos += 4
    if flag & QUERY_STATUS:
        (status,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_LSCALE:
        (lscale,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_RSCALE:
        (rscale,) = struct.unpack_from("<I", raw, pos)
        pos += 4
    if flag & QUERY_LINK:
        link, link_marker = struct.unpack_from("<II", raw, pos)
        pos += 8

    if pos > end:
        raise ValueError(f"query_field_card entry overrun: parsed {pos - offset} > {clen}")

    hidden = _should_hide_card(owner_player, viewer, location, raw_position)
    if hidden:
        return {
            "code": 0,
            "alias": 0,
            "controller": controller,
            "location": location,
            "sequence": sequence,
            "position": position,
            "type": 0,
            "level": 0,
            "rank": 0,
            "attribute": 0,
            "race": 0,
            "attack": 0,
            "defense": 0,
            "base_attack": 0,
            "base_defense": 0,
            "lscale": 0,
            "rscale": 0,
            "link": 0,
            "link_marker": 0,
            "overlay": [],
            "counters": [],
            "owner": controller,
            "status": 0,
            "hidden": True,
        }

    return {
        "code": code,
        "alias": alias,
        "controller": controller,
        "location": location,
        "sequence": sequence,
        "position": position,
        "type": ctype,
        "level": level,
        "rank": rank,
        "attribute": attribute,
        "race": race,
        "attack": attack,
        "defense": defense,
        "base_attack": base_attack,
        "base_defense": base_defense,
        "lscale": lscale,
        "rscale": rscale,
        "link": link,
        "link_marker": link_marker,
        "overlay": overlay,
        "counters": counters,
        "owner": owner,
        "status": status,
        "hidden": False,
    }


def _decode_field_zone(
    buf_bytes: bytes,
    owner_player: int,
    viewer: int | None,
    location: int,
) -> list[dict[str, Any] | None]:
    raw = memoryview(buf_bytes)
    total = len(raw)
    pos = 0
    items: list[dict[str, Any] | None] = []
    while pos < total:
        if pos + 4 > total:
            raise ValueError(f"Truncated query_field_card length header at byte {pos}")
        (clen,) = struct.unpack_from("<i", raw, pos)
        if clen <= LEN_EMPTY:
            items.append(None)
            pos += LEN_EMPTY
            continue
        if pos + clen > total:
            raise ValueError(f"Truncated query_field_card entry at byte {pos} (need {clen})")
        items.append(
            _decode_card_entry(raw, pos, clen, owner_player, viewer, location)
        )
        pos += clen
    return items


# ---------------------------------------------------------------------------
# Duel wrapper
# ---------------------------------------------------------------------------

class Duel:
    """Managed native ``libocgcore.so`` duel instance with ``.yrp2`` recording."""

    def __init__(
        self,
        cards: Mapping[int, Mapping[str, Any]],
        seed: int | Sequence[int],
        decks: Sequence[tuple[Sequence[int], Sequence[int]]],
        *,
        lp: int = 8000,
        start_hand: int = 5,
        draw_count: int = 1,
        duel_rule: int = 5,
        no_shuffle: bool = False,
        mycard_root: Path | str | None = None,
    ) -> None:
        global _ACTIVE_SCRIPT_ROOT, _ACTIVE_CARDS, _INIT_LOG_CAPTURE

        if len(decks) != 2:
            raise ValueError(f"Expected 2 decks [(main0, extra0), (main1, extra1)], got {len(decks)}")

        self._root = Path(mycard_root) if mycard_root is not None else MYCARD_ROOT
        if not (self._root / "script" / "constant.lua").is_file():
            raise FileNotFoundError(
                f"MyCard scripts not found under {self._root / 'script'}"
            )

        self._lib = _load_ocgcore(self._root)
        self._cards = cards
        self.seed_sequence = seed_sequence_from_int(seed)
        self.lp = int(lp)
        self.start_hand = int(start_hand)
        self.draw_count = int(draw_count)
        self.duel_rule = int(duel_rule)
        self.no_shuffle = bool(no_shuffle)
        self.duel_flag = ((self.duel_rule & 0xFFFF) << 16) | (
            DUEL_PSEUDO_SHUFFLE if self.no_shuffle else 0
        )

        self.lua_errors: list[str] = []
        self.log_messages: list[tuple[int, str]] = []
        self._responses: list[bytes] = []
        self._last_response_pending = False
        self._replay_decks: list[tuple[list[int], list[int]]] = []
        self._ended = False
        self._closed = False
        self._pduel = 0
        self._msg_buf = (ctypes.c_uint8 * SIZE_MESSAGE_BUFFER)()
        self._query_buf = (ctypes.c_uint8 * SIZE_QUERY_BUFFER)()
        self._start_time = int(time.time()) & 0xFFFFFFFF

        # Activate card table & script root for C callbacks.
        _ACTIVE_SCRIPT_ROOT = self._root
        if _ACTIVE_CARDS is not cards:
            _ACTIVE_CARDS = cards
            _ACTIVE_CARD_CACHE.clear()

        # Re-bind callbacks in case another loader overwrote them.
        self._lib.set_script_reader(_cb_script_reader)
        self._lib.set_card_reader(_cb_card_reader)
        self._lib.set_message_handler(_cb_message_handler)

        seed_arr = (ctypes.c_uint32 * SEED_COUNT)(*self.seed_sequence)
        init_logs: list[tuple[int, str]] = []
        _INIT_LOG_CAPTURE = init_logs
        try:
            pduel = int(self._lib.create_duel_v2(seed_arr))
        finally:
            _INIT_LOG_CAPTURE = None

        if not pduel:
            raise RuntimeError("create_duel_v2 returned null")

        self._pduel = pduel
        _ACTIVE_DUELS[pduel] = self
        for msg_type, msg in init_logs:
            self.log_messages.append((msg_type, msg))
            if msg_type != 2:
                self.lua_errors.append(msg or f"ocgcore init error (type={msg_type})")

        try:
            self._lib.set_player_info(self._pduel, 0, self.lp, self.start_hand, self.draw_count)
            self._lib.set_player_info(self._pduel, 1, self.lp, self.start_hand, self.draw_count)

            # Insert cards rbegin -> rend matching single_duel.cpp lines 454-464 so main[0]
            # sits at list_main.back() and is drawn first.
            for player_id, (main_deck, extra_deck) in enumerate(decks):
                main_insert = [int(c) & 0xFFFFFFFF for c in reversed(main_deck)]
                extra_insert = [int(c) & 0xFFFFFFFF for c in reversed(extra_deck)]
                for code in main_insert:
                    self._lib.new_card(
                        self._pduel,
                        code,
                        player_id,
                        player_id,
                        LOCATION_DECK,
                        0,
                        POS_FACEDOWN_DEFENSE,
                    )
                for code in extra_insert:
                    self._lib.new_card(
                        self._pduel,
                        code,
                        player_id,
                        player_id,
                        LOCATION_EXTRA,
                        0,
                        POS_FACEDOWN_DEFENSE,
                    )
                self._replay_decks.append((main_insert, extra_insert))

            self._lib.start_duel(self._pduel, self.duel_flag)
        except Exception:
            self.close()
            raise

    def __enter__(self) -> Duel:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed and self._pduel:
            pduel = self._pduel
            self._closed = True
            self._pduel = 0
            _ACTIVE_DUELS.pop(pduel, None)
            self._lib.end_duel(pduel)

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def _ensure_open(self) -> None:
        if self._closed or not self._pduel:
            raise RuntimeError("Duel has already been closed")

    def _activate_globals(self) -> None:
        global _ACTIVE_SCRIPT_ROOT, _ACTIVE_CARDS
        _ACTIVE_SCRIPT_ROOT = self._root
        if _ACTIVE_CARDS is not self._cards:
            _ACTIVE_CARDS = self._cards
            _ACTIVE_CARD_CACHE.clear()

    def process(self) -> bytes:
        """Advance ocgcore and return the next raw message batch (or ``b''`` when ended)."""
        self._ensure_open()
        self._activate_globals()
        if self.lua_errors:
            raise LuaError("\n".join(self.lua_errors))
        if self._ended:
            return b""

        empty_ticks = 0
        while True:
            result = int(self._lib.process(self._pduel))
            if self.lua_errors:
                raise LuaError("\n".join(self.lua_errors))

            eng_len = result & PROCESSOR_BUFFER_LEN
            eng_flag = result & PROCESSOR_FLAG
            if eng_flag == PROCESSOR_END:
                self._ended = True

            if eng_len > 0:
                if eng_len > len(self._msg_buf):
                    self._msg_buf = (ctypes.c_uint8 * eng_len)()
                got = int(self._lib.get_message(self._pduel, self._msg_buf))
                data = bytes(self._msg_buf[:got])
                if self._last_response_pending:
                    if data and data[0] == MSG_RETRY:
                        if self._responses:
                            self._responses.pop()
                    self._last_response_pending = False
                return data

            if eng_flag == PROCESSOR_END:
                return b""
            # PROCESSOR_WAIT (e.g. Duel.ConfirmCards) and completed ANNOUNCE_* units
            # return PROCESSOR_WAITING | 0 after popping themselves; continue stepping
            # just like SingleDuel::Process() and ReplayMode::ReplayThread().
            empty_ticks += 1
            if empty_ticks > 10000:
                raise RuntimeError("ocgcore produced >10000 empty process() ticks without progress")

    def respond(self, response: int | bytes | bytearray | memoryview) -> None:
        """Submit a player response to ocgcore and record it for ``.yrp2`` replay."""
        self._ensure_open()
        self._activate_globals()
        if isinstance(response, bool):
            raise TypeError("response must be int or bytes, not bool")
        if isinstance(response, int):
            if -(1 << 31) <= response < (1 << 31):
                packed = struct.pack("<i", response)
                val_i32 = response
            elif (1 << 31) <= response < (1 << 32):
                packed = struct.pack("<I", response)
                val_i32 = response - (1 << 32)
            else:
                raise ValueError(f"int response out of 32-bit range: {response}")
            self._lib.set_responsei(self._pduel, val_i32)
            self._responses.append(packed)
            self._last_response_pending = True
            return

        if isinstance(response, (bytes, bytearray, memoryview)):
            raw = bytes(response)
            if not 1 <= len(raw) <= 255:
                raise ValueError(f"bytes response length must be in 1..255, got {len(raw)}")
            buf = (ctypes.c_uint8 * SIZE_RETURN_VALUE)()
            ctypes.memmove(buf, raw, len(raw))
            self._lib.set_responseb(self._pduel, buf)
            self._responses.append(raw)
            self._last_response_pending = True
            return

        raise TypeError(f"response must be int or bytes, got {type(response).__name__}")

    def _query_zone_raw(self, player: int, location: int) -> bytes:
        length = int(
            self._lib.query_field_card(
                self._pduel,
                player,
                location,
                _VIEW_QUERY_FLAG,
                self._query_buf,
                0,
            )
        )
        if length <= 0:
            return b""
        return bytes(self._query_buf[:length])

    def _query_lps(self) -> tuple[int, int]:
        length = int(self._lib.query_field_info(self._pduel, self._query_buf))
        if length < 10:
            return (self.lp, self.lp)
        raw = bytes(self._query_buf[:length])
        # Byte 0: MSG_RELOAD_FIELD, byte 1: duel_rule
        offset = 2
        lps: list[int] = []
        for _ in range(2):
            (lp_val,) = struct.unpack_from("<i", raw, offset)
            offset += 4
            lps.append(lp_val)
            for _ in range(7):
                present = raw[offset]
                offset += 1 + (2 if present else 0)
            for _ in range(8):
                present = raw[offset]
                offset += 1 + (1 if present else 0)
            offset += 6
        return (lps[0], lps[1])

    def view(self, viewer: int | None) -> dict[str, Any]:
        """Return a strictly privacy-masked board view from ``viewer``'s perspective.

        ``viewer`` is ``0`` or ``1`` (native player index), or ``None`` for a
        spectator/public view that hides both players' private zones.
        """
        self._ensure_open()
        if viewer not in (0, 1, None):
            raise ValueError(f"viewer must be 0, 1, or None; got {viewer!r}")

        lps = self._query_lps()
        players: list[dict[str, Any]] = []
        for p in (0, 1):
            deck_count = int(self._lib.query_field_count(self._pduel, p, LOCATION_DECK))
            hand_raw = _decode_field_zone(
                self._query_zone_raw(p, LOCATION_HAND), p, viewer, LOCATION_HAND
            )
            hand = [c for c in hand_raw if c is not None]

            monsters = _decode_field_zone(
                self._query_zone_raw(p, LOCATION_MZONE), p, viewer, LOCATION_MZONE
            )
            if len(monsters) < 7:
                monsters.extend([None] * (7 - len(monsters)))
            else:
                monsters = monsters[:7]

            spells = _decode_field_zone(
                self._query_zone_raw(p, LOCATION_SZONE), p, viewer, LOCATION_SZONE
            )
            if len(spells) < 8:
                spells.extend([None] * (8 - len(spells)))
            else:
                spells = spells[:8]

            grave_raw = _decode_field_zone(
                self._query_zone_raw(p, LOCATION_GRAVE), p, viewer, LOCATION_GRAVE
            )
            grave = [c for c in grave_raw if c is not None]

            banished_raw = _decode_field_zone(
                self._query_zone_raw(p, LOCATION_REMOVED), p, viewer, LOCATION_REMOVED
            )
            banished = [c for c in banished_raw if c is not None]

            extra_raw = _decode_field_zone(
                self._query_zone_raw(p, LOCATION_EXTRA), p, viewer, LOCATION_EXTRA
            )
            extra = [c for c in extra_raw if c is not None]
            extra_faceup_count = sum(1 for c in extra if c["position"] & POS_FACEUP)

            players.append(
                {
                    "lp": lps[p],
                    "deck_count": deck_count,
                    "hand_count": len(hand),
                    "extra_count": len(extra),
                    "extra_faceup_count": extra_faceup_count,
                    "hand": hand,
                    "monsters": monsters,
                    "spells": spells,
                    "grave": grave,
                    "banished": banished,
                    "extra": extra,
                }
            )

        return {"viewer": viewer, "players": players}

    def write_yrp2(
        self,
        path: Path | str,
        names: tuple[str, str] = ("Seat 1", "Seat 2"),
    ) -> Path:
        """Write a standard uncompressed ``.yrp2`` replay file (matching ``replay.h``)."""
        if len(names) != 2:
            raise ValueError(f"Expected 2 player names, got {len(names)}")

        payload = bytearray()
        for name in names:
            payload.extend(_encode_replay_name(name))

        # DuelParameters: start_lp, start_hand, draw_count, duel_flag
        payload.extend(
            struct.pack("<iiiI", self.lp, self.start_hand, self.draw_count, self.duel_flag)
        )

        # Decks in new_card insertion order (matching single_duel.cpp & replay_mode.cpp)
        for main_insert, extra_insert in self._replay_decks:
            payload.extend(struct.pack("<I", len(main_insert)))
            if main_insert:
                payload.extend(struct.pack(f"<{len(main_insert)}I", *main_insert))
            payload.extend(struct.pack("<I", len(extra_insert)))
            if extra_insert:
                payload.extend(struct.pack(f"<{len(extra_insert)}I", *extra_insert))

        # Length-prefixed responses: [uint8 len][bytes]
        for resp in self._responses:
            rlen = min(len(resp), 255)
            payload.append(rlen)
            payload.extend(resp[:rlen])

        props = bytearray(8)
        props[7] = SHUFFLE_VERSION_NONE

        # ExtendedReplayHeader (80 bytes)
        header = bytearray()
        header.extend(
            struct.pack(
                "<IIIIII8s",
                REPLAY_ID_YRP2,
                PRO_VERSION,
                REPLAY_UNIFORM,
                0,
                len(payload),
                self._start_time,
                bytes(props),
            )
        )
        header.extend(struct.pack("<8I", *self.seed_sequence))
        header.append(1)  # header_version = 1
        header.extend(bytes(15))  # value[15]
        if len(header) != 80:
            raise AssertionError(f"ExtendedReplayHeader size error: {len(header)}")

        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(bytes(header) + bytes(payload))
        return out_path


# ---------------------------------------------------------------------------
# .yrp2 parsing & deterministic verification (gframe/replay.cpp, replay_mode.cpp)
# ---------------------------------------------------------------------------

def _encode_replay_name(name: str) -> bytes:
    """Encode a player name into 20 uint16 UTF-16LE code units (40 bytes, NUL-terminated)."""
    encoded = name.encode("utf-16-le")
    # Reserve at least 2 bytes for NUL terminator; avoid cutting a surrogate pair.
    if len(encoded) > 38:
        truncated = name
        while len(truncated.encode("utf-16-le")) > 38:
            truncated = truncated[:-1]
        encoded = truncated.encode("utf-16-le")
    return encoded.ljust(40, b"\x00")


def _decode_replay_name(raw40: bytes) -> str:
    text = raw40.decode("utf-16-le", errors="replace")
    nul = text.find("\x00")
    return text[:nul] if nul != -1 else text


def parse_yrp2(path: Path | str) -> dict[str, Any]:
    """Parse an uncompressed (or LZMA1-compressed) ``.yrp2`` replay file."""
    file_path = Path(path)
    raw = file_path.read_bytes()
    if len(raw) < 80:
        raise ValueError(f"Replay too short ({len(raw)} bytes): {file_path}")

    rid, version, flag, seed, datasize, start_time, props = struct.unpack_from("<IIIIII8s", raw, 0)
    if rid != REPLAY_ID_YRP2:
        raise ValueError(f"Not a .yrp2 replay (id=0x{rid:08x}): {file_path}")
    if version < 0x12D0:
        raise ValueError(f"Unsupported replay version 0x{version:x}: {file_path}")
    if version >= 0x1353 and not (flag & REPLAY_UNIFORM):
        raise ValueError(f"Replay missing REPLAY_UNIFORM flag (flag=0x{flag:x}): {file_path}")
    if flag & (REPLAY_TAG | REPLAY_SINGLE_MODE):
        raise ValueError(f"Unsupported tag/single-mode replay flag=0x{flag:x}: {file_path}")

    seed_sequence = list(struct.unpack_from("<8I", raw, 32))
    header_version = raw[64]
    body = raw[80:]

    if flag & REPLAY_COMPRESSED:
        lc = props[0] % 9
        rem = props[0] // 9
        lp = rem % 5
        pb = rem // 5
        (dict_size,) = struct.unpack_from("<I", props, 1)
        filters = [{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb, "dict_size": dict_size}]
        payload = lzma.decompress(body, format=lzma.FORMAT_RAW, filters=filters)
        if datasize and len(payload) > datasize:
            payload = payload[:datasize]
    else:
        payload = body

    off = 0
    if len(payload) < 80 + 16:
        raise ValueError("Truncated replay header payload")

    name0 = _decode_replay_name(payload[off : off + 40])
    off += 40
    name1 = _decode_replay_name(payload[off : off + 40])
    off += 40

    start_lp, start_hand, draw_count, duel_flag = struct.unpack_from("<iiiI", payload, off)
    off += 16

    decks: list[tuple[list[int], list[int]]] = []
    for _ in range(2):
        (main_count,) = struct.unpack_from("<I", payload, off)
        off += 4
        main_codes = list(struct.unpack_from(f"<{main_count}I", payload, off))
        off += 4 * main_count
        (extra_count,) = struct.unpack_from("<I", payload, off)
        off += 4
        extra_codes = list(struct.unpack_from(f"<{extra_count}I", payload, off))
        off += 4 * extra_count
        decks.append((main_codes, extra_codes))

    responses: list[bytes] = []
    while off < len(payload):
        rlen = payload[off]
        off += 1
        if off + rlen > len(payload):
            raise ValueError(f"Truncated replay response at offset {off} (need {rlen})")
        responses.append(payload[off : off + rlen])
        off += rlen

    return {
        "id": rid,
        "version": version,
        "flag": flag,
        "seed": seed,
        "datasize": datasize,
        "start_time": start_time,
        "props": props,
        "seed_sequence": seed_sequence,
        "header_version": header_version,
        "names": (name0, name1),
        "start_lp": start_lp,
        "start_hand": start_hand,
        "draw_count": draw_count,
        "duel_flag": duel_flag,
        "decks": decks,  # In new_card insertion order (matches replay_mode.cpp)
        "responses": responses,
    }


_FIXED_MSG_SIZES: dict[int, int] = {
    MSG_RETRY: 0,
    MSG_HINT: 6,
    MSG_WIN: 2,
    MSG_SHUFFLE_DECK: 1,
    MSG_REFRESH_DECK: 1,
    MSG_SWAP_GRAVE_DECK: 1,
    MSG_REVERSE_DECK: 0,
    MSG_DECK_TOP: 6,
    MSG_NEW_TURN: 1,
    MSG_NEW_PHASE: 2,
    MSG_MOVE: 16,
    MSG_POS_CHANGE: 9,
    MSG_SET: 8,
    MSG_SWAP: 16,
    MSG_FIELD_DISABLED: 4,
    MSG_SUMMONING: 8,
    MSG_SUMMONED: 0,
    MSG_SPSUMMONING: 8,
    MSG_SPSUMMONED: 0,
    MSG_FLIPSUMMONING: 8,
    MSG_FLIPSUMMONED: 0,
    MSG_CHAINING: 16,
    MSG_CHAINED: 1,
    MSG_CHAIN_SOLVING: 1,
    MSG_CHAIN_SOLVED: 1,
    MSG_CHAIN_END: 0,
    MSG_CHAIN_NEGATED: 1,
    MSG_CHAIN_DISABLED: 1,
    MSG_DAMAGE: 5,
    MSG_RECOVER: 5,
    MSG_EQUIP: 8,
    MSG_LPUPDATE: 5,
    MSG_UNEQUIP: 4,
    MSG_CARD_TARGET: 8,
    MSG_CANCEL_TARGET: 8,
    MSG_PAY_LPCOST: 5,
    MSG_ADD_COUNTER: 7,
    MSG_REMOVE_COUNTER: 7,
    MSG_ATTACK: 8,
    MSG_BATTLE: 26,
    MSG_ATTACK_DISABLED: 0,
    MSG_DAMAGE_STEP_START: 0,
    MSG_DAMAGE_STEP_END: 0,
    MSG_MISSED_EFFECT: 8,
    MSG_HAND_RES: 1,
    MSG_CARD_HINT: 9,
    MSG_PLAYER_HINT: 6,
    MSG_MATCH_KILL: 4,
}

_PROMPT_MSGS = frozenset(
    {
        MSG_SELECT_BATTLECMD,
        MSG_SELECT_IDLECMD,
        MSG_SELECT_EFFECTYN,
        MSG_SELECT_YESNO,
        MSG_SELECT_OPTION,
        MSG_SELECT_CARD,
        MSG_SELECT_CHAIN,
        MSG_SELECT_PLACE,
        MSG_SELECT_POSITION,
        MSG_SELECT_TRIBUTE,
        MSG_SELECT_COUNTER,
        MSG_SELECT_SUM,
        MSG_SELECT_DISFIELD,
        MSG_SORT_CARD,
        MSG_SELECT_UNSELECT_CARD,
        MSG_ROCK_PAPER_SCISSORS,
        MSG_ANNOUNCE_RACE,
        MSG_ANNOUNCE_ATTRIB,
        MSG_ANNOUNCE_CARD,
        MSG_ANNOUNCE_NUMBER,
    }
)


def _scan_replay_messages(data: bytes) -> tuple[bool, tuple[int, int] | None]:
    """Walk one ocgcore process buffer matching ``ReplayMode::ReplayAnalyze``.

    Returns ``(needs_response, win_info)`` where ``win_info`` is
    ``(win_player, win_reason)`` when ``MSG_WIN`` is encountered.
    """
    n = len(data)
    pos = 0
    needs_response = False
    win_info: tuple[int, int] | None = None

    def take(size: int) -> int:
        nonlocal pos
        if pos + size > n:
            raise ValueError(f"Truncated ocgcore message at byte {pos}, need {size} of {n}")
        start = pos
        pos += size
        return start

    while pos < n:
        msg = data[take(1)]
        if msg == MSG_RETRY:
            raise RuntimeError("Replay triggered MSG_RETRY")
        if msg == MSG_WIN:
            p = take(2)
            win_info = (data[p], data[p + 1])
            return (False, win_info)
        if msg in _FIXED_MSG_SIZES:
            take(_FIXED_MSG_SIZES[msg])
            continue

        if msg == MSG_SELECT_BATTLECMD:
            take(1)  # player
            c_act = data[take(1)]
            take(c_act * 11)
            c_atk = data[take(1)]
            take(c_atk * 8 + 2)
        elif msg == MSG_SELECT_IDLECMD:
            take(1)  # player
            for _ in range(5):
                cnt = data[take(1)]
                take(cnt * 7)
            c_act = data[take(1)]
            take(c_act * 11 + 3)
        elif msg == MSG_SELECT_EFFECTYN:
            take(13)
        elif msg == MSG_SELECT_YESNO:
            take(5)
        elif msg == MSG_SELECT_OPTION:
            take(1)
            cnt = data[take(1)]
            take(cnt * 4)
        elif msg in (MSG_SELECT_CARD, MSG_SELECT_TRIBUTE):
            take(4)
            cnt = data[take(1)]
            take(cnt * 8)
        elif msg == MSG_SELECT_UNSELECT_CARD:
            take(5)
            c1 = data[take(1)]
            take(c1 * 8)
            c2 = data[take(1)]
            take(c2 * 8)
        elif msg == MSG_SELECT_CHAIN:
            take(1)
            cnt = data[take(1)]
            take(9 + cnt * 14)
        elif msg in (MSG_SELECT_PLACE, MSG_SELECT_DISFIELD, MSG_SELECT_POSITION):
            take(6)
        elif msg == MSG_SELECT_COUNTER:
            take(5)
            cnt = data[take(1)]
            take(cnt * 9)
        elif msg == MSG_SELECT_SUM:
            take(8)
            c1 = data[take(1)]
            take(c1 * 11)
            c2 = data[take(1)]
            take(c2 * 11)
        elif msg == MSG_SORT_CARD:
            take(1)
            cnt = data[take(1)]
            take(cnt * 7)
        elif msg in (MSG_CONFIRM_DECKTOP, MSG_CONFIRM_EXTRATOP):
            take(1)
            cnt = data[take(1)]
            take(cnt * 7)
        elif msg == MSG_CONFIRM_CARDS:
            take(2)
            cnt = data[take(1)]
            take(cnt * 7)
        elif msg in (MSG_SHUFFLE_HAND, MSG_SHUFFLE_EXTRA):
            take(1)
            cnt = data[take(1)]
            take(cnt * 4)
        elif msg == MSG_SHUFFLE_SET_CARD:
            take(1)
            cnt = data[take(1)]
            take(cnt * 8)
        elif msg in (MSG_CARD_SELECTED, MSG_RANDOM_SELECTED, MSG_DRAW):
            take(1)
            cnt = data[take(1)]
            take(cnt * 4)
        elif msg == MSG_BECOME_TARGET:
            cnt = data[take(1)]
            take(cnt * 4)
        elif msg in (MSG_TOSS_COIN, MSG_TOSS_DICE):
            take(1)
            cnt = data[take(1)]
            take(cnt)
        elif msg == MSG_ROCK_PAPER_SCISSORS:
            take(1)
        elif msg in (MSG_ANNOUNCE_RACE, MSG_ANNOUNCE_ATTRIB):
            take(6)
        elif msg in (MSG_ANNOUNCE_CARD, MSG_ANNOUNCE_NUMBER):
            take(1)
            cnt = data[take(1)]
            take(cnt * 4)
        elif msg == MSG_TAG_SWAP:
            p = take(9)
            c_main = data[p + 2]
            c_extra = data[p + 4]
            take((c_main + c_extra) * 4)
        elif msg == MSG_RELOAD_FIELD:
            take(1)  # duel_rule
            for _ in range(2):
                take(4)  # lp
                for _ in range(7):
                    if data[take(1)]:
                        take(2)
                for _ in range(8):
                    if data[take(1)]:
                        take(1)
                take(6)
            chains = data[take(1)]
            take(chains * 15)
        elif msg in (MSG_AI_NAME, MSG_SHOW_HINT):
            (slen,) = struct.unpack_from("<H", data, take(2))
            take(slen + 1)
        else:
            raise ValueError(f"Unknown ocgcore message id {msg} at byte {pos - 1}")

        if msg in _PROMPT_MSGS:
            needs_response = True
            if pos != n:
                raise ValueError(
                    f"Trailing {n - pos} bytes after prompt message {msg}"
                )
            return (True, None)

    return (needs_response, win_info)


def verify_yrp2(
    path: Path | str,
    cards: Mapping[int, Mapping[str, Any]] | None = None,
    *,
    mycard_root: Path | str | None = None,
    allow_incomplete: bool = False,
) -> dict[str, Any]:
    """Replay a ``.yrp`` / ``.yrp2`` file (``YRP2`` magic ``0x32707279``) in a fresh ``Duel`` and verify outcome."""
    parsed = parse_yrp2(path)
    root = Path(mycard_root) if mycard_root is not None else MYCARD_ROOT
    card_db = cards if cards is not None else load_cards(root / "cards.cdb")

    # parse_yrp2 stores decks in new_card insertion order; Duel reverses inputs, so reverse here.
    duel_decks = [
        (list(reversed(main_ins)), list(reversed(extra_ins)))
        for main_ins, extra_ins in parsed["decks"]
    ]
    duel_flag = parsed["duel_flag"]
    duel_rule = (duel_flag >> 16) or 5
    no_shuffle = bool(duel_flag & DUEL_PSEUDO_SHUFFLE)

    responses: list[bytes] = parsed["responses"]
    resp_idx = 0
    win_info: tuple[int, int] | None = None

    with Duel(
        card_db,
        parsed["seed_sequence"],
        duel_decks,
        lp=parsed["start_lp"],
        start_hand=parsed["start_hand"],
        draw_count=parsed["draw_count"],
        duel_rule=duel_rule,
        no_shuffle=no_shuffle,
        mycard_root=root,
    ) as duel:
        while data := duel.process():
            needs_response, got_win = _scan_replay_messages(data)
            if got_win is not None:
                win_info = got_win
                break
            if needs_response:
                if resp_idx >= len(responses):
                    if allow_incomplete:
                        break
                    raise RuntimeError(
                        f"Replay ran out of responses at step {resp_idx + 1} "
                        f"(had {len(responses)})"
                    )
                duel.respond(responses[resp_idx])
                resp_idx += 1

        lua_errors = list(duel.lua_errors)

    if win_info is None:
        if not allow_incomplete:
            raise RuntimeError(
                f"Replay ended without MSG_WIN after {resp_idx}/{len(responses)} responses"
            )
        return {
            "path": str(path),
            "names": parsed["names"],
            "seed_sequence": parsed["seed_sequence"],
            "winner": None,
            "win_player": None,
            "win_reason": None,
            "steps": resp_idx,
            "responses_total": len(responses),
            "responses_consumed": resp_idx,
            "lua_errors": lua_errors,
            "complete": False,
        }

    if resp_idx != len(responses):
        raise RuntimeError(
            f"Replay reached MSG_WIN after {resp_idx} responses, "
            f"but file contains {len(responses)} responses"
        )

    win_player, win_reason = win_info
    winner = win_player + 1 if win_player in (0, 1) else None
    return {
        "path": str(path),
        "names": parsed["names"],
        "seed_sequence": parsed["seed_sequence"],
        "winner": winner,
        "win_player": win_player,
        "win_reason": win_reason,
        "steps": resp_idx,
        "responses_total": len(responses),
        "responses_consumed": resp_idx,
        "lua_errors": lua_errors,
        "complete": True,
    }


verify_yrp = verify_yrp2
