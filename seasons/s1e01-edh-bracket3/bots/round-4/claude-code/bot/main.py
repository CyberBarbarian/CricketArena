"""Aesi, Tyrant of Gyre Strait landfall deck bot for CricketArena (protocol 1)."""
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sdk

# ---------------------------------------------------------------- metadata
_META = {}
try:
    _raw = gzip.decompress((Path(__file__).resolve().parent / "meta.json.gz").read_bytes())
    _META = json.loads(_raw.decode("utf-8"))
except Exception:
    _META = {}


def meta(name):
    """Return (cmc, types, mc, text) for a card name."""
    m = _META.get(name)
    if not m:
        return (0, "", "", "")
    return (m[0], m[1], m[2], m[3] if len(m) > 3 else "")


def is_land_name(name):
    return "Land" in meta(name)[1]


def is_creature_name(name):
    return "Creature" in meta(name)[1]


# ---------------------------------------------------------------- card tables
FETCH_LANDS = {"Scalding Tarn", "Misty Rainforest", "Flooded Strand", "Verdant Catacombs",
               "Evolving Wilds", "Terramorphic Expanse", "Fabled Passage", "Prismatic Vista",
               "Polluted Delta", "Windswept Heath", "Wooded Foothills", "Arid Mesa", "Marsh Flats"}
UNTAPPED_DUALS = {"Breeding Pool", "Hinterland Harbor", "Botanical Sanctum", "Rejuvenating Springs",
                  "Yavimaya Coast", "Command Tower", "Flooded Grove", "Mana Confluence", "City of Brass"}
TAPPED_DUALS = {"Temple of Mystery", "Simic Growth Chamber", "Thornwood Falls", "Lonely Sandbar"}
UTILITY_LANDS = {"Reliquary Tower", "Otawara, Soaring City", "Boseiju, Who Endures", "Alchemist's Refuge"}

RAMP_SORC = {"Nature's Lore", "Three Visits", "Farseek", "Rampant Growth", "Cultivate",
             "Kodama's Reach", "Skyshroud Claim", "Growth Spiral", "Explore", "Roiling Regrowth",
             "Harrow", "Migration Path", "Explosive Vegetation", "Circuitous Route", "Nissa's Pilgrimage",
             "Beanstalk Giant"}
ROCKS = {"Sol Ring", "Arcane Signet", "Simic Signet", "Mind Stone", "Fellwar Stone", "Thought Vessel"}
ENCH_RAMP = {"Exploration", "Burgeoning"}
RAMP_CREATURES = {"Birds of Paradise", "Sakura-Tribe Elder", "Wood Elves", "Lotus Cobra",
                  "Tireless Provisioner", "Springbloom Druid", "Farhaven Elf", "Orcish Lumberjack",
                  "Sylvan Ranger", "Coiling Oracle", "Skyshroud Ranger", "Sakura-Tribe Scout"}
DRAW_ENGINE = {"Rhystic Study", "Mystic Remora", "The One Ring", "Consecrated Sphinx",
               "Tatyova, Benthic Druid", "Nezahal, Primal Tide", "Beast Whisperer", "Guardian Project",
               "Toski, Bearer of Secrets", "Ohran Frostfang", "Edric, Spymaster of Trest", "Tireless Tracker"}
DRAW_SPELLS = {"Fact or Fiction", "Rishkar's Expertise", "Return of the Wildspeaker", "Recurring Insight",
               "Soul's Majesty", "Hunter's Insight", "Pull from Tomorrow", "Brainstorm", "Ponder", "Preordain"}
SINGLE_REMOVAL = {"Pongify", "Rapid Hybridization", "Reality Shift", "Beast Within", "Into the Flood Maw",
                  "Resculpt", "Vapor Snag", "Into the Roil", "Blink of an Eye", "Simic Charm", "Snap",
                  "Unsubstantiate", "Run Away Together", "Aether Channeler", "Venser, Shaper Savant"}
BOARD_WIPE = {"Curse of the Swine", "Whelming Wave", "Aetherize", "Cyclonic Rift", "Evacuation",
              "Flood of Tears", "Perplexing Test", "Devastation Tide", "Aether Gale", "Filter Out",
              "Consuming Tide", "Engulf the Shore", "River's Rebuke"}
ART_ENCH_REMOVAL = {"Reclamation Sage", "Kogla, the Titan Ape", "Titan of Industry", "Bane of Progress",
                    "Woodfall Primus", "Terastodon", "Sylvan Primordial", "Nature's Claim", "Krosan Grip",
                    "Return to Nature", "Force of Vigor", "Seeds of Innocence", "Back to Nature",
                    "Caustic Caterpillar", "Insidious Fungus", "Steel Sabotage"}
COUNTERS = {"Counterspell", "Arcane Denial", "Swan Song", "An Offer You Can't Refuse", "Mana Drain",
            "Fierce Guardianship", "Force of Will", "Negate", "Wash Away", "Dispel", "Spell Pierce",
            "Stubborn Denial", "Annul", "Flare of Denial", "Daze", "Voidslime", "Stifle", "Tale's End",
            "Disallow", "Force of Negation", "Mindbreak Trap", "Pact of Negation", "Mana Leak", "Remand",
            "Reprieve", "Essence Scatter", "Remove Soul", "Flash Freeze", "Hydroblast", "Trickbind"}
# Auras that permanently neuter the enchanted permanent (commander lock: Doom becomes a land / 0/4 Treefolk).
AURA_LOCK = {"Imprisoned in the Moon", "Song of the Dryads", "Lignify", "Kenrith's Transformation",
             "Lignify", "Witness Protection", "Kasmina's Transmutation", "Frogify", "Ichthyomorphosis",
             "Oko's Hospitality"}
# Global activated-ability hosers (stop Doctor Doom's {T} win ability).
ABILITY_HOSERS = {"Cursed Totem", "Damping Matrix"}
ABILITY_COUNTERS = {"Stifle", "Tale's End", "Disallow", "Voidslime", "Trickbind"}
LOCK_NAMES = {"Pithing Needle", "Sorcerous Spyglass", "Phyrexian Revoker"}
COMBO_PIECES = {"Demonic Consultation", "Divining Witch", "Beseech the Mirror", "Beseech the Queen",
                "Demonic Tutor", "Vampiric Tutor", "Grim Tutor", "Cruel Tutor", "Diabolic Tutor",
                "Rhystic Tutor", "Insatiable Avarice", "Mastermind's Acquisition", "Wishclaw Talisman",
                "Scheming Symmetry", "Grim Servant", "Shred Memory", "Mirror of Fate", "Inverter of Truth",
                "Tainted Pact", "Doomsday", "Ad Nauseam", "Necropotence", "Peer into the Abyss",
                "Enter the Infinite", "Laboratory Maniac", "Thassa's Oracle", "Jace, Wielder of Mysteries",
                "Final Fortune", "Last Chance", "Warrior's Oath", "Isochron Scepter", "Dramatic Reversal",
                "Kiki-Jiki, Mirror Breaker", "Splinter Twin", "Exquisite Blood", "Sanguine Bond",
                "Mikaeus, the Unhallowed", "Walking Ballista", "Heliod, Sun-Crowned", "Underworld Breach"}
REANIMATE_NAMES = {"Goryo's Vengeance", "Shallow Grave", "Reanimate", "Animate Dead", "Necromancy",
                   "Dance of the Dead", "Persist", "Malakir Rebirth", "Agadeem's Awakening",
                   "Rescue from the Underworld", "Whip of Erebos", "Back from the Brink",
                   "Splinterfright", "Corpse Dance", "Footsteps of the Goryo"}
TUTORS = {"Demonic Tutor", "Vampiric Tutor", "Grim Tutor", "Cruel Tutor", "Diabolic Tutor", "Rhystic Tutor",
          "Insatiable Avarice", "Mastermind's Acquisition", "Wishclaw Talisman", "Scheming Symmetry",
          "Grim Servant", "Shred Memory", "Beseech the Mirror", "Beseech the Queen", "Demonic Consultation",
          "Divining Witch", "Tainted Pact", "Profane Tutor", "Sidisi, Undead Vizier",
          "Razaketh, the Foulblooded", "Final Parting", "Buried Alive", "Entomb", "Mystical Tutor",
          "Enlightened Tutor", "Worldly Tutor", "Eladamri's Call", "Green Sun's Zenith", "Chord of Calling",
          "Pattern of Rebirth", "Defense of the Heart", "Tooth and Nail", "Sylvan Tutor", "Imperial Seal",
          "Gamble", "Personal Tutor", "Merchant Scroll", "Spellseeker", "Ranger-Captain of Eos",
          "Recruiter of the Guard", "Imperial Recruiter", "Elvish Harbinger", "Goblin Matron",
          "Kuldotha Forgemaster", "Inventor's Fair", "Urza's Saga", "Moonsilver Key", "Fabricate",
          "Whir of Invention", "Reshape", "Tezzeret the Seeker", "Solve the Equation", "Step Through"}
