"""Championship Round 4 Bracket 3 strategy for Doctor Doom, Unrivaled.

Upgrades from Round 3 post-mortem of all 24 tournament logs:
1. Anti-Draw-Trap Shield: Tainted Pact stops at libraryCount == 1 when an enemy
   draw-trap (Geier Reach Sanitarium / Mikokoro / Manhole Cover / Loran) is on
   board; Strip Mine snipes enemy active draw-traps before comboing; 2-tap stack
   counter-response taps Marvin / untaps via Thousand-Year Elixir over enemy
   forced-draw abilities; holds 0-card Demonic Consultation against live traps.
2. Aura-Neutralized Doom Engine: Detects Kenrith's Transformation, Lignify,
   Song of the Dryads, Imprisoned in the Moon, etc. via CardView.attachedTo;
   prioritizes destroying/exiling Auras on our Doom (220.0), frees Forested Doom
   with Strip Mine or sacrifices Elked Doom to Phyrexian Tower / Gate to Phyrexia,
   and never wastes removal freeing an enemy's already-neutralized Doctor Doom.
3. Non-Self-Sabotaging Stax Timing: Never pops Blast Zone or spends removal on
   symmetric anti-Doom locks (Pithing Needle, Cursed Totem, Damping Matrix) when
   an enemy controls active Doctor Doom and we cannot capitalize first.
4. Universal Sacrifice Guard: Prevents Phyrexian Tower, Gate to Phyrexia, and
   Beseech the Mirror from ever sacrificing healthy Doctor Doom, Marvin,
   Divining Witch, Conqueror's Flail, Defense Grid, or Sol Ring.
5. Combo-Turn Tutor & Mana Ordering: Outscores mana-negative rocks with to-hand
   tutors whenever Doom can tap to win this turn; excludes Untaidake & Command
   Beacon from non-legendary spell mana estimates; strips blue countermagic with
   Duress / Thoughtseize / Inquisition before comboing; supports Soul Shatter,
   Toxic Deluge, Introduction to Annihilation, Gate to Phyrexia, and Strip Mine.
"""
import gzip
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk

_HERE = Path(__file__).resolve().parent
_CAT_PATH = _HERE / "catalog.json.gz"
CATALOG: dict[str, list[int]] = (
    json.loads(gzip.decompress(_CAT_PATH.read_bytes()).decode("utf-8"))
    if _CAT_PATH.is_file()
    else {}
)

F_LAND         = 1 << 0
F_CREATURE     = 1 << 1
F_ARTIFACT     = 1 << 2
F_ENCHANTMENT  = 1 << 3
F_PLANESWALKER = 1 << 4
F_INSTANT      = 1 << 5
F_SORCERY      = 1 << 6
F_WIPE_DESTROY = 1 << 13
F_WIPE_BYPASS  = 1 << 14
F_COUNTERSPELL = 1 << 15
F_SPOT_REMOVAL = 1 << 16
F_RAMP         = 1 << 18
F_TUTOR        = 1 << 19
F_STAX_CMD     = 1 << 21
F_STAX_SEARCH  = 1 << 22
F_STAX_ACT     = 1 << 24
F_STAX_CAST    = 1 << 25
F_TAPPED_LAND  = 1 << 27

DOOM = "Doctor Doom, Unrivaled"
MARVIN = "Marvin, Murderous Mimic"
CAULDRON = "Agatha's Soul Cauldron"

EMPTY_INSTANTS = frozenset({"Demonic Consultation", "Tainted Pact"})

TO_HAND_TUTORS = frozenset({
    "Beseech the Mirror", "Beseech the Queen", "Demonic Bargain",
    "Grim Tutor", "Diabolic Tutor", "Splinter's Technique",
    "Mastermind's Acquisition", "Wishclaw Talisman", "Praetor's Grasp",
})

TOP_TUTORS = frozenset({
    "Vampiric Tutor", "Cruel Tutor",
})

TUTORS = TO_HAND_TUTORS | TOP_TUTORS | frozenset({"Insatiable Avarice"})

BOSEIJU_GENERIC_SPELLS: dict[str, int] = {
    "Tainted Pact": 1,
    "Goryo's Vengeance": 1,
    "Demonic Bargain": 2,
    "Grim Tutor": 2,
    "Praetor's Grasp": 2,
    "Diabolic Tutor": 2,
    "Splinter's Technique": 1,
    "Cruel Tutor": 2,
    "Mastermind's Acquisition": 2,
    "Beseech the Mirror": 3,
    "Insatiable Avarice": 1,
    "Zuko's Exile": 0,
    "Introduction to Annihilation": 0,
}

REMOVAL = frozenset({
    "Deadly Rollick", "Snuff Out", "Bitter Triumph", "Dismember",
    "Infernal Grasp", "Feed the Swarm", "Withering Torment",
    "Baleful Mastery", "Fell the Profane", "Zuko's Exile",
    "Introduction to Annihilation",
})

DISCARD_SPELLS = frozenset({"Thoughtseize", "Inquisition of Kozilek", "Duress"})

HASTE_EQUIP = frozenset({"Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots"})
HASTE_PERMS = frozenset({
    "Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots",
    MARVIN, "Thousand-Year Elixir",
})

ROCKS = frozenset({
    "Sol Ring", "Jet Medallion", "The Soul Stone", "Arcane Signet", "Fellwar Stone",
    "Mind Stone", "Liquimetal Torque", "Prismatic Lens",
    "Everflowing Chalice", "Leaden Myr", "Ornithopter of Paradise",
})

FETCHLANDS = frozenset({"Polluted Delta", "Bloodstained Mire"})

BOLT_MDFCS = frozenset({
    "Fell the Profane", "Fell Mire",
    "Boggart Trawler", "Boggart Bog",
    "Agadeem's Awakening", "Agadeem, the Undercrypt",
})

NEEDLE_LOCKS = frozenset({
    "Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Phyrexian Revoker",
})

GLOBAL_ACT_LOCKS = frozenset({
    "Linvala, Keeper of Silence", "Cursed Totem", "Damping Matrix",
    "Clarion Conqueror", "Humility",
})

HARD_DOOM_LOCKS = NEEDLE_LOCKS | GLOBAL_ACT_LOCKS

NEUTRALIZING_AURAS = frozenset({
    "Kenrith's Transformation", "Lignify", "Song of the Dryads",
    "Imprisoned in the Moon", "Darksteel Mutation", "Witness Protection",
    "Unable to Scream", "Amphibian Downpour", "Eaten by Piranhas",
    "Frogify", "Kasmina's Transmutation", "Ichthyomorphosis",
    "Oubliette", "Planar Disruption", "Observed Stasis",
})

LAND_TURNING_AURAS = frozenset({"Song of the Dryads", "Imprisoned in the Moon"})

DRAW_TRAP_LANDS = frozenset({"Mikokoro, Center of the Sea", "Geier Reach Sanitarium"})

_LAST_DOOM_TAP: tuple[int, str, int] = (-1, "", -1)
_LAST_SEEN_TURN: int = -1
_LAST_SEEN_BF_IDS: set[int] = set()
_OLDER_BF_IDS: set[int] = set()
_CAULDRON_DOOM_ID: int = -1
_LAST_SEARCH_PICKED: str = ""


def cname(card: dict | None) -> str:
    if not card:
        return ""
    return card.get("realName") or card.get("name") or ""


def is_our_doom_tap_on_stack(view: dict, seat: int) -> bool:
    turn = int(view.get("turn", -2))
    step = view.get("step") or ""
    if _LAST_DOOM_TAP[0] == turn and _LAST_DOOM_TAP[1] == step:
        for it in view.get("stack") or ():
            src = it.get("source") or {}
            if (
                it.get("controller") == seat
                and not it.get("isSpell")
                and src.get("id") == _LAST_DOOM_TAP[2]
            ):
                return True
    return False


def cinfo(name: str) -> tuple[int, int]:
    entry = CATALOG.get(name)
    if entry is None:
        return (3, 0)
    return (entry[0], entry[1])


def get_counter(card: dict, needle: str) -> int:
    total = 0
    target = needle.lower()
    for entry in card.get("counters") or ():
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            k, v = entry[0], entry[1]
            ks = json.dumps(k, ensure_ascii=False).lower() if isinstance(k, dict) else str(k).lower()
            if target in ks:
                try:
                    total += int(v)
                except (TypeError, ValueError):
                    pass
    return total


def is_land_name(name: str) -> bool:
    return bool(cinfo(name)[1] & F_LAND)


def is_creature(card: dict, land_turned_ids: set[int] | None = None) -> bool:
    if land_turned_ids and card.get("id") in land_turned_ids:
        return False
    if cinfo(cname(card))[1] & F_CREATURE:
        return True
    return card.get("power") is not None and card.get("toughness") is not None


def get_aura_maps(bf: list[dict]) -> tuple[set[int], set[int], dict[int, list[dict]]]:
    """Return (neutralized_ids, land_turned_ids, auras_by_target_id)."""
    neutralized: set[int] = set()
    land_turned: set[int] = set()
    by_target: dict[int, list[dict]] = {}
    for c in bf:
        att = c.get("attachedTo")
        if att is None:
            continue
        nm = cname(c)
        if nm in NEUTRALIZING_AURAS:
            neutralized.add(att)
            by_target.setdefault(att, []).append(c)
            if nm in LAND_TURNING_AURAS:
                land_turned.add(att)
    return neutralized, land_turned, by_target


def has_bad_sacrifice(
    act: dict,
    cmap: dict[int, dict],
    neutralized_ids: set[int],
    flail_carrier_ids: set[int] | None = None,
) -> bool:
    """Block actions that auto-sacrifice healthy win permanents or Conqueror's Flail carrier."""
    sacs = (act.get("choices") or {}).get("sacrifice") or []
    src_id = act.get("source")
    for sid in sacs:
        if flail_carrier_ids and sid in flail_carrier_ids:
            return True
        sc = cmap.get(sid, {})
        sn = cname(sc)
        if sn == DOOM and sid not in neutralized_ids:
            return True
        if sn in (MARVIN, "Divining Witch") and sid not in neutralized_ids:
            return True
        if sn in ("Conqueror's Flail", "Defense Grid", "Sol Ring"):
            return True
        if sn == "Mirror of Fate" and src_id != sid:
            return True
    return False


def estimate_seat_open_mana(bf: list[dict], seat_id: int, seat_obj: dict) -> int:
    total = sum(int(x) for x in (seat_obj.get("manaPool") or ()))
    for c in bf:
        if c.get("controller") != seat_id or c.get("tapped"):
            continue
        nm = cname(c)
        _, fl = cinfo(nm)
        if (fl & F_LAND) or nm in BOLT_MDFCS:
            if nm in ("Untaidake, the Cloud Keeper",):
                continue
            total += 2 if nm in ("City of Traitors", "Ancient Tomb", "Peat Bog", "Ebon Stronghold") else 1
        elif (fl & F_RAMP) or nm in ROCKS or nm in ("Lotus Petal", "Blood Pet", "Charcoal Diamond", "Coldsteel Heart", "Star Compass", "Fractured Powerstone"):
            if nm == "Jet Medallion":
                continue
            total += 2 if nm == "Sol Ring" else 1
    return total


def find_enemy_active_draw_traps(view: dict, seat: int, neutralized_ids: set[int]) -> list[dict]:
    """Return enemy permanents that can currently force us to draw at instant speed."""
    bf = view.get("battlefield") or []
    seats_by_id = {s["id"]: s for s in (view.get("seats") or [])}
    cursed_totem_out = any(cname(c) in ("Cursed Totem", "Damping Matrix", "Linvala, Keeper of Silence") for c in bf)
    damping_out = any(cname(c) == "Damping Matrix" for c in bf)
    traps: list[dict] = []
    for opp_id, s_obj in seats_by_id.items():
        if opp_id == seat or s_obj.get("lost"):
            continue
        open_m = estimate_seat_open_mana(bf, opp_id, s_obj)
        for c in bf:
            if c.get("controller") != opp_id:
                continue
            nm = cname(c)
            if nm in DRAW_TRAP_LANDS and not c.get("tapped") and open_m >= 3:
                traps.append(c)
            elif nm == "Temple Bell" and not c.get("tapped") and not damping_out:
                traps.append(c)
            elif nm == "Manhole Cover" and not damping_out and open_m >= 2:
                traps.append(c)
            elif nm == "Loran of the Third Path" and not c.get("tapped") and not cursed_totem_out and c["id"] not in neutralized_ids:
                traps.append(c)
    return traps