PRIORITY_KILL = {"Doctor Doom, Unrivaled": 30, "Divining Witch": 16, "Winota, Joiner of Forces": 10,
                 "Krenko, Mob Boss": 12, "Krenko, Tin Street Kingpin": 8, "Chulane, Teller of Tales": 6,
                 "Opposition Agent": 14, "Drannith Magistrate": 5, "Grand Abolisher": 4,
                 "Thassa's Oracle": 20, "Laboratory Maniac": 20, "Jace, Wielder of Mysteries": 20,
                 "Mirror of Fate": 10, "Inverter of Truth": 8, "Kiki-Jiki, Mirror Breaker": 12,
                 "Walking Ballista": 12, "Heliod, Sun-Crowned": 10, "Underworld Breach": 10}
ABILITY_DANGER = {"Doctor Doom, Unrivaled": 100, "Divining Witch": 95, "Mirror of Fate": 85,
                  "Krenko, Mob Boss": 50, "Winota, Joiner of Forces": 60, "Krenko, Tin Street Kingpin": 40,
                  "Chulane, Teller of Tales": 22, "Walking Ballista": 60, "Kiki-Jiki, Mirror Breaker": 70,
                  "Heliod, Sun-Crowned": 55, "Isochron Scepter": 40, "Underworld Breach": 30,
                  "Kuldotha Forgemaster": 40, "Goblin Welder": 30, "Thousand-Year Elixir": 20}
EQUIP_HAZARDS = {"Lightning Greaves": 14, "Swiftfoot Boots": 14, "Defense Grid": 12, "Thousand-Year Elixir": 12,
                 "The Soul Stone": 12, "Cursed Totem": 12, "Winter Orb": 12, "Static Orb": 12,
                 "Trinisphere": 12, "Grafdigger's Cage": 10, "Damping Matrix": 12, "Ensnaring Bridge": 10,
                 "Hall of the Bandit Lord": 10, "Cavern of Souls": 4, "Mirror of Fate": 14,
                 "Wishclaw Talisman": 10, "Conqueror's Flail": 12, "The Filigree Sylex": 10,
                 "Vexing Bauble": 8, "Trinisphere": 12}
MAY_DRAW_SOURCES = {"Mystic Remora", "Rhystic Study", "Aesi, Tyrant of Gyre Strait", "Tatyova, Benthic Druid",
                    "Tireless Tracker", "Guardian Project", "Beast Whisperer", "Toski, Bearer of Secrets",
                    "The One Ring", "Nezahal, Primal Tide", "Consecrated Sphinx", "Uro, Titan of Nature's Wrath",
                    "Rampaging Baloths", "Lotus Cobra", "Tireless Provisioner"}
PUMPS = {"Overwhelming Stampede", "Triumph of the Hordes", "End-Raze Forerunners", "Craterhoof Behemoth",
         "Finale of Devastation", "Pathbreaker Ibex"}
BIG_THREATS = {"Scute Swarm", "Avenger of Zendikar", "Rampaging Baloths", "Ancient Greenwarden",
               "Zendikar's Roil", "Koma, Cosmos Serpent", "Hydroid Krasis", "Uro, Titan of Nature's Wrath",
               "Dryad of the Ilysian Grove", "Oracle of Mul Daya", "Azusa, Lost but Seeking",
               "Wayward Swordtooth", "Nyxbloom Ancient", "Seedborn Muse", "Thunderfoot Baloth",
               "Titan of Industry", "Kogla, the Titan Ape", "Sylvan Primordial", "Consecrated Sphinx",
               "Nezahal, Primal Tide", "Tatyova, Benthic Druid", "Tireless Tracker", "Aesi, Tyrant of Gyre Strait",
               "Scavenging Ooze", "Toski, Bearer of Secrets", "Ohran Frostfang", "Aether Channeler",
               "Mystic Snake", "Venser, Shaper Savant", "Reclamation Sage", "Bane of Progress",
               "Woodfall Primus", "Terastodon", "Springheart Nantuko", "Slogurk, the Overslime",
               "Zendikar Resurgent", "The Great Henge", "Guardian Project", "Beast Whisperer"}
VALUABLE_ARTIFACT_ENCH = {"Sol Ring", "Arcane Signet", "Simic Signet", "Rhystic Study", "Mystic Remora",
                          "The One Ring", "Exploration", "Burgeoning", "Zendikar's Roil", "Guardian Project",
                          "Zendikar Resurgent", "The Great Henge", "Tireless Provisioner"}
DEFENSE_CARDS = {"Propaganda", "Crawlspace", "Collective Restraint", "Silent Arbiter", "Web of Inertia",
                 "War Tax", "Fog Bank", "Wall of Blossoms", "Sylvan Caryatid", "Drift of Phantasms",
                 "Wall of Roots", "Koskun Falls", "Windborn Muse", "Norn's Annex"}

REMOVAL_NAMES = SINGLE_REMOVAL | BOARD_WIPE | ART_ENCH_REMOVAL | AURA_LOCK


# ---------------------------------------------------------------- small helpers
def norm_kw(card, kw):
    return sdk.has_keyword(card, kw)


def power_of(card):
    try:
        p = card.get("power")
        return int(p) if p is not None else 0
    except Exception:
        return 0


def toughness_of(card):
    try:
        t = card.get("toughness")
        return int(t) if t is not None else 0
    except Exception:
        return 0


def cmc_of_name(name):
    return meta(name)[0]


def card_view_for(p, obj_id):
    cm = sdk.card_map(p.view)
    return cm.get(obj_id)


def opponents(p):
    return [s for s in p.view["seats"] if s["id"] != p.seat and not s.get("lost")]


def my_battlefield(p):
    return [c for c in p.view.get("battlefield", []) if c.get("controller") == p.seat]


def opp_battlefield(p, opp_id=None):
    return [c for c in p.view.get("battlefield", []) if c.get("controller") != p.seat
            and (opp_id is None or c.get("controller") == opp_id)]


def opp_creatures(p, opp_id=None):
    return [c for c in opp_battlefield(p, opp_id) if is_creature_name(c.get("name", "")) or power_of(c) > 0]


def stack_items(p):
    return p.view.get("stack") or []


def opponent_spells_on_stack(p):
    out = []
    for it in stack_items(p):
        src = it.get("source") or {}
        ctrl = it.get("controller", src.get("controller"))
        if ctrl != p.seat and it.get("isSpell", True):
            out.append(it)
    return out


def stack_targets_me(p, item):
    """Does stack item target me or a permanent I control?"""
    my_ids = {c["id"] for c in my_battlefield(p)}
    for grp in item.get("targets") or []:
        if isinstance(grp, dict):
            grp = [grp]
        for t in grp or []:
            if isinstance(t, dict):
                if t.get("player") == p.seat:
                    return True
                if t.get("object") in my_ids:
                    return True
    return False


def threat_value(card):
    """Rough threat rating of a creature/permanent."""
    nm = card.get("name", "")
    pw = power_of(card)
    cmc = cmc_of_name(nm)
    v = pw * 2 + cmc
    if norm_kw(card, "flying"):
        v += 2
    if card.get("counters"):
        for cnt in card["counters"]:
            try:
                v += 2 * int(cnt[1])
            except Exception:
                pass
    if nm in ("Krenko, Mob Boss", "Krenko, Tin Street Kingpin", "Talrand, Sky Summoner", "Brimaz, King of Oreskos",
              "Thalia's Lieutenant", "Luminarch Aspirant", "Ogre Battledriver", "Legion Loyalist"):
        v += 6
    return v


def is_my_turn(p):
    return p.view.get("active") == p.seat


def step_name(p):
    return (p.view.get("step") or "").lower()


def is_main(p):
    return step_name(p) in ("main1", "main2", "main", "precombatmain", "postcombatmain")


# ---------------------------------------------------------------- mulligan
def handle_mulligan(p):
    d = p.decision
    hand_ids = list(d.get("hand") or [])
    by_id = {c["id"]: c for c in (p.me.get("hand") or [])}
    hand = [by_id.get(i) or {"id": i, "name": ""} for i in hand_ids]
    bottom = int(d.get("bottom", 0))
    taken = int(d.get("taken", 0))
    if bottom >= len(hand_ids):
        return sdk.mulligan(True, hand_ids)
    lands = [c for c in hand if is_land_name(c.get("name", ""))]
    n_land = len(lands)
    cheap = [c for c in hand if cmc_of_name(c.get("name", "")) <= 2 and not is_land_name(c.get("name", ""))]
    ramp = [c for c in hand if c.get("name") in (RAMP_SORC | ROCKS | ENCH_RAMP | RAMP_CREATURES)]
    dorks = [c for c in hand if c.get("name") in ("Birds of Paradise", "Llanowar Elves", "Elvish Mystic", "Sol Ring")]
    good = False
    if 3 <= n_land <= 5:
        good = True
    elif n_land == 2 and (ramp or len(cheap) >= 2 or taken >= 1):
        good = True
    elif n_land == 1 and (dorks or ramp) and len(cheap) >= 1:
        good = True
    elif n_land >= 6 and ramp:
        good = True
    if taken >= 3:
        good = True
    if not good:
        return sdk.mulligan(False, [])

    def badness(c):
        nm = c.get("name", "")
        cmc = cmc_of_name(nm)
        if is_land_name(nm):
            return 1
        score = cmc * 2
        if nm in (RAMP_SORC | ROCKS | ENCH_RAMP | RAMP_CREATURES | DRAW_ENGINE | DRAW_SPELLS):
            score -= 8
        if nm in COUNTERS:
            score += 3
        return score

    if bottom > 0:
        ordered = sorted(hand_ids, key=lambda i: badness(by_id.get(i, {"name": ""})), reverse=True)
        bottom_ids = ordered[:bottom]
    else:
        bottom_ids = []
    return sdk.mulligan(True, bottom_ids)