def score_kill_target(
    card: dict,
    doom_in_cmd: bool,
    my_raw_doom_ids: set[int],
    neutralized_ids: set[int],
) -> float:
    nm = cname(card)
    cid = card.get("id", -1)
    cmc, fl = cinfo(nm)
    # Highest priority in the game: an Aura neutralizing OUR Doctor Doom!
    if nm in NEUTRALIZING_AURAS and card.get("attachedTo") in my_raw_doom_ids:
        return 225.0
    if fl & F_LAND:
        return 0.0
    # Never waste spot removal freeing an ENEMY creature that is already neutralized by an Aura!
    if cid in neutralized_ids:
        return 5.0
    if nm in ("Linvala, Keeper of Silence", "Phyrexian Revoker", "Cursed Totem", "Pithing Needle", "Sorcerous Spyglass", "Disruptor Flute", "Damping Matrix", "Humility", "Clarion Conqueror"):
        return 200.0
    if nm == "Drannith Magistrate" and doom_in_cmd:
        return 198.0
    if nm in (DOOM, MARVIN):
        return 190.0
    if nm in ("Divining Witch", "Opposition Agent", "Sanctum Prelate", "Loran of the Third Path", "Ranger-Captain of Eos", "Aven Mindcensor"):
        return 168.0
    if nm in ("Grand Abolisher", "Myrel, Shield of Argive", "Voice of Victory", "Defense Grid"):
        return 145.0
    if nm in ("Winota, Joiner of Forces", "Voja, Jaws of the Conclave", "Chulane, Teller of Tales", "Kinnan, Bonder Prodigy", "Consecrated Sphinx", "The One Ring", "Craterhoof Behemoth"):
        return 138.0
    if nm in ("Aesi, Tyrant of Gyre Strait", "Rhystic Study", "Tatyova, Benthic Druid", "Scute Swarm"):
        return 122.0
    if is_creature(card):
        return 25.0 + float(card.get("power") or 0) * 4.0 + float(cmc) * 2.0
    return 20.0 + float(cmc) * 2.0


def decide_mulligan(p: sdk.Prompt) -> dict:
    d = p.decision
    hand_ids = list(d["hand"])
    bottom_n = int(d.get("bottom", 0))
    taken = int(d.get("taken", 0))
    if bottom_n >= len(hand_ids) or taken >= 4:
        return sdk.mulligan(True, hand_ids[:bottom_n])

    cmap = sdk.card_map(p.view)
    names = [cname(cmap.get(cid)) for cid in hand_ids]
    lands = [n for n in names if is_land_name(n) or n in BOLT_MDFCS]
    fast_mana = [
        n for n in names
        if n in (
            "Sol Ring", "Dark Ritual", "Cabal Ritual", "Lotus Petal",
            "Jet Medallion", "The Soul Stone", "Blood Pet", "Arcane Signet",
            "Fellwar Stone", "Mind Stone", "Liquimetal Torque", "Prismatic Lens",
            "Leaden Myr", "Ornithopter of Paradise",
        )
    ]
    win_or_tutor = [
        n for n in names
        if n in EMPTY_INSTANTS or n in TUTORS or n in ("Divining Witch", "Mirror of Fate", "Shred Memory")
    ]

    keep = False
    if bottom_n == 0 and taken == 0:
        if 2 <= len(lands) <= 4 and len(win_or_tutor) >= 1 and (len(fast_mana) >= 1 or len(lands) >= 3):
            keep = True
        elif 2 <= len(lands) <= 3 and len(fast_mana) >= 2:
            keep = True
    elif taken == 1:
        if 2 <= len(lands) <= 4 and (len(win_or_tutor) >= 1 or len(fast_mana) >= 1):
            keep = True
    elif taken == 2:
        keep = 2 <= len(lands) <= 5
    else:
        keep = len(lands) >= 1

    if not keep:
        return sdk.mulligan(False)
    if bottom_n == 0:
        return sdk.mulligan(True, [])

    scored = []
    l_seen = 0
    for cid, nm in zip(hand_ids, names):
        cmc, fl = cinfo(nm)
        if (fl & F_LAND) or nm in BOLT_MDFCS:
            l_seen += 1
            if nm in ("Cavern of Souls", "Hall of the Bandit Lord", "Urza's Saga", "Urborg, Tomb of Yawgmoth", "Boseiju, Who Shelters All", "Starting Town", "Command Tower"):
                sc = 112.0 - l_seen * 2.0 if l_seen <= 3 else 18.0
            elif nm == "Strip Mine":
                sc = 104.0 - l_seen * 3.0 if l_seen <= 3 else 22.0
            else:
                sc = 100.0 - l_seen * 4.0 if l_seen <= 3 else 12.0 - l_seen
        elif nm == "Tainted Pact":
            sc = 125.0
        elif nm == "Demonic Consultation":
            sc = 124.0
        elif nm in ("Sol Ring", "Dark Ritual", "Lotus Petal", "Vampiric Tutor", "Beseech the Mirror"):
            sc = 118.0 - cmc
        elif nm in (MARVIN, "Lightning Greaves", "Lavaspur Boots", "Swiftfoot Boots", "Jet Medallion", "The Soul Stone", CAULDRON, "Conqueror's Flail"):
            sc = 107.0 - cmc
        elif nm in TUTORS or nm in ("Divining Witch", "Cabal Ritual"):
            sc = 99.0 - cmc * 2.0
        elif nm in ("Force of Despair", "Deadly Rollick", "Soul Shatter", "Withering Boon", "Infernal Grasp", "Dismember", "Bitter Triumph", "Goryo's Vengeance", "Duress", "Thoughtseize"):
            sc = 92.0 - cmc * 2.0
        elif nm in ROCKS:
            sc = 94.0 - cmc * 2.0
        else:
            sc = 62.0 - cmc * 4.0
        scored.append((sc, cid))
    scored.sort(key=lambda x: x[0])
    return sdk.mulligan(True, [cid for _, cid in scored[:bottom_n]])


def count_other_untapped_mana(
    my_bf: list[dict],
    exclude_ids: set[int],
    *,
    for_legendary: bool = False,
    land_turned_ids: set[int] | None = None,
) -> tuple[int, int]:
    """Return (total_untapped_sources, black_capable_sources) excluding win-tapping permanents."""
    total = 0
    black = 0
    has_urborg = any(cname(c) == "Urborg, Tomb of Yawgmoth" for c in my_bf)
    for c in my_bf:
        cid = c.get("id")
        if cid in exclude_ids or c.get("tapped"):
            continue
        if land_turned_ids and cid in land_turned_ids:
            total += 1
            if has_urborg:
                black += 1
            continue
        nm = cname(c)
        if is_land_name(nm) or nm in BOLT_MDFCS:
            if nm == "Command Beacon":
                continue
            if nm == "Untaidake, the Cloud Keeper":
                if for_legendary:
                    total += 2
                continue
            total += 2 if nm in ("City of Traitors", "Crystal Vein", "Peat Bog", "Ebon Stronghold") else 1
            if has_urborg or nm not in (
                "City of Traitors", "Crystal Vein", "Urza's Saga", "Mikokoro, Center of the Sea",
                "Geier Reach Sanitarium", "Blast Zone", "Strip Mine", "Plaza of Heroes",
                "Cavern of Souls", "Hall of the Bandit Lord", "Boseiju, Who Shelters All",
                "Phyrexian Tower",
            ):
                black += 2 if nm in ("Peat Bog", "Ebon Stronghold") else 1
            elif for_legendary and nm in ("Plaza of Heroes", "Cavern of Souls"):
                black += 1
        elif nm in ROCKS or nm in ("Lotus Petal", "Blood Pet"):
            if nm == "Jet Medallion":
                continue
            total += 2 if nm == "Sol Ring" else 1
            if nm in ("The Soul Stone", "Arcane Signet", "Fellwar Stone", "Lotus Petal", "Blood Pet", "Leaden Myr", "Ornithopter of Paradise"):
                black += 1
    return total, black


def get_win_tap_actions(
    activates: list[dict],
    my_bf: list[dict],
    cmap: dict[int, dict],
    neutralized_ids: set[int],
    land_turned_ids: set[int],
) -> list[dict]:
    """Return legal activations of Doctor Doom's {T} win ability across Doom, Marvin, and Cauldron creatures."""
    my_active_doom = [c for c in my_bf if cname(c) == DOOM and c["id"] not in neutralized_ids]
    cauldron_active = any(cname(c) == CAULDRON and c["id"] == _CAULDRON_DOOM_ID for c in my_bf)
    direct: list[dict] = []
    marvin: list[dict] = []
    cauldron_acts: list[dict] = []
    for act in activates:
        src_id = act.get("source")
        if src_id in neutralized_ids or has_bad_sacrifice(act, cmap, neutralized_ids):
            continue
        src = cmap.get(src_id, {})
        sn = cname(src)
        choices = act.get("choices") or {}
        if choices.get("discard") or sdk.action_targets(act):
            continue
        if sn == DOOM:
            direct.append(act)
        elif sn == MARVIN and my_active_doom:
            marvin.append(act)
        elif cauldron_active and is_creature(src, land_turned_ids) and sn != "Divining Witch" and get_counter(src, "p1p1") > 0:
            cauldron_acts.append(act)
    return direct + marvin + cauldron_acts


def compute_toxic_deluge_x(
    view: dict,
    seat: int,
    my_life: int,
    neutralized_ids: set[int],
    land_turned_ids: set[int],
) -> int:
    """Return optimal X for Toxic Deluge, or 0 if casting is unfavorable."""
    max_x = min(8, my_life - 5)
    if max_x < 1:
        return 0
    bf = view.get("battlefield") or []
    my_bf = [c for c in bf if c.get("controller") == seat]
    enemy_bf = [c for c in bf if c.get("controller") != seat]
    my_active_dooms = [c for c in my_bf if cname(c) == DOOM and c["id"] not in neutralized_ids]
    if my_active_dooms:
        d_rem = max(0, int(my_active_dooms[0].get("toughness") or 4) - int(my_active_dooms[0].get("damage") or 0))
        max_x = min(max_x, d_rem - 1)
        if max_x < 1:
            return 0

    best_x = 0
    best_val = 115.0
    for x in range(1, max_x + 1):
        val = -float(x) * 4.0
        for c in enemy_bf:
            if not is_creature(c, land_turned_ids):
                continue
            rem_t = max(1, int(c.get("toughness") or 1) - int(c.get("damage") or 0))
            if rem_t <= x:
                nm = cname(c)
                if c["id"] in neutralized_ids:
                    val += 5.0
                elif nm in ("Drannith Magistrate", "Linvala, Keeper of Silence", "Phyrexian Revoker", "Opposition Agent", "Loran of the Third Path", "Grand Abolisher"):
                    val += 155.0
                elif nm in (DOOM, MARVIN):
                    val += 145.0
                elif nm in ("Aesi, Tyrant of Gyre Strait", "Consecrated Sphinx", "Craterhoof Behemoth"):
                    val += 105.0
                elif nm in ("Tatyova, Benthic Druid", "Scute Swarm", "Azusa, Lost but Seeking", "Lotus Cobra", "Tireless Tracker", "Tireless Provisioner", "Toski, Bearer of Secrets", "Divining Witch"):
                    val += 55.0
                else:
                    val += 16.0 + float(max(0, int(c.get("power") or 0))) * 4.5
        for c in my_bf:
            if not is_creature(c, land_turned_ids):
                continue
            rem_t = max(1, int(c.get("toughness") or 1) - int(c.get("damage") or 0))
            if rem_t <= x:
                nm = cname(c)
                if c["id"] in neutralized_ids:
                    val += 25.0
                elif nm in ("Divining Witch", MARVIN):
                    val -= 95.0
                else:
                    val -= 25.0
        if val > best_val:
            best_val = val
            best_x = x
    return best_x


def score_soul_shatter(
    view: dict,
    seat: int,
    doom_in_cmd: bool,
    my_raw_doom_ids: set[int],
    neutralized_ids: set[int],
    land_turned_ids: set[int],
) -> float:
    """Compute guaranteed minimum kill value across all opponents' highest-MV creatures/PWs."""
    bf = view.get("battlefield") or []
    total = 0.0
    for s in view.get("seats") or ():
        oid = s["id"]
        if oid == seat or s.get("lost"):
            continue
        cands = [
            c for c in bf
            if c.get("controller") == oid
            and (is_creature(c, land_turned_ids) or bool(cinfo(cname(c))[1] & F_PLANESWALKER))
        ]
        if not cands:
            continue
        max_mv = max(cinfo(cname(c))[0] for c in cands)
        top_cands = [c for c in cands if cinfo(cname(c))[0] == max_mv]
        worst_victim = min(score_kill_target(c, doom_in_cmd, my_raw_doom_ids, neutralized_ids) for c in top_cands)
        total += worst_victim
    return total


def decide_priority(p: sdk.Prompt) -> dict:
    global _LAST_DOOM_TAP, _LAST_SEEN_TURN, _LAST_SEEN_BF_IDS, _OLDER_BF_IDS, _CAULDRON_DOOM_ID
    cmap = sdk.card_map(p.view)
    bf = p.view.get("battlefield") or []
    cur_turn = int(p.view.get("turn", 0))
    if cur_turn != _LAST_SEEN_TURN:
        if _LAST_SEEN_TURN != -1 and cur_turn > _LAST_SEEN_TURN:
            _OLDER_BF_IDS = set(_LAST_SEEN_BF_IDS)
        else:
            _OLDER_BF_IDS = set()
            _LAST_DOOM_TAP = (-1, "", -1)
            _CAULDRON_DOOM_ID = -1
        _LAST_SEEN_TURN = cur_turn
    _LAST_SEEN_BF_IDS = {c["id"] for c in bf}

    neutralized_ids, land_turned_ids, _ = get_aura_maps(bf)

    my_bf = [c for c in bf if c.get("controller") == p.seat]
    enemy_bf = [c for c in bf if c.get("controller") != p.seat]
    stack = p.view.get("stack") or []
    active_seat = p.view.get("active")
    is_my_turn = active_seat == p.seat
    step = p.view.get("step") or ""
    in_main = is_my_turn and step in ("main1", "main2")
    my_life = int(p.me.get("life", 40))
    lib_cnt = int(p.me.get("libraryCount", 90))

    raw_spells = p.actions("cast")
    raw_activates = p.actions("activate")
    mana_acts = p.actions("activateMana")
    seats_by_id = {s["id"]: s for s in (p.view.get("seats") or [])}

    flail_carrier_ids = {
        c.get("attachedTo")
        for c in my_bf
        if cname(c) == "Conqueror's Flail" and c.get("attachedTo") is not None
    }

    # Filter out any auto-tapper cast/activate options that sacrifice healthy vital permanents or Flail carrier!
    spells = [a for a in raw_spells if not has_bad_sacrifice(a, cmap, neutralized_ids, flail_carrier_ids)]
    activates = [a for a in raw_activates if not has_bad_sacrifice(a, cmap, neutralized_ids, flail_carrier_ids)]

    by_name: dict[str, list[dict]] = {}
    for act in spells:
        by_name.setdefault(cname(cmap.get(act["card"])), []).append(act)

    # Prefer cast options with 0 sacrifices (unless sacrificing neutralized Doom or Bargain fodder)
    for nm_k, act_list in by_name.items():
        if len(act_list) > 1 and nm_k != "Beseech the Mirror":
            act_list.sort(
                key=lambda a: (
                    -1 if any(sid in neutralized_ids for sid in ((a.get("choices") or {}).get("sacrifice") or ())) else len((a.get("choices") or {}).get("sacrifice") or ())
                )
            )

    my_raw_doom_bf = [c for c in my_bf if cname(c) == DOOM]
    my_raw_doom_ids = {c["id"] for c in my_raw_doom_bf}
    my_doom_bf = [c for c in my_raw_doom_bf if c["id"] not in neutralized_ids]
    my_doom_ids = {c["id"] for c in my_doom_bf}
    my_vital_ids = {c["id"] for c in my_bf if cname(c) in (DOOM, MARVIN) and c["id"] not in neutralized_ids}
    doom_in_cmd = any(cname(c) == DOOM for c in (p.me.get("command") or []))
    pool_vals = [int(x) for x in (p.me.get("manaPool") or [0, 0, 0, 0, 0, 0])]
    pool_sum = sum(pool_vals)
    pool_b = pool_vals[2] if len(pool_vals) >= 3 else 0

    win_tap_acts = get_win_tap_actions(activates, my_bf, cmap, neutralized_ids, land_turned_ids)
    enemy_draw_traps = find_enemy_active_draw_traps(p.view, p.seat, neutralized_ids)

    # =========================================================================
    # 1. STACK INTERACTION: COMBO EXECUTION + ANTI-TRAP COUNTER-TAP + MIRROR SNIPE
    # =========================================================================
    my_doom_on_stack = is_our_doom_tap_on_stack(p.view, p.seat)
    my_emptier_on_stack = any(
        it.get("controller") == p.seat and cname(it.get("source")) in ("Demonic Consultation", "Tainted Pact", "Divining Witch", "Mirror of Fate")
        for it in stack
    )
    my_draw_snipe_on_stack = any(
        it.get("controller") == p.seat and cname(it.get("source")) in ("Mikokoro, Center of the Sea", "Geier Reach Sanitarium")
        for it in stack
    )

    # Universal 0-library opponent deck-out kill (works whether stack is empty or non-empty!)
    any_enemy_zero_lib = any(
        sid != p.seat and not s_obj.get("lost") and int(s_obj.get("libraryCount", 99)) == 0
        for sid, s_obj in seats_by_id.items()
    )
    if any_enemy_zero_lib and not my_draw_snipe_on_stack and lib_cnt >= 2:
        for act in activates:
            if cname(cmap.get(act["source"])) in DRAW_TRAP_LANDS:
                return act

    # COUNTER-TRAP ON STACK: If our library is <= 1 and an enemy responds on top of our Doom {T}
    # (e.g. Geier Reach Sanitarium / Mikokoro / removal), tap our 2nd Doom/Marvin/Cauldron source NOW to win on top!
    if stack and stack[-1].get("controller") != p.seat and lib_cnt <= 1:
        if win_tap_acts:
            _LAST_DOOM_TAP = (cur_turn, step, int(win_tap_acts[0]["source"]))
            return win_tap_acts[0]
        tapped_vitals_now = {c["id"] for c in my_bf if cname(c) in (DOOM, MARVIN) and c["id"] not in neutralized_ids and c.get("tapped")}
        if tapped_vitals_now and my_doom_bf:
            for act in activates:
                if cname(cmap.get(act["source"])) == "Thousand-Year Elixir":
                    if any(t.get("object") in tapped_vitals_now for t in sdk.action_targets(act)):
                        return act

    # STEP B of our combo: Our Doom/Marvin/Cauldron {T} is ALREADY on stack -> empty library NOW!
    # Note: If lib_cnt == 1, Doctor Doom {T} ALREADY draws that 1 card and wins without casting anything!
    if my_doom_on_stack and not my_emptier_on_stack and lib_cnt > 1:
        # When an enemy draw-trap is active, ALWAYS prefer Tainted Pact (which stops at 1 card, immune to 1 trap!)
        prefer_pact = bool(enemy_draw_traps) or pool_sum > 0
        if "Tainted Pact" in by_name and my_life > 5 and pool_sum == 0:
            for ma in mana_acts:
                if cname(cmap.get(ma["source"])) == "Boseiju, Who Shelters All":
                    _, rem_blk = count_other_untapped_mana(my_bf, {int(ma["source"])}, land_turned_ids=land_turned_ids)
                    if rem_blk >= 1:
                        return ma
        if prefer_pact and "Tainted Pact" in by_name:
            return by_name["Tainted Pact"][0]
        if "Demonic Consultation" in by_name:
            return by_name["Demonic Consultation"][0]
        if "Tainted Pact" in by_name:
            return by_name["Tainted Pact"][0]
        for act in activates:
            if cname(cmap.get(act["source"])) in ("Mirror of Fate", "Divining Witch"):
                return act

    if stack:
        top = stack[-1]
        top_ctrl = top.get("controller")
        src = top.get("source") or {}
        sname = cname(src)
        _, sfl = cinfo(sname)

        if top_ctrl != p.seat:
            # A2. EXILE ENEMY DOOM FROM GRAVEYARD IN RESPONSE TO REANIMATION!
            if sname in ("Reanimate", "Goryo's Vengeance", "Shallow Grave", "Animate Dead", "Necromancy"):
                for act in activates:
                    if cname(cmap.get(act["source"])) == CAULDRON:
                        for t in sdk.action_targets(act):
                            tc = cmap.get(t.get("object"), {})
                            if tc.get("owner") != p.seat and cname(tc) in (DOOM, "Divining Witch"):
                                if cname(tc) == DOOM:
                                    _CAULDRON_DOOM_ID = int(act["source"])
                                return act

            # A3. Snipe enemy Doctor Doom with Soul Shatter / instant removal in response to Lightning Greaves / Swiftfoot Boots equip!
            if not top.get("isSpell") and sname in HASTE_EQUIP:
                eq_targets_enemy_doom = any(
                    isinstance(t, dict) and cname(cmap.get(t.get("object"))) == DOOM and cmap.get(t.get("object"), {}).get("controller") != p.seat
                    for grp in (top.get("targets") or [])
                    for t in (grp if isinstance(grp, list) else [grp])
                )
                if eq_targets_enemy_doom:
                    for rnm in ("Deadly Rollick", "Infernal Grasp", "Dismember", "Bitter Triumph", "Baleful Mastery", "Fell the Profane", "Soul Shatter"):
                        for act in by_name.get(rnm, ()):
                            if rnm == "Soul Shatter":
                                return act
                            if any(cname(cmap.get(t.get("object"))) == DOOM and cmap.get(t.get("object"), {}).get("controller") != p.seat for t in sdk.action_targets(act)):
                                return act

            # B. Counter enemy Doctor Doom or lethal hatebears on the stack with Withering Boon!
            if top.get("isSpell") and "Withering Boon" in by_name and my_life > 5:
                if sname in (
                    DOOM, MARVIN, "Drannith Magistrate", "Linvala, Keeper of Silence",
                    "Phyrexian Revoker", "Opposition Agent", "Loran of the Third Path",
                    "Sanctum Prelate", "Aven Interrupter", "Winota, Joiner of Forces",
                    "Consecrated Sphinx", "Craterhoof Behemoth",
                ):
                    for act in by_name["Withering Boon"]:
                        targs = sdk.action_targets(act)
                        if not targs or any(t.get("object") == src.get("id") for t in targs):
                            return act

            # C. Protect our Doctor Doom / Marvin or our combo spell from removal / Auras / countermagic!
            my_stack_ids = {(it.get("source") or {}).get("id") for it in stack[:-1] if it.get("controller") == p.seat}
            targets_my_vital = False
            targets_my_doom = False
            targets_my_spell = False
            for grp in top.get("targets") or []:
                for t in (grp if isinstance(grp, list) else [grp]):
                    if isinstance(t, dict):
                        if t.get("object") in my_doom_ids:
                            targets_my_doom = True
                            targets_my_vital = True
                        elif t.get("object") in my_vital_ids:
                            targets_my_vital = True
                        elif t.get("object") in my_stack_ids:
                            targets_my_spell = True

            if targets_my_vital or targets_my_spell:
                if "Imp's Mischief" in by_name and my_life > 6:
                    for act in by_name["Imp's Mischief"]:
                        targs = sdk.action_targets(act)
                        if not any(t.get("object") in my_vital_ids or t.get("player") == p.seat for t in targs):
                            return act
                if targets_my_doom:
                    for act in activates:
                        if cname(cmap.get(act["source"])) == "Plaza of Heroes":
                            targs = sdk.action_targets(act)
                            if not targs or any(t.get("object") in my_doom_ids for t in targs):
                                return act

            # D. Wipe protection for Doctor Doom
            if my_doom_ids and (sfl & F_WIPE_DESTROY):
                for act in activates:
                    if cname(cmap.get(act["source"])) == "Plaza of Heroes":
                        return act

        # Never fire proactive spells or duplicate removal onto a non-empty stack!
        return {"kind": "pass"}

    # =========================================================================
    # 2. ENEMY-TURN FREE FORCE OF DESPAIR, SOUL SHATTER & CAULDRON GRAVEYARD SNIPE
    # =========================================================================
    if not is_my_turn and "Force of Despair" in by_name:
        my_vital_entered = any(cname(c) in (DOOM, MARVIN) and c["id"] not in _OLDER_BF_IDS for c in my_bf)
        entered_enemy = [c for c in enemy_bf if is_creature(c, land_turned_ids) and c["id"] not in _OLDER_BF_IDS and c["id"] not in neutralized_ids]
        if not my_vital_entered and entered_enemy:
            high_val = any(score_kill_target(c, doom_in_cmd, my_raw_doom_ids, neutralized_ids) >= 135.0 for c in entered_enemy)
            wide_swarm = len(entered_enemy) >= 4 or sum(max(0, int(c.get("power") or 0)) for c in entered_enemy) >= 10
            if high_val or wide_swarm:
                hand_win_ids = {c["id"] for c in (p.me.get("hand") or []) if cname(c) in EMPTY_INSTANTS}
                for act in by_name["Force of Despair"]:
                    ch_txt = json.dumps(act.get("choices") or {}, ensure_ascii=False)
                    if not any(str(wid) in ch_txt for wid in hand_win_ids):
                        return act

    # Instant-speed Agatha's Soul Cauldron snipe on enemy Doctor Doom / Divining Witch in graveyard!
    for act in activates:
        if cname(cmap.get(act["source"])) == CAULDRON:
            for t in sdk.action_targets(act):
                tc = cmap.get(t.get("object"), {})
                tn = cname(tc)
                if tc.get("owner") != p.seat and tn in (DOOM, "Divining Witch"):
                    if tn == DOOM:
                        _CAULDRON_DOOM_ID = int(act["source"])
                    return act

    # Upkeep Gate to Phyrexia artifact destruction (works through Cursed Totem & Damping Matrix!)
    enemy_active_dooms = [c for c in enemy_bf if cname(c) == DOOM and c["id"] not in neutralized_ids]
    hand_cards = p.me.get("hand") or []
    hand_names = {cname(c) for c in hand_cards}
    has_win_or_tutor_hand = bool(hand_names & (EMPTY_INSTANTS | TUTORS | {"Divining Witch", "Mirror of Fate", "Shred Memory"}))

    if is_my_turn and step == "upkeep":
        for act in activates:
            if cname(cmap.get(act["source"])) == "Gate to Phyrexia":
                targs = sdk.action_targets(act)
                for t in targs:
                    tc = cmap.get(t.get("object"), {})
                    tn = cname(tc)
                    if tc.get("controller") == p.seat:
                        continue
                    # Destroy symmetric lock if we have/can deploy Doom, OR no enemy has active Doom!
                    if tn in HARD_DOOM_LOCKS and (my_doom_bf or doom_in_cmd or DOOM in hand_names or not enemy_active_dooms):
                        return act
                    if tn in ("The One Ring", "Mirror of Fate", "Lightning Greaves", "Swiftfoot Boots", "Wishclaw Talisman", "Sol Ring"):
                        return act

    # =========================================================================
    # 3. STEP A OF OUR COMBO: CLEAR DRAW TRAPS -> STRIP COUNTERMAGIC -> TAP DOOM!
    # =========================================================================
    tap_src_id = {int(win_tap_acts[0]["source"])} if win_tap_acts else set()
    tot_mana, blk_mana = count_other_untapped_mana(my_bf, tap_src_id, land_turned_ids=land_turned_ids)
    eff_tot = tot_mana + pool_sum
    eff_blk = blk_mana + pool_b

    has_two_taps = len(win_tap_acts) >= 2 or (
        len(win_tap_acts) == 1
        and any(not c.get("tapped") and cname(c) == "Thousand-Year Elixir" for c in my_bf)
        and eff_tot >= 3
    )

    if win_tap_acts:
        can_consult_raw = ("Demonic Consultation" in by_name and eff_blk >= 1 and eff_tot >= 1)
        can_pact = ("Tainted Pact" in by_name and eff_blk >= 1 and eff_tot >= 2)
        can_mirror = any(cname(cmap.get(a["source"])) == "Mirror of Fate" for a in activates)
        can_witch_raw = any(cname(cmap.get(a["source"])) == "Divining Witch" for a in activates)

        # If an enemy active draw-trap threatens our 0-card Consultation / Witch line, destroy it FIRST!
        if enemy_draw_traps and (can_consult_raw or can_witch_raw or can_pact or can_mirror or lib_cnt <= 1):
            trap_land_ids = {c["id"] for c in enemy_draw_traps if cname(c) in DRAW_TRAP_LANDS}
            if trap_land_ids:
                for act in activates:
                    if cname(cmap.get(act["source"])) == "Strip Mine":
                        if any(t.get("object") in trap_land_ids for t in sdk.action_targets(act)):
                            sm_tot, sm_blk = count_other_untapped_mana(
                                my_bf, tap_src_id | {int(act["source"])}, land_turned_ids=land_turned_ids
                            )
                            if lib_cnt <= 1 or can_mirror or (can_consult_raw and sm_blk >= 1) or (can_pact and sm_blk >= 1 and sm_tot >= 2):
                                return act
            lorans = {c["id"] for c in enemy_draw_traps if cname(c) == "Loran of the Third Path"}
            if lorans:
                for rnm in ("Deadly Rollick", "Snuff Out", "Infernal Grasp", "Dismember", "Bitter Triumph"):
                    for act in by_name.get(rnm, ()):
                        if any(t.get("object") in lorans for t in sdk.action_targets(act)):
                            rcmc, _ = cinfo(rnm)
                            cost_est = 0 if rnm in ("Deadly Rollick", "Snuff Out") else rcmc
                            if eff_tot >= cost_est + 1:
                                return act

        # Before firing combo on our main phase without Conqueror's Flail/Defense Grid,
        # strip open-mana opponent countermagic with 1-mana Duress / Thoughtseize / Inquisition if we have spare {B}!
        flail_active = any(cname(c) == "Conqueror's Flail" and c.get("attachedTo") is not None for c in my_bf)
        grid_active = any(cname(c) == "Defense Grid" for c in bf)
        if in_main and not flail_active and not grid_active and (can_consult_raw or can_pact):
            need_after = 1 if can_consult_raw and not enemy_draw_traps else (2 if can_pact else 99)
            if eff_blk >= 1 + 1 and eff_tot >= 1 + need_after:
                blue_open_opps = [
                    sid for sid, s_obj in seats_by_id.items()
                    if sid != p.seat and not s_obj.get("lost") and int(s_obj.get("handCount", 0)) >= 1
                    and estimate_seat_open_mana(bf, sid, s_obj) >= 1
                    and any(cname(c) in ("Island", "Breeding Pool", "Botanical Sanctum", "Hinterland Harbor", "Rejuvenating Springs", "Yavimaya Coast", "Otawara, Soaring City", "Command Tower") for c in enemy_bf if c.get("controller") == sid)
                ]
                if blue_open_opps:
                    for dnm in ("Duress", "Thoughtseize", "Inquisition of Kozilek"):
                        for act in by_name.get(dnm, ()):
                            if any(t.get("player") in blue_open_opps for t in sdk.action_targets(act)):
                                if dnm != "Thoughtseize" or my_life > 5:
                                    return act

        # Tainted Pact stops at 1 card when len(enemy_draw_traps) == 1, making it SAFE against 1 draw-trap!
        pact_safe = can_pact and (len(enemy_draw_traps) <= 1 or has_two_taps)
        # 0-card Consultation / Witch is ONLY safe when no active draw-trap exists OR we have 2 Doom taps!
        zero_lib_safe = (not enemy_draw_traps) or has_two_taps
        my_exile_cards = [c for c in (p.me.get("exile") or ()) if not c.get("faceDown")]
        mirror_safe = can_mirror and (zero_lib_safe or (len(enemy_draw_traps) == 1 and len(my_exile_cards) >= 1))

        if lib_cnt == 1 and (len(enemy_draw_traps) == 0 or has_two_taps):
            _LAST_DOOM_TAP = (cur_turn, step, int(win_tap_acts[0]["source"]))
            return win_tap_acts[0]
        if lib_cnt == 0 or pact_safe or (can_consult_raw and zero_lib_safe) or mirror_safe or (can_witch_raw and zero_lib_safe):
            _LAST_DOOM_TAP = (cur_turn, step, int(win_tap_acts[0]["source"]))
            return win_tap_acts[0]

    # Untap Doctor Doom or Marvin with Thousand-Year Elixir if tapped AND win is ready!
    tapped_vitals = {c["id"] for c in my_bf if cname(c) in (DOOM, MARVIN) and c["id"] not in neutralized_ids and c.get("tapped")}
    if tapped_vitals and my_doom_bf:
        can_consult = ("Demonic Consultation" in by_name and eff_blk >= 1 and eff_tot >= 2 and not enemy_draw_traps)
        can_pact = ("Tainted Pact" in by_name and eff_blk >= 1 and eff_tot >= 3 and len(enemy_draw_traps) <= 1)
        if lib_cnt <= 1 or can_consult or can_pact:
            for act in activates:
                if cname(cmap.get(act["source"])) == "Thousand-Year Elixir":
                    if any(t.get("object") in tapped_vitals for t in sdk.action_targets(act)):
                        return act

    # Instant-speed Goryo's Vengeance combo kill when Doom is in our graveyard and win is ready!
    has_fast_emptier = (
        ("Demonic Consultation" in hand_names and eff_blk >= 2 and eff_tot >= 3 and not enemy_draw_traps)
        or ("Tainted Pact" in hand_names and eff_blk >= 2 and eff_tot >= 4 and len(enemy_draw_traps) <= 1)
        or any(not c.get("tapped") and cname(c) == "Mirror of Fate" for c in my_bf)
        or lib_cnt <= 1
    )
    if not my_raw_doom_bf and has_fast_emptier and not any(cname(c) in HARD_DOOM_LOCKS for c in enemy_bf):
        if "Goryo's Vengeance" in by_name:
            for act in by_name["Goryo's Vengeance"]:
                if any(cname(cmap.get(t.get("object"))) == DOOM for t in sdk.action_targets(act) if "object" in t):
                    return act

    # =========================================================================
    # 4. LAND DROPS, FETCHLANDS & FREEING FORESTED/MOONED DOOM WITH STRIP MINE
    # =========================================================================
    lands = p.actions("playLand")
    if lands:
        my_land_cnt = sum(1 for c in my_bf if is_land_name(cname(c)) or cname(c) in BOLT_MDFCS)
        swamp_cnt = 99 if any(cname(c) == "Urborg, Tomb of Yawgmoth" for c in bf) else sum(
            1 for c in my_bf if cname(c) in ("Swamp", "Snow-Covered Swamp", "Witch's Cottage")
        )

        def l_pri(act: dict) -> tuple[int, str]:
            nm = cname(cmap.get(act["card"]))
            if nm in ("Fell the Profane", "Fell Mire"):
                return (9, nm)
            if nm in ("Boggart Trawler", "Boggart Bog", "Agadeem's Awakening", "Agadeem, the Undercrypt"):
                return (5 if my_life > 12 else 8, nm)
            if nm == "Starting Town":
                # Enters untapped on our first 3 turns (cur_turn <= 12); play early!
                return (2 if cur_turn <= 12 else 7, nm)
            if nm == "Witch's Cottage":
                return (2 if (swamp_cnt >= 3 and any(cname(c) == DOOM for c in (p.me.get("graveyard") or ()))) else (4 if swamp_cnt >= 3 else 7), nm)
            if nm == "Hall of the Bandit Lord" and (doom_in_cmd or DOOM in hand_names) and my_life > 6:
                return (1, nm)
            if nm in ("Cavern of Souls", "Urborg, Tomb of Yawgmoth", "Command Tower"):
                return (2, nm)
            if nm in FETCHLANDS and my_life > 3:
                return (3, nm)
            if nm in ("Boseiju, Who Shelters All", "Urza's Saga"):
                return (3, nm)
            if nm == "Untaidake, the Cloud Keeper" and my_land_cnt >= 1 and (doom_in_cmd or DOOM in hand_names):
                return (3, nm)
            if nm in ("City of Traitors", "Crystal Vein"):
                return (6, nm)
            if cinfo(nm)[1] & F_TAPPED_LAND:
                return (7, nm)
            return (4, nm)

        lands.sort(key=l_pri)
        return lands[0]

    enemy_search_stax = any(cinfo(cname(c))[1] & F_STAX_SEARCH for c in enemy_bf)
    if my_life > 3 and not enemy_search_stax:
        for act in activates:
            if cname(cmap.get(act["source"])) in FETCHLANDS:
                return act

    # If our Doctor Doom was turned into a Land by Song of the Dryads / Imprisoned in the Moon
    # and we hold no Aura removal, destroy our Forested Doom with Strip Mine when we can replay/reanimate it!
    my_land_turned_dooms = {c["id"] for c in my_raw_doom_bf if c["id"] in land_turned_ids}
    has_aura_removal_now = any(nm in by_name for nm in ("Feed the Swarm", "Withering Torment", "Zuko's Exile", "Introduction to Annihilation"))
    if my_land_turned_dooms and not has_aura_removal_now:
        leg_tot, leg_blk = count_other_untapped_mana(my_bf, set(), for_legendary=True, land_turned_ids=land_turned_ids)
        if leg_tot >= 7 or bool(hand_names & {"Reanimate", "Goryo's Vengeance"}):
            for act in activates:
                if cname(cmap.get(act["source"])) == "Strip Mine":
                    if any(t.get("object") in my_land_turned_dooms for t in sdk.action_targets(act)):
                        return act

    # Command Beacon rescue if Doctor Doom commander tax got high
    if in_main and doom_in_cmd and eff_tot >= 5:
        for act in activates:
            if cname(cmap.get(act["source"])) == "Command Beacon":
                return act

    # =========================================================================
    # 5. EQUIP CONQUEROR'S FLAIL SILENCE & HASTE / SHROUD GEAR IMMEDIATELY
    # =========================================================================
    if in_main:
        my_creatures_now = [c for c in my_bf if is_creature(c, land_turned_ids)]
        flail_attached = any(cname(c) == "Conqueror's Flail" and c.get("attachedTo") is not None for c in my_bf)
        if my_creatures_now and not flail_attached:
            # Prefer non-sacrificial creatures (Ornithopter / Leaden Myr / Marvin / Doom) over Blood Pet!
            def flail_host_rank(c: dict) -> int:
                cn = cname(c)
                if cn in ("Ornithopter of Paradise", "Leaden Myr", "Boggart Trawler"):
                    return 0
                if cn in (MARVIN, "Divining Witch"):
                    return 1
                if cn == DOOM:
                    return 2
                if cn == "Blood Pet":
                    return 4
                return 1

            pref_ids = [c["id"] for c in sorted(my_creatures_now, key=flail_host_rank)]
            for tid in pref_ids:
                for act in activates:
                    src = cmap.get(act["source"], {})
                    if cname(src) == "Conqueror's Flail" and src.get("attachedTo") != tid:
                        targs = sdk.action_targets(act)
                        if len(targs) == 1 and targs[0].get("object") == tid:
                            return act

    if in_main and my_doom_bf:
        did = my_doom_bf[0]["id"]
        already_eq = any(
            c.get("attachedTo") == did and cname(c) in HASTE_EQUIP
            for c in my_bf
        )
        if not already_eq:
            for eq_nm in ("Lightning Greaves", "Lavaspur Boots", "Swiftfoot Boots"):
                for act in activates:
                    src = cmap.get(act["source"], {})
                    if cname(src) == eq_nm and src.get("attachedTo") != did:
                        targs = sdk.action_targets(act)
                        if len(targs) == 1 and targs[0].get("object") == did:
                            return act

    # Use Agatha's Soul Cauldron on our own graveyard Doom if we hold no reanimation spell and control a creature!
    my_creatures = [c for c in my_bf if is_creature(c, land_turned_ids)]
    if my_creatures and not (hand_names & {"Reanimate", "Goryo's Vengeance"}):
        for act in activates:
            if cname(cmap.get(act["source"])) == CAULDRON:
                for t in sdk.action_targets(act):
                    tc = cmap.get(t.get("object"), {})
                    if tc.get("owner") == p.seat and cname(tc) == DOOM:
                        _CAULDRON_DOOM_ID = int(act["source"])
                        return act

    # =========================================================================
    # 6. NON-SELF-SABOTAGING BLAST ZONE AGAINST ANTI-DOOM STAX
    # =========================================================================
    # Only pop Blast Zone to unlock symmetric anti-Doom stax when:
    # (a) we do NOT already bypass with Marvin/Cauldron (not win_tap_acts), AND
    # (b) either NO enemy has active Doctor Doom on board, OR we can capitalize immediately
    #     (our own Doom is on board AND it's our turn with win/tutor or opponent's end step before us)!
    ready_to_capitalize_unlock = bool(my_doom_bf) and (
        (in_main and has_win_or_tutor_hand)
        or (not is_my_turn and step == "end" and has_win_or_tutor_hand)
    )
    enemy_lock_cmcs = {
        cinfo(cname(c))[0]
        for c in enemy_bf
        if cname(c) in HARD_DOOM_LOCKS
        and (cname(c) in GLOBAL_ACT_LOCKS or not any(cname(m) == MARVIN and m["id"] not in neutralized_ids for m in my_bf))
    }
    if enemy_lock_cmcs and not win_tap_acts:
        bz_by_src: dict[int, list[dict]] = {}
        for act in activates:
            src = cmap.get(act["source"], {})
            if cname(src) == "Blast Zone":
                bz_by_src.setdefault(src["id"], []).append(act)

        for src_id, bz_acts in bz_by_src.items():
            src = cmap.get(src_id, {})
            cnt = get_counter(src, "charge")
            idx_tick = min(a.get("index", 0) for a in bz_acts)
            idx_pop = idx_tick + 1
            if cnt in enemy_lock_cmcs:
                our_collateral = sum(
                    1 for c in my_bf
                    if not is_land_name(cname(c)) and c["id"] not in land_turned_ids and cinfo(cname(c))[0] == cnt
                )
                kills_our_sol_ring = (cnt == 1 and any(cname(c) == "Sol Ring" for c in my_bf))
                allow_pop = ready_to_capitalize_unlock or (
                    not enemy_active_dooms and not kills_our_sol_ring and our_collateral <= 1
                )
                if allow_pop:
                    for a in bz_acts:
                        if a.get("index") == idx_pop:
                            return a
            else:
                # Ticking Blast Zone up on opponent's end step or spare mana is always safe!
                higher = [c for c in enemy_lock_cmcs if c > cnt]
                if higher and (not is_my_turn or not has_win_or_tutor_hand):
                    want_x = min(higher) - cnt
                    for a in bz_acts:
                        if a.get("index") == idx_tick and (a.get("choices") or {}).get("x") == want_x:
                            return a

    # =========================================================================
    # 6.5. SAME-TURN DETERMINISTIC TUTOR-TO-WIN BEFORE SPENDING MANA ON REMOVAL!
    # =========================================================================
    has_win_in_hand_early = (
        bool(hand_names & (EMPTY_INSTANTS | {"Mirror of Fate"}))
        or "Demonic Consultation" in by_name
        or "Tainted Pact" in by_name
        or any(cname(c) in ("Divining Witch", "Mirror of Fate") and c["id"] not in neutralized_ids for c in my_bf)
    )
    if in_main and win_tap_acts and not enemy_search_stax and not has_win_in_hand_early and not enemy_draw_traps:
        for act in activates:
            if cname(cmap.get(act["source"])) == "Wishclaw Talisman" and eff_tot >= 2 and eff_blk >= 1:
                return act
        win_tutor_cands: list[tuple[float, dict]] = []
        for act in spells:
            tnm = cname(cmap.get(act["card"]))
            if tnm not in TUTORS:
                continue
            tcmc, _ = cinfo(tnm)
            targs = sdk.action_targets(act)
            if tnm == "Insatiable Avarice":
                modes = (act.get("choices") or {}).get("modes") or []
                if len(modes) == 2 and not any(t.get("player") != p.seat for t in targs if "player" in t) and my_life > 6 and eff_tot >= 6 and eff_blk >= 5:
                    win_tutor_cands.append((150.0, act))
            elif tnm == "Beseech the Mirror":
                sacs = (act.get("choices") or {}).get("sacrifice") or []
                if (eff_tot >= 5 and eff_blk >= 4) or bool(sacs):
                    win_tutor_cands.append((149.0 + (2.0 if sacs else 0.0), act))
            elif tnm in TO_HAND_TUTORS:
                if tnm == "Praetor's Grasp":
                    enemy_d_ids = {c.get("controller") for c in enemy_bf if cname(c) == DOOM}
                    if any(t.get("player") == p.seat for t in targs if "player" in t):
                        continue
                    if enemy_d_ids and not any(t.get("player") in enemy_d_ids for t in targs if "player" in t):
                        continue
                if eff_tot >= tcmc + 1 and eff_blk >= 2:
                    win_tutor_cands.append((148.0 - tcmc, act))
        if win_tutor_cands:
            win_tutor_cands.sort(key=lambda x: x[0], reverse=True)
            return win_tutor_cands[0][1]

    # =========================================================================
    # 7. SURGICAL REMOVAL (AURAS ON OUR DOOM -> ENEMY DOOMS -> TIMED STAX UNLOCK)
    # =========================================================================
    # On our own turn with an empty stack, always wait until main1 (after draw, land drop, and win-tutor check)!
    min_kill_thresh = 130.0
    best_rem, best_rem_sc = None, -1.0
    for act in (() if (is_my_turn and not in_main) else spells):
        nm = cname(cmap.get(act["card"]))
        if nm not in REMOVAL:
            continue
        cmc, fl = cinfo(nm)
        if not in_main and not (fl & F_INSTANT):
            continue
        targs = sdk.action_targets(act)
        if not targs:
            continue
        bad = False
        max_k = 0.0
        for t in targs:
            if "object" in t:
                tc = cmap.get(t["object"], {})
                tn = cname(tc)
                is_aura_on_our_doom = (tn in NEUTRALIZING_AURAS and tc.get("attachedTo") in my_raw_doom_ids)
                if not is_aura_on_our_doom:
                    if tc.get("controller") == p.seat or is_land_name(tn) or t["object"] in land_turned_ids:
                        bad = True
                        break
                    # Don't unlock an enemy's active Doctor Doom by removing symmetric stax unless we capitalize first!
                    if tn in HARD_DOOM_LOCKS and enemy_active_dooms and not ready_to_capitalize_unlock:
                        bad = True
                        break
                    # If Marvin already bypasses Pithing Needle / Revoker, don't waste 5-mana removal on Needle unless no enemy Doom!
                    if tn in NEEDLE_LOCKS and win_tap_acts and enemy_active_dooms:
                        bad = True
                        break
                if sdk.has_keyword(tc, "ward") and eff_tot < cmc + 2:
                    bad = True
                    break
                max_k = max(max_k, score_kill_target(tc, doom_in_cmd, my_raw_doom_ids, neutralized_ids))
        if bad or max_k < min_kill_thresh:
            continue
        free_bonus = 12.0 if nm in ("Deadly Rollick", "Snuff Out") else (2.0 if nm in ("Zuko's Exile", "Introduction to Annihilation") else -cmc * 2.0)
        sc = max_k + free_bonus
        if sc > best_rem_sc:
            best_rem_sc, best_rem = sc, act
    if best_rem is not None:
        return best_rem

    # Soul Shatter (3-for-1 edict bypassing Lightning Greaves, Swiftfoot Boots & Plaza of Heroes!)
    if "Soul Shatter" in by_name and (in_main or step == "end" or any(c.get("controller") == active_seat for c in enemy_active_dooms)):
        ss_val = score_soul_shatter(p.view, p.seat, doom_in_cmd, my_raw_doom_ids, neutralized_ids, land_turned_ids)
        if ss_val >= 165.0:
            return by_name["Soul Shatter"][0]

    # Activate Wishclaw Talisman ONLY when Doom/Marvin/Cauldron can tap to win THIS EXACT TURN!
    if in_main and not enemy_search_stax and win_tap_acts and eff_tot >= 2 and eff_blk >= 1:
        for act in activates:
            if cname(cmap.get(act["source"])) == "Wishclaw Talisman":
                return act

    # =========================================================================
    # 8. PROACTIVE MAIN-PHASE ENGINE (SAME-TURN TUTOR-TO-WIN -> DOOM -> ROCKS)
    # =========================================================================
    enemy_doom_seats = {
        s["id"]
        for s in (p.view.get("seats") or [])
        if s["id"] != p.seat and not s.get("lost") and (
            any(isinstance(c, dict) and cname(c) == DOOM for zn in ("command", "graveyard", "exile") for c in (s.get(zn) or ()))
            or any(c.get("controller") == s["id"] and cname(c) == DOOM for c in enemy_bf)
        )
    }
    enemy_doom_in_gy = {
        s["id"]
        for s in (p.view.get("seats") or [])
        if s["id"] != p.seat and not s.get("lost") and any(isinstance(c, dict) and cname(c) == DOOM for c in (s.get("graveyard") or ()))
    }
    has_win_in_hand = (
        bool(hand_names & (EMPTY_INSTANTS | {"Mirror of Fate"}))
        or "Demonic Consultation" in by_name
        or "Tainted Pact" in by_name
        or any(cname(c) in ("Divining Witch", "Mirror of Fate") and c["id"] not in neutralized_ids for c in my_bf)
    )

    # End-step Vampiric Tutor on opponent's end step!
    if not is_my_turn and step == "end" and "Vampiric Tutor" in by_name and not enemy_search_stax and not has_win_in_hand:
        return by_name["Vampiric Tutor"][0]

    deluge_want_x = compute_toxic_deluge_x(p.view, p.seat, my_life, neutralized_ids, land_turned_ids) if (in_main and "Toxic Deluge" in by_name) else 0

    best_act, best_sc = None, -1.0
    for act in spells:
        nm = cname(cmap.get(act["card"]))
        if not nm:
            continue
        cmc, fl = cinfo(nm)
        targs = sdk.action_targets(act)

        if nm in EMPTY_INSTANTS or nm in ("Withering Boon", "Imp's Mischief", "Force of Despair", "Soul Shatter"):
            continue
        if nm in REMOVAL:
            continue
        if not in_main and not (fl & F_INSTANT):
            continue

        if nm == "Toxic Deluge":
            if deluge_want_x <= 0:
                continue
            ax = (act.get("choices") or {}).get("x")
            has_exact_x = any(((a.get("choices") or {}).get("x") == deluge_want_x) for a in by_name.get("Toxic Deluge", ()))
            if has_exact_x and ax != deluge_want_x:
                continue
            sc = 136.5
        elif nm == "Reanimate":
            if my_raw_doom_bf:
                continue
            if any(cname(cmap.get(t.get("object"))) == DOOM for t in targs if "object" in t) and my_life > 6:
                sc = 138.0
            else:
                continue
        elif nm == "Goryo's Vengeance":
            if my_raw_doom_bf or not in_main:
                continue
            if any(cname(cmap.get(t.get("object"))) == DOOM for t in targs if "object" in t):
                sc = 134.0 if (has_win_in_hand or bool(hand_names & TUTORS)) else 110.0
            else:
                continue
        elif nm == MARVIN and my_doom_bf and not win_tap_acts:
            # Breaks Pithing Needle / Sorcerous Spyglass / Revoker AND grants immediate tap!
            sc = 142.0
        elif nm == "Gate to Phyrexia" and in_main:
            has_lock_artifact = any(cname(c) in ("Cursed Totem", "Damping Matrix", "Pithing Needle", "Sorcerous Spyglass", "The One Ring") for c in enemy_bf)
            sc = 135.0 if has_lock_artifact else 88.0
        elif nm in ("Defense Grid", "Conqueror's Flail") and in_main and (my_doom_bf or eff_tot >= 4):
            sc = 131.0
        elif nm == "Conqueror's Flail" and in_main:
            sc = 117.0
        elif nm == DOOM:
            if my_raw_doom_bf:
                continue
            sc = 128.0
        elif nm in ("Dark Ritual", "Cabal Ritual", "Lotus Petal"):
            if not in_main:
                continue
            if (not my_raw_doom_bf and (doom_in_cmd or DOOM in hand_names)) or (my_doom_bf and (has_win_in_hand or bool(hand_names & TUTORS))):
                sc = 126.5 - cmc
            else:
                continue
        elif nm == "Mirror of Fate" and my_doom_bf:
            sc = 125.0
        elif nm in TUTORS:
            if enemy_search_stax:
                continue
            # CRITICAL FIX (r3-g22 T28): When win_tap_acts is ALREADY ready and we don't hold a win instant,
            # to-hand tutors with >=1 {B} left over (or Bargained Beseech!) win THIS TURN — outscore ALL rocks!
            can_win_this_turn_after_tutor = bool(win_tap_acts) and not has_win_in_hand and (
                (nm in TO_HAND_TUTORS and eff_tot >= cmc + 1 and eff_blk >= 2)
                or (nm == "Beseech the Mirror" and bool((act.get("choices") or {}).get("sacrifice")))
                or (nm == "Insatiable Avarice" and len((act.get("choices") or {}).get("modes") or ()) == 2 and eff_tot >= 6)
            )
            base_t = 140.0 if can_win_this_turn_after_tutor else 113.0
            sc = base_t - cmc + (2.5 if nm in TO_HAND_TUTORS else 0.0)

            if nm == "Insatiable Avarice":
                modes = (act.get("choices") or {}).get("modes") or []
                if any(t.get("player") != p.seat for t in targs if "player" in t) or my_life <= 6:
                    continue
                if modes and 0 not in modes:
                    if my_life <= 14 or has_win_in_hand:
                        continue
                    sc = 96.0
                elif len(modes) == 2:
                    sc += 4.5
            elif nm == "Praetor's Grasp":
                if any(t.get("player") == p.seat for t in targs if "player" in t):
                    continue
                if any(t.get("player") in enemy_doom_seats for t in targs if "player" in t):
                    sc += 6.5
                else:
                    # Grasping non-Doom decks cannot steal Demonic Consultation / Tainted Pact!
                    sc -= 22.0
            elif nm == "Beseech the Mirror":
                sacs = (act.get("choices") or {}).get("sacrifice") or []
                if sacs:
                    # Prefer sacrificing disposable tokens / Vault / Petal / Wishclaw / extra rocks for Bargain!
                    sc += 3.5
        elif nm in ("Sol Ring", "Jet Medallion", "The Soul Stone", CAULDRON) or nm in HASTE_PERMS:
            sc = 119.0 - cmc + (3.0 if nm == CAULDRON and enemy_doom_in_gy else 0.0)
        elif nm == "Boggart Trawler":
            if enemy_doom_in_gy and any(t.get("player") in enemy_doom_in_gy for t in targs if "player" in t):
                sc = 121.0
            else:
                continue
        elif nm == "Divining Witch":
            sc = 114.0
        elif nm == "Shred Memory":
            continue
        elif nm == "Everflowing Chalice":
            if eff_tot < 2:
                continue
            sc = 100.0
        elif nm in ROCKS or nm == "Blood Pet":
            sc = 104.0 - cmc * 2.0
        elif nm in DISCARD_SPELLS:
            if any(t.get("player") == p.seat for t in targs if "player" in t):
                continue
            if nm == "Thoughtseize" and my_life <= 5:
                continue
            # Duress hits countermagic/stax/combo spells equally well against blue control & Doom mirrors!
            is_doom_opp = any(t.get("player") in enemy_doom_seats for t in targs if "player" in t)
            is_blue_opp = any(
                any(cname(c) in ("Island", "Breeding Pool", "Command Tower") for c in enemy_bf if c.get("controller") == t.get("player"))
                for t in targs if "player" in t
            )
            if nm == "Duress" and is_blue_opp and (has_win_in_hand or my_doom_bf):
                sc = 116.0
            elif is_doom_opp:
                sc = 97.0 - cmc
            else:
                sc = 94.0 - cmc
        else:
            if nm in ("Agadeem's Awakening",):
                continue
            sc = 75.0 - cmc * 2.0

        if sc > best_sc:
            best_sc, best_act = sc, act

    if best_act is not None:
        chosen_nm = cname(cmap.get(best_act["card"]))
        req_b = BOSEIJU_GENERIC_SPELLS.get(chosen_nm)
        if req_b is not None and my_life > 6 and pool_sum == 0:
            for ma in mana_acts:
                if cname(cmap.get(ma["source"])) == "Boseiju, Who Shelters All":
                    rem_tot, rem_blk = count_other_untapped_mana(my_bf, {int(ma["source"])}, land_turned_ids=land_turned_ids)
                    need_tot = max(req_b, cinfo(chosen_nm)[0] - 1)
                    if rem_blk >= req_b and rem_tot >= need_tot:
                        return ma
        return best_act

    # Transmute Shred Memory ({1}{B}{B}) for Tainted Pact / Marvin / Gate to Phyrexia / Wishclaw / Divining Witch!
    if in_main and not enemy_search_stax and not has_win_in_hand:
        for act in activates:
            if cname(cmap.get(act["source"])) == "Shred Memory":
                return act

    # If our Doctor Doom is Elked/Lignified (still a creature, no Aura removal in hand) and we have >= 6 mana
    # in main2 with nothing else to do, sacrifice/kill our neutralized Doom ONLY via Cabal/Tower?
    # (Gate to Phyrexia & Diabolic effects already handle it cleanly without spending removal.)

    # CRITICAL FIX (r3-g22 T29): NEVER tap Doctor Doom for non-winning end-step draw when low on life!
    if not is_my_turn and step == "end" and win_tap_acts and lib_cnt > 5 and my_life >= 6:
        return win_tap_acts[0]

    return {"kind": "pass"}