# ---------------------------------------------------------------- land play
def land_play_score(p, card):
    nm = card.get("name", "")
    if nm in FETCH_LANDS:
        return 95
    if nm == "Breeding Pool":
        return 92
    if nm == "Command Tower":
        return 90
    if nm in ("Hinterland Harbor", "Botanical Sanctum", "Rejuvenating Springs", "Yavimaya Coast"):
        return 85
    if nm in ("Forest", "Island"):
        bf = my_battlefield(p)
        forests = sum(1 for c in bf if c.get("name") == "Forest")
        islands = sum(1 for c in bf if c.get("name") == "Island")
        if nm == "Forest":
            return 80 if forests <= islands else 72
        return 80 if islands <= forests else 72
    if nm in ("Flooded Grove",):
        return 70
    if nm in TAPPED_DUALS:
        return 55
    if nm in UTILITY_LANDS:
        return 40
    return 60


def handle_play_land(p, lands):
    def key(a):
        c = card_view_for(p, a["card"]) or {}
        return land_play_score(p, c)
    return max(lands, key=key)


# ---------------------------------------------------------------- counterspell logic
def seat_of(p, seat_id):
    for s in p.view.get("seats", []):
        if s.get("id") == seat_id:
            return s
    return None


def counter_target_value(p, item):
    src = item.get("source") or {}
    nm = src.get("name", "")
    cmc = cmc_of_name(nm)
    if not nm:
        return 0
    val = cmc * 2
    if is_creature_name(nm):
        val += power_of(src)
    if stack_targets_me(p, item):
        val += 10
    if nm in BIG_THREATS or nm in DRAW_ENGINE:
        val += 5
    if nm in COMBO_PIECES:
        val += 45
    if nm in REANIMATE_NAMES:
        # Goryo's Vengeance / Shallow Grave / Reanimate etc. bring back Doctor Doom for a hasty win.
        val += 40
        for s in p.view.get("seats", []):
            if s.get("id") == p.seat or s.get("lost"):
                continue
            for gc in (s.get("graveyard") or []):
                gnm = gc.get("name", "") if isinstance(gc, dict) else ""
                if gnm in ("Doctor Doom, Unrivaled", "Divining Witch", "Mirror of Fate", "Inverter of Truth"):
                    val += 40
                elif gnm and ("win the game" in (meta(gnm)[3] or "").lower()):
                    val += 40
            if val >= 100:
                break
    if nm in TUTORS:
        val += 30
    if nm in PRIORITY_KILL:
        val += 25
    txt = (meta(nm)[3] or "").lower()
    if "win the game" in txt:
        val += 50
    ctrl = item.get("controller", src.get("controller"))
    st = seat_of(p, ctrl)
    if st is not None:
        lib = st.get("libraryCount")
        if isinstance(lib, int) and lib <= 6:
            val += 30
    return val


def _is_ability_item(it):
    """True if the stack item looks like an activated/triggered ability rather than a spell."""
    if not isinstance(it, dict):
        return False
    if it.get("isSpell") is False:
        return True
    for k in ("ability", "abilityText", "abilityKind", "abilityIndex", "isAbility"):
        if k in it:
            return True
    return False


def _stack_item_index(p):
    idx = {}
    for it in stack_items(p):
        if not isinstance(it, dict):
            continue
        src = it.get("source") or {}
        if "id" in it:
            idx[it["id"]] = it
        if isinstance(src, dict) and "id" in src:
            idx[src["id"]] = it
    return idx


def stack_item_danger(p, item):
    """Danger rating for an opponent stack item (spell or ability)."""
    src = item.get("source") or {}
    nm = src.get("name", "")
    ctrl = item.get("controller", src.get("controller"))
    if ctrl == p.seat or not nm:
        return 0
    if not _is_ability_item(item):
        return counter_target_value(p, item)
    val = ABILITY_DANGER.get(nm, 0)
    txt = (meta(nm)[3] or "").lower()
    if "win the game" in txt and nm != "Chulane, Teller of Tales":
        val = max(val, 95)
    st = seat_of(p, ctrl)
    if nm == "Doctor Doom, Unrivaled":
        lib = st.get("libraryCount") if st is not None else None
        # The tap ability is the win: its controller can respond with Demonic Consultation / Tainted Pact
        # (or Divining Witch) to empty their library while the ability is on the stack, so ALWAYS answer it.
        if isinstance(lib, int) and lib <= 1:
            val = 100
        elif isinstance(lib, int) and lib <= 20:
            val = 98
        else:
            val = 80
    if nm == "Marvin, Murderous Mimic":
        # Marvin copies the activated abilities of creatures its controller controls (incl. Doom's tap).
        for c in p.view.get("battlefield", []):
            if c.get("controller") == ctrl and c.get("name") == "Doctor Doom, Unrivaled":
                val = 98
                break
        else:
            val = max(val, 30)
    if st is not None:
        lib = st.get("libraryCount")
        if isinstance(lib, int) and lib <= 2 and nm not in ("Sakura-Tribe Elder", "Doctor Doom, Unrivaled"):
            val = max(val, 80)
    return val


def choose_counter_action(p, casts, ctx=None):
    """Pick a counterspell / ability-counter cast action if a worthwhile opponent stack item is on the stack."""
    idx = _stack_item_index(p)
    if not idx:
        return None
    # Do not stack a second counterspell on a stack item that one of my counterspells already targets.
    already = set()
    for it in stack_items(p):
        if not isinstance(it, dict):
            continue
        src0 = it.get("source") or {}
        if it.get("controller", src0.get("controller")) != p.seat:
            continue
        if src0.get("name", "") not in COUNTERS:
            continue
        for grp in (it.get("targets") or []):
            if isinstance(grp, dict):
                grp = [grp]
            for t in (grp or []):
                if isinstance(t, dict) and t.get("object") is not None:
                    already.add(t.get("object"))
    candidates = []
    for a in casts:
        c = card_view_for(p, a["card"]) or {}
        nm = c.get("name", "")
        if nm not in COUNTERS:
            continue
        tg = sdk.action_targets(a)
        for t in tg:
            if not isinstance(t, dict):
                continue
            oid = t.get("object")
            if oid in already:
                continue
            it = idx.get(oid)
            if it is None:
                continue
            src = it.get("source") or {}
            ctrl = it.get("controller", src.get("controller"))
            if ctrl == p.seat:
                continue
            v = stack_item_danger(p, it)
            if _is_ability_item(it):
                if v >= 45:
                    candidates.append((v + 1, a))
            else:
                if v >= 8 or (stack_targets_me(p, it) and v >= 6):
                    candidates.append((v, a))
    if not candidates:
        return None
    candidates.sort(key=lambda x: -x[0])
    return candidates[0][1]


# ---------------------------------------------------------------- cast logic
def count_creatures(p, seat=None):
    if seat is None:
        seat = p.seat
    return sum(1 for c in p.view.get("battlefield", []) if c.get("controller") == seat
               and (is_creature_name(c.get("name", "")) or power_of(c) > 0))


def total_power(p, seat=None):
    if seat is None:
        seat = p.seat
    return sum(power_of(c) for c in p.view.get("battlefield", []) if c.get("controller") == seat)


def has_lethal_attack(p):
    """Can my creatures deal lethal to any opponent this turn (very rough)?"""
    my = [c for c in my_battlefield(p) if (is_creature_name(c.get("name", "")) or power_of(c) > 0)
          and not c.get("tapped")]
    my_pow = sum(power_of(c) for c in my)
    if my_pow <= 0:
        return False
    for o in opponents(p):
        life = o.get("life", 40)
        blockers = [c for c in opp_creatures(p, o["id"]) if not c.get("tapped")]
        block_tough = sum(toughness_of(b) for b in blockers)
        if my_pow - block_tough >= life:
            return True
    return False