def decide_attackers(p: sdk.Prompt) -> dict:
    """Swing 4/4 Lifelink Doctor Doom ONLY into completely open opponents when low on life or holding untap."""
    if not p.attacks:
        return sdk.attack([])
    cmap = sdk.card_map(p.view)
    bf = p.view.get("battlefield") or []
    neutralized_ids, land_turned_ids, _ = get_aura_maps(bf)
    my_bf = [c for c in bf if c.get("controller") == p.seat]
    my_life = int(p.me.get("life", 40))

    has_marvin_untapped = any(
        not c.get("tapped") and cname(c) == MARVIN and c["id"] not in neutralized_ids
        for c in my_bf
    )
    if not has_marvin_untapped:
        enemy_total_pow = sum(
            max(0, int(c.get("power") or 0))
            for c in bf
            if c.get("controller") != p.seat and not c.get("tapped") and is_creature(c, land_turned_ids)
        )
        if my_life > 22 or enemy_total_pow >= my_life - 6:
            return sdk.attack([])

    hand_names = {cname(c) for c in (p.me.get("hand") or [])}
    # Never tap Doom to attack if we hold a combo piece or tutor that could win in main2!
    if not has_marvin_untapped and bool(hand_names & (EMPTY_INSTANTS | TUTORS | {"Mirror of Fate"})):
        return sdk.attack([])

    # Never pay Propaganda / Collective Restraint / Ghostly Prison combat taxes!
    taxed_seats = {
        c.get("controller")
        for c in bf
        if cname(c) in ("Propaganda", "Collective Restraint", "Ghostly Prison", "Sphere of Safety", "Windborn Muse")
    }

    my_dooms = [c for c in my_bf if cname(c) == DOOM and c["id"] not in neutralized_ids and not c.get("tapped")]
    if not my_dooms:
        return sdk.attack([])
    did = my_dooms[0]["id"]

    best_target = None
    best_opp_life = -999
    for pair in p.attacks:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or pair[0] != did:
            continue
        tgt = pair[1]
        if not isinstance(tgt, dict) or "player" not in tgt:
            continue
        oid = tgt["player"]
        if oid in taxed_seats:
            continue
        # Ensure opponent has ZERO untapped blockers that could kill or deathtouch our 4/4 Doom!
        opp_blockers = [
            c for c in bf
            if c.get("controller") == oid and not c.get("tapped") and is_creature(c, land_turned_ids)
        ]
        total_blk_pow = sum(max(0, int(c.get("power") or 0)) * (2 if sdk.has_keyword(c, "double strike") else 1) for c in opp_blockers)
        any_dt = any(sdk.has_keyword(c, "deathtouch") or sdk.has_keyword(c, "infect") for c in opp_blockers)
        if total_blk_pow >= 4 or any_dt:
            continue
        opp_life = int(next((s.get("life", 40) for s in (p.view.get("seats") or ()) if s["id"] == oid), 40))
        if opp_life > best_opp_life:
            best_opp_life = opp_life
            best_target = tgt

    if best_target is not None:
        return sdk.attack([(did, best_target)])
    return sdk.attack([])


def decide_blockers(p: sdk.Prompt) -> dict:
    d = p.decision
    cmap = sdk.card_map(p.view)
    bf = p.view.get("battlefield") or []
    neutralized_ids, _, _ = get_aura_maps(bf)
    attackers = sorted(list(d.get("attackers") or []), key=lambda a: int(cmap.get(a, {}).get("power") or 0), reverse=True)
    candidates = sorted(
        list(d.get("candidates") or []),
        key=lambda b: (0 if b in neutralized_ids else (1 if cname(cmap.get(b)) == DOOM else 2)),
    )
    if not attackers or not candidates:
        return sdk.block([])
    my_life = int(p.me.get("life", 40))
    inc = sum(
        max(0, int(cmap.get(a, {}).get("power") or 0))
        * (2 if sdk.has_keyword(cmap.get(a, {}), "double strike") else 1)
        for a in attackers
    )
    global_blk_cap = 999
    for c in bf:
        if cname(c) in ("Silent Arbiter", "Dueling Grounds"):
            global_blk_cap = 1
        elif cname(c) == "Caverns of Despair":
            global_blk_cap = min(global_blk_cap, 2)

    used = set()
    pairs = []
    for aid in attackers:
        if len(used) >= global_blk_cap:
            break
        ac = cmap.get(aid, {})
        ap = max(0, int(ac.get("power") or 0)) * (2 if sdk.has_keyword(ac, "double strike") else 1)
        a_dt = sdk.has_keyword(ac, "deathtouch")
        a_inf = sdk.has_keyword(ac, "infect")
        if sdk.has_keyword(ac, "menace"):
            continue
        for bid in candidates:
            if bid in used or (p.blocks is not None and [bid, aid] not in p.blocks):
                continue
            bc = cmap.get(bid, {})
            bn = cname(bc)
            bt = max(1, int(bc.get("toughness") or 0) - int(bc.get("damage") or 0))
            # If our Doctor Doom is Elked/Lignified (in neutralized_ids), HAPPY to chump-block and die back to Command Zone!
            if bid in neutralized_ids and ap >= bt:
                pairs.append((bid, aid))
                used.add(bid)
                inc -= ap
                break
            if bn == DOOM and bid not in neutralized_ids:
                if (bt > ap and not a_dt and not a_inf and ap <= 3) or inc >= my_life or (a_inf and ap >= 4):
                    pairs.append((bid, aid))
                    used.add(bid)
                    inc -= ap
                    break
            elif bn not in ("Divining Witch", MARVIN) and (inc >= my_life - 4 or (a_inf and ap >= 3)) and ap >= 2:
                pairs.append((bid, aid))
                used.add(bid)
                inc -= ap
                break
    return sdk.block(pairs)