def removal_target_value(card):
    nm = card.get("name", "")
    v = power_of(card) * 2 + cmc_of_name(nm)
    v += PRIORITY_KILL.get(nm, 0)
    if norm_kw(card, "indestructible") or norm_kw(card, "hexproof") or norm_kw(card, "shroud"):
        v -= 5
    if norm_kw(card, "ward"):
        v -= 2
    if card.get("counters"):
        for cnt in card["counters"]:
            try:
                v += int(cnt[1])
            except Exception:
                pass
    return v


def artifact_threat_value(card):
    """Value of blowing up an opponent's non-creature artifact/enchantment (0 if not worthwhile)."""
    nm = card.get("name", "")
    if nm in EQUIP_HAZARDS:
        return EQUIP_HAZARDS[nm]
    t = meta(nm)[1]
    if "Creature" in t:
        return 0
    return 0


def has_nonmana_activated_ability(txt):
    """True if oracle text has an activated ability that is not just a mana ability."""
    low = (txt or "").lower()
    if ":" not in low:
        return False
    import re as _re
    # split into lines and look for any "cost: effect" line that is not "add mana"
    for line in low.split("\n"):
        if ":" not in line:
            continue
        cost, _, eff = line.partition(":")
        if "{" not in cost and "sacrifice" not in cost and "discard" not in cost and "tap" not in cost:
            continue
        eff_s = eff.strip()
        if _re.match(r"add\b", eff_s) or _re.match(r"add ", eff_s):
            continue
        return True
    return False


def best_lock_name(p):
    """Best card name to lock with Pithing Needle / Sorcerous Spyglass / Phyrexian Revoker."""
    names = {}
    for s in p.view.get("seats", []):
        if s.get("id") == p.seat or s.get("lost"):
            continue
        for c in (s.get("command") or []):
            nm = c.get("name", "") if isinstance(c, dict) else ""
            if nm:
                names[nm] = names.get(nm, 0) + 12
        for zone in ("graveyard", "exile", "knownHand"):
            for c in (s.get(zone) or []):
                nm = c.get("name", "") if isinstance(c, dict) else ""
                if nm:
                    names[nm] = names.get(nm, 0) + 4
    for c in p.view.get("battlefield", []):
        if c.get("controller") == p.seat:
            continue
        nm = c.get("name", "")
        if nm:
            names[nm] = names.get(nm, 0) + 8
    best, bestv = None, 0
    for nm, v in names.items():
        cmc, types, mc, txt = meta(nm)
        if not txt or "Land" in types:
            continue
        low = txt.lower()
        if ":" not in low:
            continue
        # needs a real non-mana activated ability (skip mana dorks / rocks)
        if nm != "Doctor Doom, Unrivaled" and not has_nonmana_activated_ability(txt):
            continue
        sc = v
        if nm == "Doctor Doom, Unrivaled":
            sc += 25
        if "win the game" in low:
            sc += 20
        if "create" in low and "token" in low:
            sc += 3
        if "Creature" in types:
            sc += 2
        if "Legendary" in types:
            sc += 1
        if sc > bestv:
            bestv, best = sc, nm
    return best


def has_lock_in_play(p):
    return any(c.get("name") in LOCK_NAMES for c in my_battlefield(p))


def cast_score(p, a, name, ctx):
    """Return a priority score (higher first) or None to skip."""
    choices = a.get("choices") or {}
    my_turn = ctx["my_turn"]
    my_lands = ctx["my_lands"]
    hand_count = len(p.me.get("hand") or [])
    stack_opp = ctx["opp_stack"]
    cmc = cmc_of_name(name)
    if name in ctx.get("commanders", ()) and my_turn:
        return 96
    if name in LOCK_NAMES:
        if not my_turn:
            return None
        if has_lock_in_play(p):
            return None
        if ctx.get("lock_name"):
            if name == "Phyrexian Revoker":
                return 80 - cmc * 0.5
            return 91 - cmc * 0.5
        if name == "Phyrexian Revoker":
            return 52 - cmc * 0.5
        return None
    if name in DEFENSE_CARDS:
        if not my_turn:
            return None
        opp_cre_count = sum(len(opp_creatures(p, o["id"])) for o in opponents(p))
        if opp_cre_count >= 2:
            return 84 - cmc * 0.2
        return 50 - cmc
    if name in COUNTERS:
        return None  # handled separately
    if name == "Growth Spiral" and not my_turn:
        if step_name(p) in ("end", "endstep", "endstepbegin"):
            if any(is_land_name(c.get("name", "")) for c in (p.me.get("hand") or [])):
                return 40
        return None
    if name in RAMP_SORC or name in ROCKS or name in ENCH_RAMP or name in RAMP_CREATURES:
        if not my_turn:
            return None
        if my_lands >= 14 and name in RAMP_SORC:
            return None
        return 80 - cmc
    if name in DRAW_ENGINE:
        return 78 - cmc * 0.5 if my_turn else None
    if name in DRAW_SPELLS:
        is_end_step = (not my_turn) and step_name(p) in ("end", "endstep", "endstepbegin")
        if not my_turn and name not in ("Return of the Wildspeaker", "Fact or Fiction") and not is_end_step:
            return None
        if name == "Return of the Wildspeaker":
            modes = choices.get("modes") or []
            big = ctx["max_power"]
            if 1 in modes and 0 not in modes:
                if my_turn and (ctx["lethal"] or (ctx["my_cre_count"] >= 4 and ctx["my_power"] >= 10)):
                    return 76
                return None
            if big >= 4 and (my_turn or is_end_step):
                return 70
            return None
        if name == "Rishkar's Expertise":
            if my_turn and ctx["max_power"] >= 4:
                return 72
            return None
        if name == "Fact or Fiction":
            if my_turn or is_end_step:
                return 70
            return None
        if not my_turn:
            return None
        if hand_count <= 2:
            return 60
        return 40
    if name == "Growth Spiral" and not my_turn:
        if step_name(p) in ("end", "endstep", "endstepbegin"):
            if any(is_land_name(c.get("name", "")) for c in (p.me.get("hand") or [])):
                return 40
        return None
    if name in AURA_LOCK:
        if not my_turn:
            return None
        tg = sdk.action_targets(a)
        best = 0
        for t in tg:
            if not isinstance(t, dict):
                continue
            c = card_view_for(p, t.get("object"))
            if c and c.get("controller") != p.seat:
                cnm = c.get("name", "")
                if is_creature_name(cnm) or power_of(c) > 0:
                    best = max(best, removal_target_value(c))
                elif name in ("Imprisoned in the Moon", "Song of the Dryads") and not is_land_name(cnm):
                    best = max(best, cmc_of_name(cnm) * 2)
        if best >= 8:
            return 72 + min(best, 20) * 0.5
        return None
    if name in ("Grafdigger's Cage",):
        if not my_turn:
            return None
        if any(c.get("name") == name for c in my_battlefield(p)):
            return None
        return 83 - cmc * 0.5
    if name in ABILITY_HOSERS:
        if not my_turn:
            return None
        if any(c.get("name") == name for c in my_battlefield(p)):
            return None
        if ctx.get("lock_name"):
            return 89 - cmc * 0.5
        if any(c.get("name") in LOCK_NAMES for c in my_battlefield(p)):
            return None
        return 30 - cmc
    if name in SINGLE_REMOVAL:
        if not my_turn and not (ctx["threatened"] or ctx.get("urgent_kill") or ctx.get("combo_on_stack")
                                or step_name(p) in ("end", "endstep", "endstepbegin", "declareBlockers", "combatDamage")):
            return None
        tg = sdk.action_targets(a)
        best = 0
        urgent = False
        for t in tg:
            if not isinstance(t, dict):
                continue
            oid = t.get("object")
            c = card_view_for(p, oid)
            if c and c.get("controller") != p.seat:
                cnm = c.get("name", "")
                if is_creature_name(cnm) or power_of(c) > 0:
                    best = max(best, removal_target_value(c))
                    if cnm in PRIORITY_KILL:
                        urgent = True
                elif name in ("Resculpt", "Beast Within", "Boseiju, Who Endures"):
                    best = max(best, artifact_threat_value(c))
        if best <= 0:
            return None
        if best >= 8 or (ctx["threatened"] and best >= 5):
            return 50 + min(best, 20) * 0.5 + (26 if urgent else 0)
        return None
    if name in ("Curse of the Swine",):
        if not my_turn:
            return None
        tg = sdk.action_targets(a)
        best = 0
        cnt = 0
        for t in tg:
            c = card_view_for(p, t.get("object"))
            if c and c.get("controller") != p.seat:
                cnt += 1
                best = max(best, removal_target_value(c))
        x = choices.get("x") or 0
        if cnt >= 1 and best >= 8 and x >= 1:
            return 55 + min(best, 20) * 0.5
        return None
    if name in ("Whelming Wave",):
        if not my_turn:
            return None
        my_cre = count_creatures(p)
        opp_tot = sum(count_creatures(p, o["id"]) for o in opponents(p))
        if opp_tot >= my_cre + 3 and opp_tot >= 4:
            return 65
        return None
    if name in ("Aetherize",):
        if my_turn:
            return None
        if step_name(p) not in ("declareAttackers", "declareBlockers", "combatDamage"):
            return None
        active = p.view.get("active")
        tapped_opp = [c for c in p.view.get("battlefield", [])
                      if c.get("controller") == active and c.get("tapped") and (is_creature_name(c.get("name", "")) or power_of(c) > 0)]
        tp = sum(power_of(c) for c in tapped_opp)
        if len(tapped_opp) >= 2 and tp >= 4 and (p.me.get("life", 40) <= 26 or tp >= 8):
            return 95
        return None
    if name in ("Cyclonic Rift",):
        modes = choices.get("modes") or []
        overload = 1 in modes or choices.get("alt") == "overload"
        if overload:
            opp_perm = len(opp_battlefield(p))
            if opp_perm >= 6 or (opp_perm >= 4 and (ctx["threatened"] or p.me.get("life", 40) <= 20)):
                return 88
            return None
        if not my_turn or ctx["threatened"]:
            tg = sdk.action_targets(a)
            best = 0
            for t in tg:
                c = card_view_for(p, t.get("object"))
                if c and c.get("controller") != p.seat:
                    if is_creature_name(c.get("name", "")) or power_of(c) > 0:
                        best = max(best, threat_value(c))
                    else:
                        best = max(best, cmc_of_name(c.get("name", "")) * 2)
            if best >= 9 or (ctx["threatened"] and best >= 6):
                return 60
        return None
    if name in ("Titan of Industry", "Kogla, the Titan Ape", "Reclamation Sage", "Bane of Progress",
                "Woodfall Primus", "Terastodon", "Sylvan Primordial", "Aether Channeler", "Venser, Shaper Savant", "Mystic Snake"):
        if name in ("Venser, Shaper Savant", "Mystic Snake"):
            if stack_opp:
                return 74
            if not my_turn:
                return None
        if not my_turn and name in ("Titan of Industry", "Kogla, the Titan Ape", "Reclamation Sage",
                                    "Bane of Progress", "Woodfall Primus", "Terastodon", "Sylvan Primordial"):
            return None
        if name in ("Titan of Industry", "Kogla, the Titan Ape", "Reclamation Sage"):
            tg = sdk.action_targets(a)
            if name == "Reclamation Sage":
                if not tg:
                    return None
                ok = any((card_view_for(p, t.get("object")) or {}).get("controller") != p.seat for t in tg)
                if not ok:
                    return None
            if name == "Titan of Industry":
                return 70
            return 66
        return 64 - cmc * 0.5
    if name in PUMPS:
        if not my_turn:
            return None
        if ctx["lethal"] or (ctx["my_cre_count"] >= 4 and ctx["my_power"] >= 10):
            return 90
        if name in ("Craterhoof Behemoth", "End-Raze Forerunners") and ctx["my_cre_count"] >= 3:
            return 75
        return None
    if name in BIG_THREATS:
        return 68 - cmc * 0.5 if my_turn else None
    if is_creature_name(name):
        return 55 - cmc * 0.5 if my_turn else None
    if is_land_name(name):
        return None
    if my_turn:
        return 45 - cmc * 0.5
    return None