def decide_picks(p: sdk.Prompt) -> dict:
    global _LAST_SEARCH_PICKED
    d = p.decision
    cmap = sdk.card_map(p.view)
    n = len(p.options)
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    if n == 0 or mx == 0:
        return p.pick([])
    bf = p.view.get("battlefield") or []
    neutralized_ids, land_turned_ids, _ = get_aura_maps(bf)
    my_bf = [c for c in bf if c.get("controller") == p.seat]
    enemy_bf = [c for c in bf if c.get("controller") != p.seat]
    src_card = cmap.get(d.get("source"), {})
    src_name = cname(src_card)
    my_life = int(p.me.get("life", 40))
    lib_cnt = int(p.me.get("libraryCount", 90))

    my_doom_on_stack = is_our_doom_tap_on_stack(p.view, p.seat)
    enemy_draw_traps = find_enemy_active_draw_traps(p.view, p.seat, neutralized_ids)

    # CRITICAL ANTI-DRAW-TRAP SHIELD:
    # 1. Mirror of Fate: if 1 enemy draw-trap is active, put 1 card back into library (so trap draws 1 -> 0 -> Doom wins!).
    if src_name == "Mirror of Fate" and p.kind == "pickCards" and mn == 0:
        if len(enemy_draw_traps) == 1 and mx >= 1 and n >= 1:
            return p.pick([0])
        return p.pick([])

    # 2. Tainted Pact while Doom {T} is on stack:
    #    When lib_cnt == 1 and an enemy draw-trap is active, pick "yes" (put into hand & STOP at 1 card in library)!
    #    Whether the opponent activates Geier Reach/Mikokoro (1 -> 0 -> Doom wins) OR passes (Doom draws 1 -> 0 -> Doom wins), WE WIN!
    if (src_name == "Tainted Pact" or my_doom_on_stack) and p.kind == "pickCards" and mn == 0:
        return p.pick([])
    if (src_name == "Tainted Pact" or my_doom_on_stack) and p.kind == "pickOptions":
        stop_at_one = (src_name == "Tainted Pact" and lib_cnt == 1 and len(enemy_draw_traps) == 1)
        want_opt = "yes" if stop_at_one else "no"
        for i, o in enumerate(p.options):
            if o.get("kind") == want_opt:
                return p.pick([i])

    # Command zone replacement: keep Doom in GRAVEYARD (never in exile!) ONLY when holding fast reanimation!
    if p.purpose == "commandZone" and p.kind == "pickOptions":
        hand_names = {cname(c) for c in (p.me.get("hand") or [])}
        doom_in_gy = any(cname(c) == DOOM for c in (p.me.get("graveyard") or ()))
        enemy_gy_lock = any(cname(c) in ("Dauthi Voidwalker", "Rest in Peace", "Leyline of the Void", "Grafdigger's Cage", CAULDRON) for c in enemy_bf)
        want_gy = doom_in_gy and not enemy_gy_lock and bool(hand_names & {"Reanimate", "Goryo's Vengeance"}) and my_life > 7
        for i, o in enumerate(p.options):
            is_cmd = o.get("kind") == "yes" or (
                o.get("kind") == "destination" and isinstance(o.get("value"), dict) and o["value"].get("zone") == "command"
            )
            if is_cmd != want_gy:
                return p.pick([i])

    if p.kind == "pickOptions":
        # Choose "Human" first so Cavern of Souls covers BOTH Doctor Doom AND Divining Witch!
        for sub in ("Human", "Villain", "Sorcerer"):
            for i, o in enumerate(p.options):
                if o.get("kind") == "subtype" and o.get("value") == sub:
                    return p.pick([i])
        for btype in ("Swamp",):
            for i, o in enumerate(p.options):
                if btype.lower() in json.dumps(o, ensure_ascii=False).lower():
                    return p.pick([i])
        if src_name == "Bitter Triumph" and my_life > 8:
            for i, o in enumerate(p.options):
                if "life" in json.dumps(o, ensure_ascii=False).lower():
                    return p.pick([i])
        if src_name == "Witch's Cottage":
            has_doom_gy = any(cname(c) == DOOM for c in (p.me.get("graveyard") or ()))
            want_wc = "yes" if has_doom_gy else "no"
            for i, o in enumerate(p.options):
                if o.get("kind") == want_wc:
                    return p.pick([i])
        if src_name == "Beseech the Mirror":
            # Normally put Demonic Consultation / Tainted Pact into hand ("no") so we tap Doom FIRST.
            # Exception: if we have 0 black mana left after Beseech AND an active untapped Doom/Marvin ready to tap
            # immediately after Consultation/Pact resolves on our main phase (with no enemy draw-traps), free-cast it!
            _, rem_blk = count_other_untapped_mana(my_bf, set(), land_turned_ids=land_turned_ids)
            pool_b = int((p.me.get("manaPool") or [0, 0, 0])[2])
            has_untapped_doom = any(
                not c.get("tapped") and cname(c) in (DOOM, MARVIN) and c["id"] not in neutralized_ids
                for c in my_bf
            ) and any(cname(c) == DOOM and c["id"] not in neutralized_ids for c in my_bf)
            cursed_out = any(cname(c) in HARD_DOOM_LOCKS for c in enemy_bf)
            allow_zero_mana_freecast = (
                has_untapped_doom and not cursed_out and not enemy_draw_traps and (rem_blk + pool_b == 0)
            )
            forbid_free_cast = (
                p.purpose != "payCost"
                and _LAST_SEARCH_PICKED in ("Demonic Consultation", "Tainted Pact")
                and not allow_zero_mana_freecast
            )
            want_kind = "no" if forbid_free_cast else "yes"
            for i, o in enumerate(p.options):
                if o.get("kind") == want_kind:
                    return p.pick([i])
        if p.purpose == "payCost":
            if src_name in BOLT_MDFCS and my_life > 9:
                for i, o in enumerate(p.options):
                    if o.get("kind") == "yes":
                        return p.pick([i])
            if src_name == "Rhystic Tutor" and src_card.get("controller") != p.seat and p.view.get("active") != p.seat:
                for i, o in enumerate(p.options):
                    if o.get("kind") == "yes":
                        return p.pick([i])
            stack = p.view.get("stack") or []
            if any(it.get("controller") == p.seat and it.get("isSpell") for it in stack):
                if src_name not in ("Rhystic Study", "Mystic Remora", "Esper Sentinel", "Smothering Tithe") and src_name not in BOLT_MDFCS:
                    for i, o in enumerate(p.options):
                        if o.get("kind") == "yes":
                            return p.pick([i])
            for i, o in enumerate(p.options):
                if o.get("kind") == "no":
                    return p.pick([i])
        for i, o in enumerate(p.options):
            if o.get("kind") == "yes":
                return p.pick([i])

    if p.kind == "pickTargets":
        doom_in_cmd = any(cname(c) == DOOM for c in (p.me.get("command") or []))
        my_raw_doom_ids = {c["id"] for c in my_bf if cname(c) == DOOM}
        want_friendly = src_name in (
            "Lightning Greaves", "Swiftfoot Boots", "Lavaspur Boots",
            "Conqueror's Flail", "Thousand-Year Elixir", "Plaza of Heroes",
            CAULDRON, "Witch's Cottage",
        )
        scored_t = []
        for i, t in enumerate(p.options):
            if isinstance(t, dict) and "object" in t:
                tc = cmap.get(t["object"], {})
                mine = tc.get("controller") == p.seat or tc.get("owner") == p.seat
                tn = cname(tc)
                if want_friendly:
                    if src_name == CAULDRON:
                        sc = (225.0 if (tc.get("controller") == p.seat and tn in (MARVIN, "Ornithopter of Paradise", "Leaden Myr", "Blood Pet")) else (190.0 if tn == DOOM else 120.0)) if tc.get("controller") == p.seat else -200.0
                    elif src_name == "Witch's Cottage":
                        sc = 250.0 if tn == DOOM else -50.0
                    else:
                        sc = (200.0 if (tn == DOOM and tc.get("id") not in neutralized_ids) else (175.0 if tn == MARVIN else 50.0)) if tc.get("controller") == p.seat else -200.0
                else:
                    is_aura_on_our_doom = (tn in NEUTRALIZING_AURAS and tc.get("attachedTo") in my_raw_doom_ids)
                    sc = 225.0 if is_aura_on_our_doom else (-250.0 if tc.get("controller") == p.seat else score_kill_target(tc, doom_in_cmd, my_raw_doom_ids, neutralized_ids))
                scored_t.append((sc, i))
            elif isinstance(t, dict) and "player" in t:
                sid = t["player"]
                mine = sid == p.seat
                sc = (100.0 if mine else -100.0) if want_friendly else (-250.0 if mine else 80.0)
                scored_t.append((sc, i))
            else:
                scored_t.append((0.0, i))
        scored_t.sort(key=lambda x: x[0], reverse=True)
        if mn == 0:
            return p.pick([idx for sc, idx in scored_t if sc > 0][:mx])
        return p.pick([idx for _, idx in scored_t[:mn]])

    if p.kind == "pickCards":
        hand_ids = {c["id"] for c in (p.me.get("hand") or [])}
        in_hand = all(oid in hand_ids for oid in p.options)
        if p.purpose in ("search", "dig") and not in_hand:
            hand_names = {cname(c) for c in (p.me.get("hand") or [])}
            my_raw_doom_ids = {c["id"] for c in my_bf if cname(c) == DOOM}
            has_doom_bf = any(cname(c) == DOOM and c["id"] not in neutralized_ids for c in my_bf)
            has_doom_neutralized = any(c["id"] in neutralized_ids for c in my_bf if cname(c) == DOOM)
            has_marvin_bf = any(cname(c) == MARVIN and c["id"] not in neutralized_ids for c in my_bf)
            # CRITICAL FIX (r3-g4 T12): Having Marvin on board OR in hand ALREADY bypasses Pithing Needle / Spyglass / Revoker!
            bypass_needle = (
                has_marvin_bf
                or (MARVIN in hand_names)
                or any(cname(c) == CAULDRON and c["id"] == _CAULDRON_DOOM_ID for c in my_bf)
            )
            has_needle_lock = (not bypass_needle) and any(cname(c) in NEEDLE_LOCKS for c in enemy_bf)
            has_global_act_lock = any(cname(c) in GLOBAL_ACT_LOCKS for c in enemy_bf)
            has_hard_lock = has_needle_lock or has_global_act_lock
            has_creature_lock = (
                (any(cname(c) == "Drannith Magistrate" for c in enemy_bf) and not has_doom_bf)
                or any(cname(c) in ("Linvala, Keeper of Silence", "Opposition Agent") for c in enemy_bf)
                or ((not bypass_needle) and any(cname(c) == "Phyrexian Revoker" for c in enemy_bf))
            )

            def t_score(idx: int) -> float:
                cid_opt = p.options[idx]
                card_opt = cmap.get(cid_opt, {})
                nm = cname(card_opt)
                # Praetor's Grasp searching an OPPONENT'S library: steal their combo instant, free removal, or fast mana!
                if src_name == "Praetor's Grasp":
                    if nm == "Tainted Pact" and "Tainted Pact" not in hand_names:
                        return 205.0
                    if nm == "Demonic Consultation" and "Demonic Consultation" not in hand_names:
                        return 204.0
                    if nm in ("Force of Despair", "Deadly Rollick", "Sol Ring", "Dark Ritual", "Lotus Petal", "Vampiric Tutor", "Demonic Tutor"):
                        return 175.0
                    if nm in ("Swan Song", "An Offer You Can't Refuse", "Counterspell", "Negate", "Boseiju, Who Endures", "Otawara, Soaring City"):
                        return 165.0
                    return 50.0
                if is_land_name(nm):
                    if src_name in FETCHLANDS:
                        swamp_cnt = 99 if any(cname(c) == "Urborg, Tomb of Yawgmoth" for c in bf) else sum(
                            1 for c in my_bf if cname(c) in ("Swamp", "Snow-Covered Swamp", "Witch's Cottage")
                        )
                        if nm == "Witch's Cottage":
                            return 135.0 if (swamp_cnt >= 3 and any(cname(c) == DOOM for c in (p.me.get("graveyard") or ()))) else 95.0
                        return 125.0 if nm in ("Swamp", "Snow-Covered Swamp") else 90.0
                    if nm == "Strip Mine" and enemy_draw_traps:
                        return 168.0
                    return 75.0
                if src_name == "Urza's Saga":
                    if nm == "Lavaspur Boots" and not any(cname(c) in HASTE_EQUIP for c in my_bf):
                        return 195.0
                    if nm == "Sol Ring":
                        return 190.0
                # Priority 0: Free our Aura-neutralized Doctor Doom right on the battlefield!
                if has_doom_neutralized and nm in ("Feed the Swarm", "Withering Torment", "Zuko's Exile", "Introduction to Annihilation") and not (hand_names & {"Feed the Swarm", "Withering Torment", "Zuko's Exile", "Introduction to Annihilation"}):
                    return 202.0 if nm in ("Feed the Swarm", "Withering Torment") else 194.0
                # Priority 1: Against Pithing Needle / Sorcerous Spyglass / Revoker, Marvin ({2}) wins right through ALL of them!
                if has_needle_lock and nm == MARVIN:
                    return 198.0
                # Priority 2: Against Cursed Totem / Damping Matrix, tutor Gate to Phyrexia / Zuko's Exile / Introduction to Annihilation!
                if has_global_act_lock:
                    if nm == "Zuko's Exile" and "Zuko's Exile" not in hand_names:
                        return 195.0
                    if nm == "Introduction to Annihilation" and "Introduction to Annihilation" not in hand_names:
                        return 193.0
                    if nm == "Gate to Phyrexia" and "Gate to Phyrexia" not in hand_names and any(is_creature(c, land_turned_ids) for c in my_bf):
                        return 192.0
                if has_creature_lock and nm in ("Deadly Rollick", "Snuff Out", "Infernal Grasp", "Bitter Triumph", "Dismember", "Toxic Deluge", "Force of Despair", "Zuko's Exile"):
                    return 189.0
                # Priority 3: Tainted Pact > Demonic Consultation when enemy draw-traps exist!
                if enemy_draw_traps:
                    if nm == "Tainted Pact" and "Tainted Pact" not in hand_names:
                        return 186.0
                    if nm == "Demonic Consultation" and "Demonic Consultation" not in hand_names:
                        return 179.0
                else:
                    if nm == "Demonic Consultation" and "Demonic Consultation" not in hand_names:
                        return 185.0
                    if nm == "Tainted Pact" and "Tainted Pact" not in hand_names:
                        return 184.0
                if nm in ("Goryo's Vengeance", "Reanimate") and any(cname(c) == DOOM for c in (p.me.get("graveyard") or ())):
                    return 176.0
                if nm in ("Dark Ritual", "Lotus Petal") and (hand_names & EMPTY_INSTANTS) and not has_doom_bf:
                    return 166.0
                if nm == MARVIN and has_doom_bf and not has_marvin_bf:
                    return 163.0
                if nm == "Divining Witch" and "Divining Witch" not in hand_names:
                    return 155.0
                if nm == "Mirror of Fate":
                    return 150.0
                if nm in ("Conqueror's Flail", "Defense Grid", "Deadly Rollick", "Soul Shatter", "Force of Despair", "Withering Boon", "Lightning Greaves", "Lavaspur Boots", MARVIN):
                    return 141.0
                if nm == "Sol Ring":
                    return 138.0
                return 60.0

            ranked = sorted(range(n), key=t_score, reverse=True)
            chosen = ranked[:min(n, mx, max(mn, 1))]
            if chosen:
                _LAST_SEARCH_PICKED = cname(cmap.get(p.options[chosen[0]]))
            return p.pick(chosen)

        # Sacrifice / Bargain / Edict picking from OUR OWN battlefield permanents!
        my_bf_ids = {c["id"] for c in my_bf}
        if any(oid in my_bf_ids for oid in p.options):
            flail_carriers = {
                c.get("attachedTo")
                for c in my_bf
                if cname(c) == "Conqueror's Flail" and c.get("attachedTo") is not None
            }

            def sac_fodder_score(idx: int) -> float:
                oid = p.options[idx]
                c = cmap.get(oid, {})
                nm = cname(c)
                if oid not in my_bf_ids:
                    return 500.0
                # Actively want to sacrifice an Elked/Lignified Doctor Doom to free it!
                if oid in neutralized_ids:
                    return 320.0
                # Never sacrifice healthy win pieces!
                if nm in (DOOM, MARVIN, "Divining Witch", "Mirror of Fate"):
                    return -500.0
                # Never sacrifice Conqueror's Flail OR the creature currently carrying Conqueror's Flail!
                if nm == "Conqueror's Flail" or oid in flail_carriers:
                    return -250.0
                if nm in ("Defense Grid", "Sol Ring"):
                    return -150.0
                if c.get("token"):
                    return 240.0
                if nm in ("Blood Pet", "Wishclaw Talisman", "Lotus Petal"):
                    return 200.0
                if nm in ("Mind Stone", "Prismatic Lens", "Liquimetal Torque", "Everflowing Chalice", "Fellwar Stone", "Arcane Signet"):
                    return 150.0
                if nm in ("Lavaspur Boots", "Swiftfoot Boots", "Vault of Whispers", "Urza's Saga"):
                    return 130.0
                if nm in ("Ornithopter of Paradise", "Leaden Myr", "Boggart Trawler"):
                    return 115.0
                if nm in ("Jet Medallion", "The Soul Stone", CAULDRON, "Gate to Phyrexia", "Thousand-Year Elixir", "Lightning Greaves"):
                    return -60.0
                return 40.0

            ranked = sorted(range(n), key=sac_fodder_score, reverse=True)
            if mn == 0:
                good = [idx for idx in ranked if sac_fodder_score(idx) > 0]
                return p.pick(good[: min(1, mx)])
            return p.pick(ranked[: min(n, mn)])

        # Thoughtseize / Inquisition of Kozilek / Duress picking from an OPPONENT'S hand!
        if not in_hand:
            def opp_discard_score(idx: int) -> float:
                nm = cname(cmap.get(p.options[idx]))
                cmc, fl = cinfo(nm)
                if nm in ("Demonic Consultation", "Tainted Pact", "Mirror of Fate", "Divining Witch"):
                    return 215.0
                if nm in HARD_DOOM_LOCKS or nm in NEUTRALIZING_AURAS or nm in ("Drannith Magistrate", "Opposition Agent", "Grand Abolisher"):
                    return 200.0
                if (fl & F_COUNTERSPELL) or nm in (
                    "Trickbind", "Stifle", "Disallow", "Tale's End", "Voidslime", "Wash Away",
                    "Counterspell", "Swan Song", "Dispel", "An Offer You Can't Refuse",
                    "Dovin's Veto", "Arcane Denial", "Delay", "Negate", "Withering Boon",
                    "Force of Despair",
                ):
                    return 192.0
                if (fl & F_TUTOR) or nm in TUTORS or nm in ("Demonic Tutor", "Reanimate", "Goryo's Vengeance", "Animate Dead"):
                    return 172.0
                if (fl & F_SPOT_REMOVAL) or nm in (
                    "Soul Shatter", "Swords to Plowshares", "Path to Exile", "Pongify",
                    "Rapid Hybridization", "Resculpt", "Beast Within", "Otawara, Soaring City",
                    "Boseiju, Who Endures", "Zuko's Exile", "Deadly Rollick", "Snuff Out",
                    "Infernal Grasp", "Dismember", "Go for the Throat", "Cyclonic Rift",
                ):
                    return 158.0
                return 60.0 + float(cmc) * 2.0

            ranked = sorted(range(n), key=opp_discard_score, reverse=True)
            return p.pick(ranked[:min(n, mx, max(mn, 1))])

        # Hand discard or Force of Despair pitch: NEVER discard/exile our combo win instants!
        if in_hand:
            keep_set = EMPTY_INSTANTS | {
                "Mirror of Fate", "Divining Witch", "Vampiric Tutor",
                "Goryo's Vengeance", "Reanimate", MARVIN,
                "Deadly Rollick", "Soul Shatter", "Withering Boon",
                "Zuko's Exile", "Introduction to Annihilation",
            }
            ranked = sorted(
                range(n),
                key=lambda idx: (
                    2 if cname(cmap.get(p.options[idx])) in EMPTY_INSTANTS else (1 if cname(cmap.get(p.options[idx])) in keep_set else 0),
                    -cinfo(cname(cmap.get(p.options[idx])))[0],
                ),
            )
            return p.pick(ranked[:max(mn, 1) if p.purpose not in ("cleanupDiscard", "discard") else mn])
    return p.pick(list(range(min(mn, n))))


def decide_name_card(p: sdk.Prompt) -> dict:
    """For Demonic Consultation / Divining Witch, name a valid card NOT in our mono-black deck!"""
    flt_raw = p.decision.get("filter")
    flt_txt = json.dumps(flt_raw, ensure_ascii=False).lower() if flt_raw is not None else ""
    forbid_land = (
        "nonland" in flt_txt
        or ("nontype" in flt_txt and '"land"' in flt_txt)
        or ('"land"' in flt_txt and '"not"' in flt_txt)
    )
    want_land = '"land"' in flt_txt and not forbid_land
    if want_land:
        return sdk.name_card("Island")
    return sdk.name_card("Lightning Bolt")


def emergency_fallback(p: sdk.Prompt) -> dict:
    d = p.decision
    if p.kind == "mulligan":
        return sdk.mulligan(True, list(d["hand"])[: int(d.get("bottom", 0))])
    if p.kind == "priority":
        return {"kind": "pass"}
    if p.kind == "declareAttackers":
        return sdk.attack([])
    if p.kind == "declareBlockers":
        return sdk.block([])
    if p.kind in ("pickCards", "pickTargets", "pickOptions"):
        return p.pick(list(range(min(len(p.options), int(d.get("min", 0))))))
    if p.kind == "pickNumber":
        return sdk.number(int(d["min"]))
    if p.kind == "arrange":
        return sdk.arrange([d["cards"]] + [[] for _ in d["piles"][1:]])
    if p.kind == "allocate":
        return sdk.allocate(d["suggested"])
    if p.kind == "nameCard":
        return sdk.name_card("Lightning Bolt")
    return {"kind": "pass"}