def pick_cast_action(p, casts, ctx):
    ctr = choose_counter_action(p, casts, ctx)
    if ctr is not None:
        return ctr
    best = None
    best_score = None
    for a in casts:
        c = card_view_for(p, a["card"]) or {}
        name = c.get("name", "")
        if name in COUNTERS:
            continue
        sc = cast_score(p, a, name, ctx)
        if sc is None:
            continue
        ch = a.get("choices") or {}
        if ch.get("x"):
            sc += min(ch["x"], 10) * 0.1
        if best_score is None or sc > best_score:
            best_score = sc
            best = a
    return best


# ---------------------------------------------------------------- activated abilities
CLUE_NAMES = {"Clue"}


def handle_activation(p, acts, ctx):
    my_turn = ctx["my_turn"]
    step = step_name(p)
    best = None
    best_score = 0
    for a in acts:
        src = card_view_for(p, a.get("source")) or {}
        nm = src.get("name", "")
        if not nm:
            continue
        sc = 0
        if nm in FETCH_LANDS:
            if my_turn and is_main(p):
                sc = 60
            elif not my_turn and step in ("end", "endstep"):
                sc = 50
            elif not my_turn and step in ("upkeep", "draw"):
                sc = 20
        elif nm == "Sakura-Tribe Elder":
            if not my_turn and step in ("end", "endstep"):
                sc = 45
            elif my_turn and is_main(p):
                sc = 30
        elif nm == "Scavenging Ooze":
            tg = sdk.action_targets(a)
            if tg:
                gy = sum(len(s.get("graveyard") or []) for s in p.view["seats"])
                if gy > 0 and (not my_turn or ctx["spare_mana"] >= 2):
                    sc = 25 if not my_turn else 15
                    if ctx.get("ooze_uses", 0) >= 6:
                        sc = 0
        elif nm == "Tireless Tracker" or nm in CLUE_NAMES:
            lib = p.me.get("libraryCount")
            if isinstance(lib, int) and lib <= 2:
                sc = 0
            elif not my_turn and step in ("end", "endstep"):
                sc = 35
            elif my_turn and ctx["spare_mana"] >= 2:
                sc = 10
        elif nm == "Boseiju, Who Endures":
            tg = sdk.action_targets(a)
            for t in tg:
                c = card_view_for(p, t.get("object"))
                if c and c.get("controller") != p.seat:
                    sc = 70
        elif nm == "Otawara, Soaring City":
            tg = sdk.action_targets(a)
            bestv = 0
            for t in tg:
                c = card_view_for(p, t.get("object"))
                if c and c.get("controller") != p.seat:
                    if is_creature_name(c.get("name", "")) or power_of(c) > 0:
                        bestv = max(bestv, threat_value(c))
                    else:
                        bestv = max(bestv, cmc_of_name(c.get("name", "")) * 2)
            if bestv >= 10:
                sc = 65
        elif nm == "The One Ring":
            if my_turn and step in ("main1", "main2") and not src.get("tapped") and ctx.get("ring_uses", 0) < 1:
                sc = 40
        if sc > best_score:
            best_score = sc
            best = a
    return best


# ---------------------------------------------------------------- pick handlers
def handle_pick_cards(p):
    d = p.decision
    purpose = p.purpose or d.get("purpose")
    opts = p.options if isinstance(p.options, list) else []
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    if not opts or mx <= 0:
        return p.pick(range(mn))
    cm = sdk.card_map(p.view)
    hand_ids = {c["id"] for c in (p.me.get("hand") or [])}
    opt_ids = [o for o in opts if isinstance(o, int)]
    is_hand_pick = bool(opt_ids) and all(o in hand_ids for o in opt_ids)
    if is_hand_pick:
        def bad(o):
            c = cm.get(o, {})
            nm = c.get("name", "")
            cmc = cmc_of_name(nm)
            if is_land_name(nm):
                bf_lands = sum(1 for x in my_battlefield(p) if is_land_name(x.get("name", "")))
                if bf_lands >= 8:
                    return 30
                return 10
            s = cmc * 2
            if nm in (RAMP_SORC | ROCKS | ENCH_RAMP | RAMP_CREATURES | DRAW_ENGINE | DRAW_SPELLS | COUNTERS):
                s -= 12
            if nm in BIG_THREATS:
                s -= 6
            return s
        ordered = sorted(range(len(opts)), key=lambda i: bad(opts[i]), reverse=True)
        n = max(mn, min(mx, 1 if purpose in ("discard", "cleanupDiscard") else mn))
        n = max(mn, min(mx, n))
        return p.pick(ordered[:n])
    if purpose == "search":
        def good(o):
            c = cm.get(o, {})
            nm = c.get("name", "")
            cmc = cmc_of_name(nm)
            if is_land_name(nm):
                if nm in ("Breeding Pool", "Command Tower"):
                    return 100
                if nm in ("Forest", "Island"):
                    return 90
                if nm in FETCH_LANDS:
                    return 85
                if nm in UNTAPPED_DUALS:
                    return 80
                if nm in ("Mountain", "Plains", "Swamp"):
                    return 10
                return 60
            return 50 - cmc * 2
        ordered = sorted(range(len(opts)), key=lambda i: good(opts[i]), reverse=True)
        n = min(mx, max(mn, 1))
        n = max(mn, min(mx, n))
        return p.pick(ordered[:n])
    n = max(mn, min(mx, mn))
    return p.pick(range(n))