def decide(p: sdk.Prompt) -> dict:
    d = p.decision
    try:
        if p.kind == "mulligan":
            return decide_mulligan(p)
        if p.kind == "priority":
            return decide_priority(p)
        if p.kind == "declareAttackers":
            return decide_attackers(p)
        if p.kind == "declareBlockers":
            return decide_blockers(p)
        if p.kind in ("pickCards", "pickTargets", "pickOptions"):
            return decide_picks(p)
        if p.kind == "pickNumber":
            cmap = sdk.card_map(p.view)
            sn = cname(cmap.get(d.get("source")))
            if sn == "Everflowing Chalice":
                return sdk.number(max(int(d["min"]), min(int(d["max"]), 1)))
            if sn == "Toxic Deluge":
                bf = p.view.get("battlefield") or []
                neut_ids, land_ids, _ = get_aura_maps(bf)
                want_x = compute_toxic_deluge_x(p.view, p.seat, int(p.me.get("life", 40)), neut_ids, land_ids)
                if want_x <= 0:
                    want_x = 4
                return sdk.number(max(int(d["min"]), min(int(d["max"]), want_x)))
            return sdk.number(int(d["min"]))
        if p.kind == "arrange":
            return sdk.arrange([d["cards"]] + [[] for _ in d["piles"][1:]])
        if p.kind == "allocate":
            return sdk.allocate(d["suggested"])
        if p.kind == "nameCard":
            return decide_name_card(p)
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return emergency_fallback(p)
    return emergency_fallback(p)


if __name__ == "__main__":
    sdk.run(decide)