def handle_pick_targets(p):
    d = p.decision
    opts = p.options if isinstance(p.options, list) else []
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    if not opts or mx <= 0:
        return p.pick(range(mn))
    cm = sdk.card_map(p.view)
    src = cm.get(d.get("source")) or {}
    src_name = src.get("name", "")
    stack_ids = {it["source"]["id"]: it for it in stack_items(p) if it.get("source")}

    def score(i):
        t = opts[i]
        if not isinstance(t, dict):
            return 0
        if "object" in t:
            oid = t["object"]
            c = cm.get(oid)
            if oid in stack_ids:
                it = stack_ids[oid]
                ctrl = it.get("controller", (it.get("source") or {}).get("controller"))
                if ctrl != p.seat:
                    return 100 + counter_target_value(p, it)
                return -100
            if c is None:
                return 0
            ctrl = c.get("controller")
            if src_name in COUNTERS or src_name in ("Venser, Shaper Savant", "Mystic Snake"):
                return 100 if ctrl != p.seat else -50
            if src_name in REMOVAL_NAMES or src_name in ("Otawara, Soaring City", "Boseiju, Who Endures", "Scavenging Ooze"):
                if ctrl != p.seat:
                    if src_name in AURA_LOCK and is_land_name(c.get("name", "")):
                        return 1
                    if is_creature_name(c.get("name", "")) or power_of(c) > 0:
                        return 50 + removal_target_value(c)
                    return 50 + cmc_of_name(c.get("name", ""))
                return -50
            if ctrl == p.seat:
                return 10 + power_of(c) * 2 + cmc_of_name(c.get("name", ""))
            return 1
        if "player" in t:
            pid = t["player"]
            if pid == p.seat:
                return 20
            seat = next((s for s in p.view["seats"] if s["id"] == pid), None)
            if seat is None:
                return 0
            return 100 - seat.get("life", 40)
        return 0

    ordered = sorted(range(len(opts)), key=lambda i: score(i), reverse=True)
    if mn == 0 and score(ordered[0]) < 0:
        return p.pick([])
    n = max(mn, min(mx, mx if mn == 0 else mn))
    if mn == 0:
        n = 1
    return p.pick(ordered[:n])


def handle_pick_options(p):
    d = p.decision
    opts = p.options if isinstance(p.options, list) else []
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    if not opts or mx <= 0:
        return p.pick(range(mn))
    cm = sdk.card_map(p.view)
    src = cm.get(d.get("source")) or {}
    src_name = src.get("name", "")

    def val(i):
        o = opts[i]
        if not isinstance(o, dict):
            return 0
        k = o.get("kind")
        v = o.get("value")
        if k == "yes":
            lib = p.me.get("libraryCount")
            if isinstance(lib, int) and lib <= 2 and src_name in MAY_DRAW_SOURCES:
                return 1
            return 100
        if k == "no":
            return 1
        if k == "destination":
            if isinstance(v, dict) and v.get("zone") == "command":
                return 100
            return 5
        if k == "mode":
            if src_name == "Titan of Industry":
                if v in (0, 2):
                    return 90
                if v == 3:
                    return 60
                return 10
            return 50 - i
        if k == "color":
            return 50
        if k == "player":
            return 100 if v == p.seat else 10
        if k == "cardName":
            if isinstance(v, str) and v == "Doctor Doom, Unrivaled":
                return 100
            return 50
        return 10 - i

    ordered = sorted(range(len(opts)), key=lambda i: val(i), reverse=True)
    n = max(mn, min(mx, 1 if mx >= 1 else mx))
    n = max(mn, min(mx, n))
    return p.pick(ordered[:n])


def handle_pick_number(p):
    d = p.decision
    mn, mx = int(d.get("min", 0)), int(d.get("max", 0))
    purpose = p.purpose or d.get("purpose")
    if purpose in ("x", "X", "xCost") and mx > mn:
        return sdk.number(mx)
    return sdk.number(mn)


def handle_arrange(p):
    d = p.decision
    cards = list(d.get("cards") or [])
    piles = d.get("piles") or ["libraryTop", "libraryBottom"]
    if len(piles) == 1 or len(cards) <= 1:
        return sdk.arrange([cards] + [[] for _ in piles[1:]])
    cm = sdk.card_map(p.view)
    keep, bottom = [], []
    bf_lands = sum(1 for x in my_battlefield(p) if is_land_name(x.get("name", "")))
    for cid in cards:
        c = cm.get(cid) or {}
        nm = c.get("name", "")
        if not nm:
            keep.append(cid)
            continue
        cmc = cmc_of_name(nm)
        if is_land_name(nm):
            keep.append(cid)
        elif cmc <= 3 or nm in (RAMP_SORC | ROCKS | ENCH_RAMP | RAMP_CREATURES | DRAW_ENGINE | DRAW_SPELLS):
            keep.append(cid)
        elif cmc >= 6 and bf_lands < 6:
            bottom.append(cid)
        else:
            keep.append(cid)
    if len(piles) == 2:
        return sdk.arrange([keep, bottom])
    out = [keep] + [[] for _ in piles[1:]]
    out[1] = bottom
    return sdk.arrange(out)


def handle_allocate(p):
    d = p.decision
    try:
        return sdk.allocate(d["suggested"])
    except Exception:
        return sdk.allocate([0] * len(d.get("spec") or d.get("suggested") or [0]))


def _word_in(needle, hay):
    """Whole-word (case-insensitive) containment test."""
    if not needle or not hay:
        return False
    import re as _re
    return _re.search(r"(?<![A-Za-z])" + _re.escape(str(needle)) + r"(?![A-Za-z])", hay, _re.I) is not None


def _name_satisfies(filter_obj, name):
    """Check a card name against a structured nameCard filter (alts of props)."""
    if filter_obj is None:
        return True
    cmc, types, mc, txt = meta(name)
    if not types and not txt:
        return False
    alts = filter_obj
    if isinstance(filter_obj, dict) and "alts" in filter_obj:
        alts = filter_obj.get("alts") or []
    if isinstance(alts, dict):
        alts = [alts]
    if not isinstance(alts, list) or not alts:
        return True
    for alt in alts:
        if isinstance(alt, str):
            alt = {"base": alt, "props": []}
        if not isinstance(alt, dict):
            continue
        ok = True
        props = alt.get("props") or []
        if isinstance(props, dict):
            props = [props]
        for pr in props:
            if not isinstance(pr, dict):
                continue
            for k, v in pr.items():
                kl = str(k).lower()
                vs = str(v)
                if kl in ("nontype", "nonsupertype", "nonsubtype", "noncardtype"):
                    if _word_in(vs, types):
                        ok = False
                elif kl in ("type", "supertype", "subtype", "cardtype"):
                    if not _word_in(vs, types):
                        ok = False
                elif kl == "name":
                    if vs.lower() != name.lower():
                        ok = False
                elif kl == "nonname":
                    if vs.lower() == name.lower():
                        ok = False
                elif kl in ("color", "noncolor", "coloridentity", "noncoloridentity"):
                    # colors unknown at runtime; be permissive unless a non-color is required
                    pass
                elif kl in ("text", "rules"):
                    if str(vs).lower() not in (txt or "").lower():
                        ok = False
        if ok:
            return True
    return False


NAMECARD_POOL = ["Scavenging Ooze", "Counterspell", "Sol Ring", "Llanowar Elves", "Birds of Paradise",
                 "Island", "Forest", "Plains", "Mountain", "Swamp", "Opt", "Grizzly Bears"]


def handle_name_card(p):
    d = p.decision
    flt = d.get("filter")
    lock = None
    try:
        lock = best_lock_name(p)
    except Exception:
        lock = None
    # Structured filter: try the lock name first (Doctor Doom etc.), then a pool of real cards.
    if isinstance(flt, (dict, list)) or flt is None:
        cands = ([lock] if lock else []) + NAMECARD_POOL
        for nm in cands:
            if not nm:
                continue
            try:
                if _name_satisfies(flt, nm):
                    return sdk.name_card(nm)
            except Exception:
                continue
        # last resort: a card that exists in the catalog
        return sdk.name_card(lock or "Scavenging Ooze")
    # String filter fallback (older/simple formats).
    try:
        s = flt.lower() if isinstance(flt, str) else json.dumps(flt).lower()
    except Exception:
        s = ""
    forbids_land = ("nonland" in s or "non-land" in s or "non land" in s or "nontype" in s and "land" in s
                    or ("land" in s and any(k in s for k in ("not", "exclud", "except", "without", "-land"))))
    specific = any(k in s for k in ("instant", "sorcery", "artifact", "enchantment", "planeswalker", "battle"))
    name = None
    if lock and (not specific or "creature" in s) and not (forbids_land and is_land_name(lock)):
        name = lock
    if not name:
        if "creature" in s:
            name = "Scavenging Ooze"
        elif "instant" in s or "sorcery" in s:
            name = "Counterspell"
        elif "artifact" in s or "enchantment" in s:
            name = "Sol Ring"
        elif forbids_land:
            name = "Scavenging Ooze"
        else:
            name = "Forest"
    return sdk.name_card(name)


# ---------------------------------------------------------------- combat
def must_attack(card):
    """True if the creature is required to attack this combat when able."""
    t = (meta(card.get("name", ""))[3] or "").lower()
    return ("attacks each combat if able" in t or "attacks each turn if able" in t
            or "attacks or blocks each combat if able" in t or "goaded" in t)


def must_block(card):
    t = (meta(card.get("name", ""))[3] or "").lower()
    return ("blocks each combat if able" in t or "attacks or blocks each combat if able" in t)


ATTACK_TAX_NAMES = {"Propaganda": 2, "Ghostly Prison": 2, "Windborn Muse": 2, "Koskun Falls": 2,
                    "War Tax": 2, "Norn's Annex": 2, "Baird, Steward of Argive": 1}


def attack_tax(p, defender_id):
    """Return (per_attacker_tax, max_attackers) imposed by the defender's permanents."""
    bf = p.view.get("battlefield", [])
    tax = 0
    max_att = 99
    opp_perm = [c for c in bf if c.get("controller") == defender_id]
    basic_types = set()
    for c in opp_perm:
        nm = c.get("name", "")
        t = meta(nm)[1]
        if "Land" in t:
            for bt in ("Plains", "Island", "Swamp", "Mountain", "Forest"):
                if bt in t:
                    basic_types.add(bt)
            if nm in ("Plains", "Island", "Swamp", "Mountain", "Forest"):
                basic_types.add(nm)
    ench_count = sum(1 for c in opp_perm if "Enchantment" in meta(c.get("name", ""))[1])
    for c in opp_perm:
        nm = c.get("name", "")
        if nm in ATTACK_TAX_NAMES:
            tax += ATTACK_TAX_NAMES[nm]
        elif nm == "Collective Restraint":
            tax += max(1, len(basic_types))
        elif nm == "Sphere of Safety":
            tax += ench_count
        elif nm == "Crawlspace":
            max_att = min(max_att, 2)
        elif nm == "Silent Arbiter":
            max_att = min(max_att, 1)
    return tax, max_att


def available_attack_mana(p):
    """Conservative estimate of untapped mana available to pay attack costs."""
    m = 0
    try:
        m += sum(int(x) for x in (p.me.get("manaPool") or []) if isinstance(x, (int, float)))
    except Exception:
        pass
    for c in my_battlefield(p):
        if c.get("tapped"):
            continue
        nm = c.get("name", "")
        t = meta(nm)[1]
        if "Land" in t:
            m += 1
        elif nm == "Sol Ring":
            m += 2
        elif nm in ("Arcane Signet", "Simic Signet", "Mind Stone", "Fellwar Stone", "Thought Vessel",
                    "Prismatic Lens", "Everflowing Chalice", "Worn Powerstone", "Thran Dynamo", "Gilded Lotus"):
            m += 1
    return m


def handle_attackers(p):
    d = p.decision
    cands = d.get("candidates") or []
    bf = {c["id"]: c for c in p.view.get("battlefield", [])}
    att_map = {}
    if p.attacks is not None:
        for a, t in p.attacks:
            att_map.setdefault(a, []).append(t)
    else:
        for a in cands:
            att_map[a] = list(d.get("defenders") or [])
    seats = {s["id"]: s for s in p.view["seats"]}
    opps = [s for s in p.view["seats"] if s["id"] != p.seat and not s.get("lost")]
    if not opps:
        return sdk.attack([])

    def opp_score(o):
        life = o.get("life", 40)
        blockers = [c for c in opp_creatures(p, o["id"]) if not c.get("tapped")]
        b_pow = sum(power_of(b) for b in blockers)
        return life + b_pow * 0.5 + len(blockers) * 0.5

    target_opp = min(opps, key=opp_score)
    t_id = target_opp["id"]
    blockers = [c for c in opp_creatures(p, t_id) if not c.get("tapped")]
    blocker_flyers = [b for b in blockers if norm_kw(b, "flying") or norm_kw(b, "reach")]
    pairs = []
    chosen = set()
    for a in cands:
        card = bf.get(a) or {}
        nm = card.get("name", "")
        forced = must_attack(card)
        if norm_kw(card, "defender"):
            continue
        if not forced and nm in ("Birds of Paradise", "Lotus Cobra", "Sakura-Tribe Elder", "Wood Elves",
                                 "Reclamation Sage", "Springbloom Druid", "Llanowar Elves", "Elvish Mystic"):
            if power_of(card) <= 1:
                continue
        defs = att_map.get(a, [])
        player_targets = [t for t in defs if t.get("player") == t_id]
        if not player_targets:
            player_targets = [t for t in defs if t.get("player") in seats and t["player"] != p.seat]
        if not player_targets:
            continue
        if forced:
            pairs.append((a, player_targets[0]))
            chosen.add(a)
            continue
        ap = power_of(card)
        at = toughness_of(card)
        indestructible = norm_kw(card, "indestructible")
        if norm_kw(card, "unblockable") or norm_kw(card, "flying"):
            can_block = blocker_flyers if not norm_kw(card, "unblockable") else []
        else:
            can_block = blockers
        # does any blocker kill our attacker? (indestructible creatures survive destroy effects)
        if indestructible:
            dies = False
        else:
            dies = any(power_of(b) >= at or norm_kw(b, "deathtouch") for b in can_block)
        # will a blocker die if it blocks us? (profitable for defender)
        if indestructible:
            profitable_for_def = False
        else:
            profitable_for_def = any((power_of(b) >= at or norm_kw(b, "deathtouch")) and toughness_of(b) <= ap for b in can_block)
        safe = (len(can_block) == 0) or (not dies) or (not profitable_for_def)
        # In multiplayer, avoid attacks that just feed favorable blocks unless we pressure lethal
        if safe or target_opp.get("life", 40) <= 15 or len(can_block) == 0:
            pairs.append((a, player_targets[0]))
            chosen.add(a)
    # Final safety: any must-attack candidate not yet attacking gets a legal target.
    for a in cands:
        if a in chosen:
            continue
        card = bf.get(a) or {}
        if not must_attack(card):
            continue
        defs = att_map.get(a, [])
        player_targets = [t for t in defs if t.get("player") in seats and t["player"] != p.seat]
        if player_targets:
            pref = [t for t in player_targets if t.get("player") == t_id]
            pairs.append((a, (pref or player_targets)[0]))
            chosen.add(a)
    # Respect attack taxes / attacker limits imposed by defenders (avoid unaffordable declarations).
    mana = available_attack_mana(p)
    forced_ids = [a for a, _ in pairs if must_attack(bf.get(a) or {})]
    nonforced = [(a, t) for a, t in pairs if a not in forced_ids]

    def trim_for(defender_id, plist):
        tax, max_att = attack_tax(p, defender_id)
        limit = max_att if max_att < 99 else 99
        if tax > 0:
            limit = min(limit, mana // tax)
        if limit <= 0:
            return []
        f = [(a, t) for a, t in plist if a in forced_ids]
        nf = [(a, t) for a, t in plist if a not in forced_ids]
        if len(f) >= limit:
            return f[:limit]
        return f + nf[:limit - len(f)]

    pairs = trim_for(t_id, pairs)
    # If the preferred defender's tax leaves nothing to attack with, try a zero-tax opponent.
    if not pairs and nonforced:
        for o in sorted(opps, key=opp_score):
            if o["id"] == t_id:
                continue
            tax_o, max_o = attack_tax(p, o["id"])
            if tax_o == 0 and max_o > 0:
                rebuilt = []
                for a, _ in nonforced:
                    defs = [t for t in att_map.get(a, []) if t.get("player") == o["id"]]
                    if defs:
                        rebuilt.append((a, defs[0]))
                if rebuilt:
                    pairs = rebuilt[:max_o]
                    break
    return sdk.attack(pairs)


def handle_blockers(p):
    d = p.decision
    cands = list(d.get("candidates") or [])
    attackers = list(d.get("attackers") or [])
    bf = {c["id"]: c for c in p.view.get("battlefield", [])}
    blocks_legal = set()
    if p.blocks is not None:
        for b, a in p.blocks:
            blocks_legal.add((b, a))
    if not attackers or not cands:
        return sdk.block([])
    my_life = p.me.get("life", 40)
    # Only creatures attacking me (or my planeswalkers/battles) matter; block those.
    my_perm_ids = {c["id"] for c in my_battlefield(p)}
    incoming = 0
    relevant = []
    for a in attackers:
        ac = bf.get(a) or {}
        # attacker is relevant if it attacks me or a permanent I control
        tgt = ac.get("attacking") or ac.get("defendingPlayer") or ac.get("defender")
        relevant.append(a)
        incoming += max(0, power_of(ac))
    lethal = incoming >= my_life
    desperate = (my_life - incoming) <= 8 or lethal
    att_sorted = sorted(attackers, key=lambda a: -power_of(bf.get(a) or {}))
    remaining_blockers = list(cands)
    pairs = []

    def can_block(b, a):
        return (b, a) in blocks_legal

    def blocker_quality(b, a):
        """Lower is better; returns cost of using b to block a."""
        bc = bf.get(b) or {}
        ac = bf.get(a) or {}
        bp, bt = power_of(bc), toughness_of(bc)
        ap, at = power_of(ac), toughness_of(ac)
        b_ind = norm_kw(bc, "indestructible")
        a_ind = norm_kw(ac, "indestructible")
        kills = (bp >= at or norm_kw(bc, "deathtouch")) and not a_ind
        if b_ind:
            dies = False
        else:
            dies = ap >= bt or norm_kw(ac, "deathtouch") or (norm_kw(ac, "firststrike") and not norm_kw(bc, "firststrike"))
        if kills and not dies:
            return 0 + bp * 0.1
        if kills and dies:
            return 10 + bp * 0.2
        if not kills and not dies:
            return 20
        return 30 + bt  # chump

    for a in att_sorted:
        ac = bf.get(a) or {}
        ap = power_of(ac)
        at = toughness_of(ac)
        if ap <= 0:
            continue
        menace = norm_kw(ac, "menace")
        chumps = [b for b in remaining_blockers if can_block(b, a)]
        if not chumps:
            continue
        if menace:
            if len(chumps) >= 2 and (lethal or desperate or ap >= 4):
                chumps.sort(key=lambda b: blocker_quality(b, a))
                b1, b2 = chumps[0], chumps[1]
                pairs.append((b1, a))
                pairs.append((b2, a))
                remaining_blockers.remove(b1)
                remaining_blockers.remove(b2)
            continue
        # best single blocker
        scored = sorted(chumps, key=lambda b: blocker_quality(b, a))
        best = scored[0]
        q = blocker_quality(best, a)
        if q < 20:
            # profitable: kills attacker and survives (or trades up)
            pairs.append((best, a))
            remaining_blockers.remove(best)
        elif q < 30:
            # kills attacker but blocker dies: do it if attacker is worth more or desperate
            if ap >= 2 or desperate:
                pairs.append((best, a))
                remaining_blockers.remove(best)
        elif lethal:
            # chump block the biggest threats to survive
            pairs.append((best, a))
            remaining_blockers.remove(best)
        elif desperate and ap >= 3:
            # try double block to kill a big attacker
            killers = [b for b in chumps if power_of(bf.get(b) or {}) > 0]
            if ap >= 5 and len(killers) >= 2:
                total = sum(power_of(bf.get(b) or {}) for b in killers[:2])
                if total >= at or any(norm_kw(bf.get(b) or {}, "deathtouch") for b in killers[:2]):
                    b1, b2 = killers[0], killers[1]
                    pairs.append((b1, a))
                    pairs.append((b2, a))
                    remaining_blockers.remove(b1)
                    remaining_blockers.remove(b2)
                    continue
            pairs.append((best, a))
            remaining_blockers.remove(best)
        elif ap >= 4 and q < 40:
            # medium attacker: chump only if we have a spare weak blocker and life is getting low
            if my_life <= 20:
                pairs.append((best, a))
                remaining_blockers.remove(best)
    cnt = {}
    for b, a in pairs:
        cnt[a] = cnt.get(a, 0) + 1
    final = []
    used = set()
    for b, a in pairs:
        ac = bf.get(a) or {}
        if norm_kw(ac, "menace") and cnt[a] < 2:
            continue
        final.append((b, a))
        used.add(b)
    # Must-block creatures (e.g. "blocks each combat if able") must be assigned when a legal block exists.
    for b in cands:
        if b in used:
            continue
        bc = bf.get(b) or {}
        if not must_block(bc):
            continue
        options = [a for a in attackers if can_block(b, a)]
        if not options:
            continue
        a = min(options, key=lambda x: power_of(bf.get(x) or {}))
        final.append((b, a))
        used.add(b)
    return sdk.block(final)


# ---------------------------------------------------------------- main decide
def _safe_default(p):
    d = p.decision
    k = p.kind
    if k == "priority":
        return {"kind": "pass"}
    if k == "mulligan":
        return sdk.mulligan(True, list(d.get("hand") or [])[:int(d.get("bottom", 0))])
    if k == "declareAttackers":
        return sdk.attack([])
    if k == "declareBlockers":
        return sdk.block([])
    if k in ("pickCards", "pickTargets", "pickOptions"):
        try:
            opts = p.options if isinstance(p.options, list) else []
            mn = int(d.get("min", 0))
            return p.pick(list(range(min(mn, len(opts)))))
        except Exception:
            field = {"pickCards": "cards", "pickTargets": "targets", "pickOptions": "picks"}[k]
            return {"kind": k, field: []}
    if k == "pickNumber":
        return sdk.number(int(d.get("min", 0)))
    if k == "arrange":
        try:
            cards = list(d.get("cards") or [])
            piles = d.get("piles") or []
            return sdk.arrange([cards] + [[] for _ in piles[1:]])
        except Exception:
            return sdk.arrange([list(d.get("cards") or [])])
    if k == "allocate":
        return sdk.allocate(d.get("suggested") or [])
    if k == "nameCard":
        return sdk.name_card("Forest")
    return {"kind": "pass"}


_TURN_STATE = {"turn": None, "ooze": 0, "ring": 0}


def decide(p: sdk.Prompt):
    try:
        return _decide(p)
    except Exception as exc:
        try:
            print("BOTERR %r" % (exc,), file=sys.stderr, flush=True)
        except Exception:
            pass
        try:
            return _safe_default(p)
        except Exception:
            return {"kind": "pass"}


def _decide(p: sdk.Prompt):
    d = p.decision
    k = p.kind
    if k == "mulligan":
        return handle_mulligan(p)
    if k == "declareAttackers":
        return handle_attackers(p)
    if k == "declareBlockers":
        return handle_blockers(p)
    if k == "pickCards":
        return handle_pick_cards(p)
    if k == "pickTargets":
        return handle_pick_targets(p)
    if k == "pickOptions":
        return handle_pick_options(p)
    if k == "pickNumber":
        return handle_pick_number(p)
    if k == "arrange":
        return handle_arrange(p)
    if k == "allocate":
        return handle_allocate(p)
    if k == "nameCard":
        return handle_name_card(p)
    if k == "priority":
        return _priority(p)
    raise ValueError("Unexpected decision %s" % k)


def _priority(p):
    turn = p.view.get("turn")
    if _TURN_STATE["turn"] != turn:
        _TURN_STATE["turn"] = turn
        _TURN_STATE["ooze"] = 0
        _TURN_STATE["ring"] = 0
    my_turn = is_my_turn(p)
    my_bf = my_battlefield(p)
    my_lands = sum(1 for c in my_bf if is_land_name(c.get("name", "")))
    opp_cre = opp_creatures(p)
    ctx = {
        "my_turn": my_turn,
        "my_lands": my_lands,
        "opp_cre": opp_cre,
        "opp_stack": opponent_spells_on_stack(p),
        "my_cre_count": count_creatures(p),
        "my_power": total_power(p),
        "max_power": max([power_of(c) for c in my_bf if (is_creature_name(c.get("name", "")) or power_of(c) > 0)] or [0]),
        "spare_mana": my_lands,
        "lethal": False,
        "threatened": False,
        "ooze_uses": _TURN_STATE["ooze"],
        "ring_uses": _TURN_STATE["ring"],
        "commanders": {c.get("name") for c in (p.me.get("command") or [])},
    }
    for o in opponents(p):
        ocs = opp_creatures(p, o["id"])
        if sum(power_of(c) for c in ocs if not c.get("tapped")) >= max(6, p.me.get("life", 40) // 3):
            ctx["threatened"] = True
    try:
        ctx["lock_name"] = best_lock_name(p)
    except Exception:
        ctx["lock_name"] = None
    try:
        ctx["urgent_kill"] = any(any(c.get("name") in PRIORITY_KILL for c in opp_creatures(p, o["id"]))
                                 for o in opponents(p))
    except Exception:
        ctx["urgent_kill"] = False
    try:
        ctx["combo_on_stack"] = any(stack_item_danger(p, it) >= 45 for it in stack_items(p))
    except Exception:
        ctx["combo_on_stack"] = False
    try:
        ctx["lethal"] = my_turn and has_lethal_attack(p)
    except Exception:
        ctx["lethal"] = False

    acts = [a for a in p.options if a["kind"] not in ("pass", "activateMana", "activateManaPool")]
    lands = [a for a in acts if a["kind"] == "playLand"]
    if lands and my_turn:
        return handle_play_land(p, lands)
    casts = [a for a in acts if a["kind"] == "cast"]
    if casts:
        a = pick_cast_action(p, casts, ctx)
        if a is not None:
            return a
    activ = [a for a in acts if a["kind"] == "activate"]
    if activ:
        a = handle_activation(p, activ, ctx)
        if a is not None:
            src = card_view_for(p, a.get("source")) or {}
            nm = src.get("name", "")
            if nm == "Scavenging Ooze":
                _TURN_STATE["ooze"] += 1
            if nm == "The One Ring":
                _TURN_STATE["ring"] += 1
            return a
    return {"kind": "pass"}


if __name__ == "__main__":
    sdk.run(decide)
