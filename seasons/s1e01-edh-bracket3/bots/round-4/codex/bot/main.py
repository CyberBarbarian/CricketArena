"""Mono-black. Resolve Doom's ability with at most one card left in the library."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gzip
import json
from itertools import combinations
import sdk

with gzip.open(Path(__file__).with_name('catalog.gz'), 'rt', encoding='utf8') as data:
    CATALOG = json.load(data)

DOOM = "Doctor Doom, Unrivaled"
CONSULT = "Demonic Consultation"
PACT = "Tainted Pact"
WITCH = "Divining Witch"
INVERT = "Inverter of Truth"
MIRROR = "Mirror of Fate"
WISH = "Wishclaw Talisman"
SOL = "Sol Ring"
VAMP = "Vampiric Tutor"
TUTOR = "Demonic Tutor"
SYM = "Scheming Symmetry"
GREAVES = "Lightning Greaves"
BOOTS = "Swiftfoot Boots"
LAVA = "Lavaspur Boots"
BRIDGE = "Crashing Drawbridge"
ELIXIR = "Thousand-Year Elixir"
CITY = "City of Traitors"
BEACON = "Command Beacon"
BOG = "Peat Bog"
HALL = "Hall of the Bandit Lord"
CAVERN = "Cavern of Souls"
UNT = "Untaidake, the Cloud Keeper"
EBON = "Ebon Stronghold"
VEIN = "Crystal Vein"
DRAW_LANDS = ("Mikokoro, Center of the Sea", "Geier Reach Sanitarium")
BLAST = "Blast Zone"
FELL = "Fell the Profane"
FELL_LAND = "Fell Mire"
DARK = "Dark Ritual"
CABAL = "Cabal Ritual"
BAUBLE = "Wayfarer's Bauble"
PETAL = "Lotus Petal"
PET = "Blood Pet"
JET = "Jet Medallion"
CHALICE = "Everflowing Chalice"
AVARICE = "Insatiable Avarice"
SHRED = "Shred Memory"
UNMASK = "Unmask"
FORCE = "Force of Despair"
SHATTER = "Soul Shatter"
EXILE = "Zuko's Exile"
BARGAIN = "Demonic Bargain"
GRID = "Defense Grid"
REANIMATE = "Reanimate"
ANIMATE = "Animate Dead"
GRASP = "Praetor's Grasp"
BALEFUL = "Baleful Mastery"
INFERNAL = "Infernal Grasp"
GORYO = "Goryo's Vengeance"
TORMENT = "Withering Torment"
SYLEX = "Karn's Sylex"
BELL = "Temple Bell"
DRAW_OUTLETS = (*DRAW_LANDS, BELL)
SUPPRESS = {"Kenrith's Transformation", "Lignify", "Imprisoned in the Moon", "Song of the Dryads",
            "Darksteel Mutation", "Unable to Scream", "Witness Protection", "Frogify",
            "Ichthyomorphosis", "Deep Freeze", "Kasmina's Transmutation", "Mystic Subdual"}
SHARED = {"Cursed Totem", "Damping Matrix", "Pithing Needle", "Disruptor Flute", "Sorcerous Spyglass"}
GRAVE_LOCKS = {"Grafdigger's Cage", "Weathered Runestone", "Containment Priest",
               "Soulless Jailer", "Ground Seal", "Silent Gravestone", "Kunoros, Hound of Athreos"}
IMP = "Imp's Mischief"
LIFE_LOSS = {VAMP:2, "Cruel Tutor":2, "Thoughtseize":2, "Grim Tutor":3, "Grim Servant":3,INFERNAL:2,TORMENT:2}
PAIN = {HALL:3, UNT:2, "Tarnished Citadel":3, "City of Brass":1, "Mana Confluence":1,
        "Cabal Pit":1, "Tomb of Urami":1, "Eumidian Hatchery":1, "Thran Portal":1,
        "Spire of Industry":1, "Starting Town":1}

TAPPED = {BOG, HALL, EBON, UNT, "Malakir Rebirth", "Malakir Mire", "Witch's Cottage"}
FETCH = {"Marsh Flats","Verdant Catacombs","Bloodstained Mire"}
BASICS = {"Swamp","Snow-Covered Swamp"}
LIMITED = {"Aether Hub","Tendo Ice Bridge","Spire of Industry","Exotic Orchard","Plaza of Heroes"}
BLACK = {*BASICS, *FETCH, *LIMITED, "Urborg, Tomb of Yawgmoth", CAVERN, BOG, EBON,FELL,FELL_LAND,
         "Cabal Pit","City of Brass","Command Tower","Eumidian Hatchery","Forbidden Orchard",
         "Gemstone Mine","Mana Confluence","Shizo, Death's Storehouse","Takenuma, Abandoned Mire",
         "Tomb of Urami","Urborg","Vault of Whispers","Tarnished Citadel","Thran Portal",
         "Agadeem's Awakening","Agadeem, the Undercrypt","Malakir Rebirth","Malakir Mire",
         "Starting Town","Witch's Cottage"}
LANDS = BLACK | TAPPED | {CITY, BEACON, VEIN,BLAST,*DRAW_LANDS}
DOUBLE = {CITY, BOG, UNT, EBON, VEIN}
ROCKS = ("The Soul Stone", "Arcane Signet", JET, "Coldsteel Heart", "Charcoal Diamond",
         "Fellwar Stone", "Mind Stone", "Thought Vessel", "Liquimetal Torque",
         "Prismatic Lens", CHALICE, "Fractured Powerstone",
         "Ornithopter of Paradise", "Leaden Myr")
RAMP = {SOL, PETAL, PET, BAUBLE, *ROCKS}
RITUALS = (DARK, CABAL)
TOP = (VAMP, SYM, "Cruel Tutor", AVARICE)
RHYSTIC = "Rhystic Tutor"
TUTORS = (TUTOR, "Grim Tutor", GRASP, "Beseech the Queen", BARGAIN, "Diabolic Tutor",
          "Mastermind's Acquisition", "Splinter's Technique", "Beseech the Mirror",
          "Grim Servant", RHYSTIC)
FIND = {CONSULT, PACT, WITCH, MIRROR, INVERT, WISH, SHRED, *TOP, *TUTORS}
EQUIP = (GREAVES, BOOTS, LAVA)
DISCARD = ("Thoughtseize", "Duress", "Inquisition of Kozilek", UNMASK)
KILL = ("Deadly Rollick", "Snuff Out", "Dismember", "Go for the Throat", INFERNAL, BALEFUL,FELL, EXILE,TORMENT)
ARTIFACT_LOCKS = {"Cursed Totem","Pithing Needle","Disruptor Flute","Damping Matrix",
                  "Sorcerous Spyglass","Suppression Field"}
MAGISTRATE = "Drannith Magistrate"
ANGEL = "Platinum Angel"
REVOKER = "Phyrexian Revoker"
LOCKS = {"Linvala, Keeper of Silence", "Drana and Linvala", REVOKER, ANGEL}
HATE = {"Drannith Magistrate", "Phyrexian Revoker", "Opposition Agent", "Linvala, Keeper of Silence",
        "Lavinia, Azorius Renegade", "Archon of Emeria", "Aven Mindcensor", "Platinum Angel",
        "Collector Ouphe", "Kambal, Consul of Allocation", "Sire of Insanity", "Grand Abolisher",
        "Containment Priest", "Grand Arbiter Augustin IV", "Boromir, Warden of the Tower"}
FAST_LEADERS = {DOOM, "Krenko, Mob Boss", "Magda, Brazen Outlaw", "Winota, Joiner of Forces",
                "Kinnan, Bonder Prodigy", "Marwyn, the Nurturer", "Light-Paws, Emperor's Voice",
                "Selvala, Heart of the Wilds", "Zur the Enchanter", "Yuriko, the Tiger's Shadow",
                "Kaalia of the Vast", "Sisay, Weatherlight Captain", "Jodah, the Unifier",
                "Zada, Hedron Grinder", "Slicer, Hired Muscle", "Ramses, Assassin Lord"}


def flags(name):
    return CATALOG.get(name, (0, ''))[1]


def cost(name):
    return CATALOG.get(name, (0, ''))[0]


def disruption(name, racing=False):
    f = flags(name)
    if racing:
        if name in (CONSULT,"Tainted Pact",WITCH,MIRROR,INVERT,"Ad Nauseam","Thassa's Oracle"):
            return 150
        if name in FIND or 't' in f:
            return 135 - cost(name)
    # Countering the activation after Consultation resolves is lethal.
    if name in ("Stifle", "Trickbind", "Tale's End", "Disallow", "Voidslime"):
        return 125
    if name in HATE or name in ARTIFACT_LOCKS or name in LOCKS:
        return 110
    if 'k' in f or 'r' in f or 'w' in f:
        return 100 - 6 * cost(name)
    if name in (CONSULT, PACT, WITCH, SOL, "Ad Nauseam", "Thassa's Oracle"):
        return 90
    return 55 * ('t' in f) + 25 * ('d' in f) + 12 * ('m' in f) + cost(name)


def reach(n):
    if n in (CONSULT,PACT):
        return 16
    if n in (TUTOR, WISH, VAMP, WITCH,SHRED):
        return 14
    if n in (SYM, "Grim Tutor", GRASP, "Beseech the Queen", MIRROR, INVERT, BARGAIN):
        return 10
    if n in ("Cruel Tutor", AVARICE, SHRED, "Rhystic Tutor"):
        return 3
    return 6


def quality(cards):
    """Score small keepable subsets. Reward complementary roles over duplicates."""
    land = [n for n in cards if n in LANDS]
    names = set(cards)
    black = sum(n in BLACK for n in land)
    sources = len(land)
    boost = names & (RAMP | DOUBLE | set(RITUALS))
    find = names & FIND
    score = 24 * min(2, sources) + 13 * (sources >= 3) + 3 * (sources >= 4)
    score += 14 * min(2, black) - 12 * (black == 0)
    score -= 7 * max(0, sum(n in TAPPED for n in land)-1)
    score += 25 * bool(find) + max(map(reach, find), default=0) + 4 * (len(find)>1)
    score += 21 * bool(boost) + 4 * (len(boost)>1)
    score += 15 * bool(names & {SOL, DARK}) + 5 * bool(names & {BOG, CITY})
    score += 7 * bool(names & {GREAVES, HALL, CAVERN, GRID, REANIMATE, ANIMATE, GORYO, BRIDGE})
    score += 3 * bool(names.intersection(DISCARD)) + 5 * bool(names.intersection((*KILL,SHATTER,FORCE)))
    if sum(DOOM in v for v in leaders.values())>=2:
        score += 26 * bool(names.intersection(DRAW_LANDS))
    return score


def mulligan(p, names):
    d = p.decision
    hand, bottom = d["hand"], d["bottom"]
    if bottom >= len(hand):
        return sdk.mulligan(True, hand)
    cards = [names[i] for i in hand]
    lands = [n for n in cards if n in LANDS]
    find = set(cards) & FIND
    if not any(DOOM in v for v in leaders.values()):
        find.discard(GRASP)
    accel = set(cards) & (RAMP | DOUBLE | set(RITUALS))
    # With a spare route to the finish, a first-turn topdeck tutor can be
    # a second-turn ritual. Don't count it as both roles simultaneously.
    cheap = set(cards) & {SYM,VAMP}
    ritual_line = (cheap and find & {CONSULT,PACT,TUTOR,WISH,"Grim Tutor",BARGAIN,"Beseech the Queen"}
                   and sum(n in BLACK-TAPPED-LIMITED-{CAVERN} for n in lands)>=2)
    if ritual_line:
        accel.add(DARK)
    ok = len(lands) >= 2 and bool((BLACK-LIMITED-{CAVERN}).intersection(lands))
    if ok and len(lands)>=3 and set(lands).intersection(DRAW_LANDS) and sum(DOOM in v for v in leaders.values())>=2:
        if find or accel or set(cards).intersection(KILL):
            keep = max(combinations(hand, len(hand)-bottom), key=lambda ids:quality([names[i] for i in ids]))
            return sdk.mulligan(True, [i for i in hand if i not in keep])
    if d["taken"] < 2:
        ok &= bool(find and accel) and (len(lands) >= 3 or bool(set(cards) & {SOL, DARK, BOG, CITY, BAUBLE}) or len(accel)>1)
        ok &= sum(n in BLACK for n in lands) >= 2 or bool(set(cards) & {"Arcane Signet", "Charcoal Diamond", "The Soul Stone", PETAL, DARK})
        if not accel & {SOL,DARK}:
            # Redraw clunky hands for free, especially when another Doom
            # deck is likely to end the game before our fifth turn.
            fast = max(map(reach,find),default=0)>=10 and find!={SYM}
            interaction = bool(set(cards) & {FORCE,"Deadly Rollick","Dismember",SHATTER,"Go for the Throat",
                                              GREAVES,CAVERN,HALL,GRID,REANIMATE,ANIMATE,BRIDGE,BALEFUL,INFERNAL,*DISCARD})
            if d["taken"]==0:
                ok &= fast and (interaction or len(find)>=2 or CONSULT in find) or interaction and len(find)>=2
            else:
                ok &= fast or interaction or len(find)>=2
    elif d["taken"] < 4:
        ok &= bool(find) and (len(lands) >= 3 or bool(accel))
    if not ok and (d["taken"]<4 or d["taken"]==4 and (len(lands)<2 or not BLACK.intersection(lands))):
        return sdk.mulligan(False)
    keep = max(combinations(hand, len(hand)-bottom), key=lambda ids:quality([names[i] for i in ids]))
    return sdk.mulligan(True, [i for i in hand if i not in keep])


# Public observations persist between requests, never object IDs.
leaders = {}
tax = 0
top_plan = None
last_search = None
answer_plan = ()
hall_turn = None
observed_turn = None
previous_board = set()
new_creatures = set()


def targets(item):
    return sdk.action_targets({"choices":item})


class Game:
    def __init__(self, p):
        global top_plan
        self.p = p
        self.me = p.me
        self.stack = p.view["stack"]
        self.cards = sdk.card_map(p.view)
        self.names = {i:c.get("realName") or c["name"] for i,c in self.cards.items()}
        self.hand = {c["name"] for c in self.me["hand"] or []}
        self.board = p.view["battlefield"]
        self.mine = [c for c in self.board if c["controller"]==p.seat]
        self.field = {c["name"]:c for c in self.mine}
        self.doom = self.field.get(DOOM)
        self.answers = ()
        self.lib = self.me["libraryCount"]
        if top_plan and (self.lib != top_plan[0] or top_plan[1] in self.hand):
            top_plan = None
        self.grave = [c["name"] for c in self.me["graveyard"]]
        self.main = p.view["active"]==p.seat and p.view["step"] in ("main1","main2")
        self.foes = {s["id"]:s for s in p.view["seats"] if s["id"]!=p.seat and not s["lost"]}
        self.enemy = {c["name"] for c in self.board if c["controller"] in self.foes}
        self.stranded = MAGISTRATE in self.enemy and any(c["name"]==DOOM for c in self.me["command"])
        for i,s in self.foes.items():
            leaders.setdefault(i,set()).update(c["name"] for c in s["command"])
        self.mirrors = {i for i in self.foes if DOOM in leaders[i]}
        self.dead_rivals = {i for i in self.mirrors if any(
            c["name"]==DOOM for c in self.foes[i]["graveyard"])}
        # An aura can leave an apparently normal commander on the board
        # while replacing its abilities. Check attachment IDs in this view.
        self.disabled = {c.get("attachedTo") for c in self.board if c["name"] in SUPPRESS}
        self.auras = {c["name"] for c in self.board if c["name"] in SUPPRESS
                      and self.doom and c.get("attachedTo")==self.doom["id"]}
        self.rivals = [c for c in self.board if c["name"]==DOOM and c["controller"] in self.foes
                       and c["id"] not in self.disabled]
        self.shared = self.enemy & (SHARED | {REVOKER})
        self.guard = bool(self.rivals or self.dead_rivals)
        self.land = [c["name"] for c in self.mine if c["name"] in LANDS]
        self.available = [c["name"] for c in self.mine if not c['tapped'] and c['name'] in (LANDS | RAMP) - {BAUBLE,JET}]
        self.mana = sum(self.me["manaPool"]) + len(self.available) + sum(n in {CITY,SOL,BOG} for n in self.available)
        self.needed = 4 + (tax if DOOM not in self.hand else 0) - int(JET in self.field)
        # If Drannith also shuts off a competing commander, release the lock
        # just before we untap or when we can deploy in the same main phase.
        self.defer_lock = False
        if self.stranded and GRID not in self.field and GRID not in self.enemy:
            seats = len(p.view["seats"])
            last = min(self.foes,key=lambda i:(p.seat-i)%seats,default=None)
            imminent = p.view["active"]==last and p.view["step"]=="end"
            rival = any(c["name"] in FAST_LEADERS for s in self.foes.values() for c in s["command"])
            self.defer_lock = rival and not imminent
        self.stolen = {self.names[c["id"]] for s in self.foes.values() for c in s["exile"]
                       if c.get("faceDown") and c.get("realName")}
        self.finish = bool((self.hand | self.stolen) & {CONSULT,PACT}) or WITCH in self.field or MIRROR in self.field
        # A tapped land can untap between a tutor and our next activation.
        # Distinguish that future risk from an available response right now.
        outlets = [c for c in self.board if c["name"] in (*DRAW_OUTLETS,"Manhole Cover")
                   and c["controller"] in self.foes]
        self.draw_risk = bool(outlets)
        self.draw_open = False
        for outlet in outlets:
            i = outlet["controller"]
            if outlet["tapped"] and outlet["name"]!="Manhole Cover": continue
            mana = sum(self.foes[i]["manaPool"]) + sum(1+(c["name"] in (SOL,CITY,BOG,"Ancient Tomb"))
                    for c in self.board if c["controller"]==i and c!=outlet and not c["tapped"]
                    and ("l" in flags(c["name"]) or "m" in flags(c["name"]) or c["name"]=="Treasure Token"))
            if outlet["name"]==BELL or mana>=2: self.draw_open = True
        # Consultation and Witch also leave one if the next-to-last card
        # is known (for example, after putting cards back at mulligan).
        # A search exposes the library before shuffling. That order cannot
        # support a planned finish, even if every card is currently visible.
        self.tail_name = None
        if p.kind in ("priority","nameCard") and self.lib>=8:
            self.tail_name = next((c.get("name") for pos,c in self.me.get("knownLibrary") or ()
                                   if pos==self.lib-2 and c.get("name")),None)
        self.mirror_buffer = any(not c.get("faceDown") and c["name"] for c in self.me["exile"])
        self.can_exile_all = not self.draw_open or bool(self.tail_name)
        self.can_mirror = not self.draw_open or self.mirror_buffer
        if self.draw_open:
            self.finish = (PACT in self.hand | self.stolen
                           or self.can_exile_all and (CONSULT in self.hand | self.stolen or WITCH in self.field)
                           or self.can_mirror and MIRROR in self.field)
        self.hold_shared = bool(self.mirrors and self.shared and not (
            self.main and self.doom and not self.doom["tapped"] and not self.auras and self.finish
            and (self.p.seat,DOOM) not in new_creatures) and (self.rivals or not self.doom))
        self.save_lock = self.hold_shared and len(self.shared)==1
        self.unblocked = not top_plan and not any(c['controller']!=p.seat and c["name"] in {"Opposition Agent","Aven Mindcensor"} for c in self.board)
        self.danger = {}
        for i,s in self.foes.items():
            colors = ''.join(flags(n) for n in leaders[i])
            self.danger[i] = (6*('U' in colors)+4*('W' in colors)+2*('B' in colors)
                              + 5*bool(leaders[i] & FAST_LEADERS) + 0.25*s["handCount"]
                              + sum(0.5 for c in self.board if c["controller"]==i and not c["tapped"] and 'l' in flags(c["name"])))

    def threat(self,c):
        n = c["name"]
        i = c["controller"]
        if c["id"] in self.disabled: return 0
        if n in self.auras and c.get("attachedTo")==self.doom["id"]: return 125
        if n in SUPPRESS: return 0
        score = cost(n) + (c.get("power") or 0) + 3*('d' in flags(n))
        if n in leaders.get(i,()):
            score += 10
        if n in FAST_LEADERS:
            score += 30
        if n in HATE and (n!=MAGISTRATE or self.stranded):
            score += 60
        if n in ARTIFACT_LOCKS or n in LOCKS:
            score += 65
        if n == DOOM:
            score += 40
            # Prefer the next untap and opponents still able to respond.
            seats = len(self.p.view["seats"])
            score += 4 * (not c["tapped"]) + 1.5 * bool(self.foes.get(i,{}).get("handCount"))
            score -= ((i-self.p.view["active"])%seats or seats)/seats
        if n == WITCH and i in self.mirrors:
            score += 20
        return score

    def save_answer(self, c):
        n = c["name"]
        if c["id"] in self.disabled: return True
        if n in SUPPRESS: return not (self.doom and c.get("attachedTo")==self.doom["id"])
        if n==DOOM and self.shared and not self.doom and self.me["life"]>12: return True
        if self.save_lock and n in (ARTIFACT_LOCKS | {REVOKER}):
            return True
        if not self.mirrors or self.me["life"]<=12:
            return False
        return (n not in FAST_LEADERS | LOCKS | ARTIFACT_LOCKS | HATE
                and n!=WITCH and (c.get("power") or 0)<8)

    def choose_land(self):
        plays = self.p.actions("playLand")
        if not plays:
            return
        if self.stranded and BEACON in self.hand:
            beacon = next((a for a in plays if self.names[a["card"]]==BEACON), None)
            if beacon: return beacon
        # Float both mana before sacrificing City, or hold the land if it won't help.
        if CITY in self.available:
            if self.mana >= self.needed and not self.doom or self.mana >= 5 and self.doom:
                return
            tap = next((a for a in self.p.actions("activateMana") if self.names.get(a["source"])==CITY),None)
            if tap:
                return tap
            if self.mana >= 4:
                return
        black = sum(n in BLACK for n in self.land)
        def rating(a):
            n = self.names[a["card"]]
            if n in TAPPED:
                if self.land:
                    return 1 if n==BOG else 0
                if SOL in self.hand or (DARK in self.hand and PETAL in self.hand):
                    return 3
                return {BOG:15,HALL:14,UNT:12,EBON:11}.get(n,10)
            if n==CITY:
                return 13 if black>=2 and self.mana<self.needed-1 else 4
            if n==CAVERN:
                return 10 if black else 6
            if n==BLAST and self.enemy & ARTIFACT_LOCKS: return 15
            if n=="Starting Town":
                return 11 if self.p.view["turn"]<=3*len(self.p.view["seats"]) else 1
            if n in DRAW_LANDS:
                if self.guard and self.mana>=2: return 16
                return 12 if self.mirrors and black>=2 else 5
            if n==FELL:
                return 7 if black<2 else 2
            if n in FETCH:
                return 1 if top_plan or self.enemy & {"Opposition Agent","Aven Mindcensor"} else 11
            if n in LIMITED: return 6
            if n in BLACK:
                return 9
            return 8 if n==VEIN else 5
        return max(plays,key=rating)

    def sweep(self, minimum, responding_to):
        """Use nontargeted removal only for a relevant, identifiable hit."""
        if SHATTER in self.cast:
            # A single high-value target must be the unique largest by MV.
            for i in self.foes:
                group = [c for c in self.board if c["controller"]==i and
                         (c.get("power") is not None or c.get("loyalty") is not None)]
                if not group: continue
                top = max(cost(c["name"]) for c in group)
                hits = [c for c in group if cost(c["name"])==top]
                if all(self.threat(c)>=max(20,minimum) and
                       not self.save_answer(c) and
                       (responding_to is None or c["id"] in responding_to) and
                       not (c["name"]==MAGISTRATE and self.defer_lock) for c in hits):
                    return self.cast[SHATTER]
        if FORCE not in self.cast or self.p.view["active"]==self.p.seat:
            return
        entrants = [c for c in self.board if (c["controller"],c["name"]) in new_creatures]
        if any(c["controller"]==self.p.seat and c["name"] in (DOOM,WITCH) for c in entrants):
            return
        hits = [c for c in entrants if c["controller"] in self.foes and
                not self.save_answer(c) and
                (responding_to is None or c["id"] in responding_to) and
                not sdk.has_keyword(c,"indestructible") and not (c["name"]==MAGISTRATE and self.defer_lock)]
        if not any(self.threat(c)>=max(30,minimum) for c in hits): return
        choices = []
        for a,n in self.spells:
            if n!=FORCE: continue
            if a["choices"].get("alt") is None: return a
            pitch = self.pitch_value(a)
            if pitch is not None: choices.append((pitch,a))
        if choices: return max(choices,key=lambda v:v[0])[1]

    def removal(self, minimum, responding_to=None):
        best = None
        for a,n in self.spells:
            if n not in KILL:
                continue
            for t in sdk.action_targets(a):
                c = self.cards.get(t.get("object"))
                if not c or c["controller"] not in self.foes or sdk.has_keyword(c,"Ward"):
                    continue
                if self.save_answer(c) and (n!="Snuff Out" or self.save_lock or c["id"] in self.disabled):
                    continue
                if n==EXILE and self.enemy & ARTIFACT_LOCKS and c["name"] not in ARTIFACT_LOCKS | self.auras:
                    continue
                if c["name"]==MAGISTRATE and self.defer_lock:
                    payment = a["choices"]
                    price = 0 if payment.get("alt") is not None else cost(n)
                    price -= (payment.get("phyrexianLife") or 0)//2
                    if not self.main or self.mana<self.needed+max(price,0): continue
                if responding_to is not None and c["id"] not in responding_to:
                    continue
                if n=="Dismember" and (c.get("toughness") or 0)-c.get("damage",0)>5:
                    continue
                if n in ("Snuff Out","Go for the Throat",INFERNAL,FELL) and sdk.has_keyword(c,"indestructible"):
                    continue
                choices = a["choices"]
                free = choices.get("alt") is not None
                threat = self.threat(c)
                if threat < minimum and not (responding_to is None and free and threat>=12):
                    continue
                score = (threat,free,n!=EXILE,choices.get("phyrexianLife") or 0, n=="Deadly Rollick",
                         n in (BALEFUL,"Go for the Throat",INFERNAL))
                if not best or score>best[0]:
                    best = (score,a)
        if best and best[0][1]: return best[1]
        return self.sweep(max(minimum,best[0][0] if best else 0),responding_to) or (best and best[1])

    def blast_zone(self, locks):
        zone = self.field.get(BLAST)
        if not zone: return
        charges = sum(v for k,v in zone.get("counters",[]) if "charge" in str(k).lower())
        if charges<=0: return
        values = {cost(n) for n in locks if n in ARTIFACT_LOCKS | {REVOKER,MAGISTRATE} | self.auras}
        actions = [a for a in self.p.actions("activate") if a["source"]==zone["id"]]
        # The charge ability offers an X range. The sacrifice action is a
        # separate ability and is only listed with the three mana available.
        add = [a for a in actions if a["choices"].get("x",0)>0]
        # Two restrictions with the same mana value disappear together.
        releases_all = self.hold_shared and all(cost(n)==charges for n in self.shared)
        if charges in values and add and not releases_all:
            return next((a for a in actions if a["index"]!=add[0]["index"]),None)
        if charges < min(values,default=0) and not self.defer_lock:
            # A charge costs 2X. Don't jump past a relevant mana value.
            return max((a for a in add if a["choices"]["x"]<=min(values)-charges),
                       key=lambda a:a["choices"]["x"],default=None)

    def emergency_sweep(self):
        """Use the cheapest lethal-board reset before preserving shared restrictions."""
        if SYLEX not in self.act or DOOM in self.act and not self.shared: return
        # Include tapped creatures as they will untap before attacking again.
        power = {}
        for c in self.board:
            if c["controller"] not in self.foes or sdk.has_keyword(c,"defender"): continue
            damage = max(c.get("power") or 0,0) * (1+sdk.has_keyword(c,"double strike"))
            if not damage: continue
            mv = cost(c["name"]) if not sdk.has_keyword(c,"indestructible") else float("inf")
            power[mv] = power.get(mv,0)+damage
        life = self.me["life"]
        if sum(power.values())<life: return
        options = [a for a in self.p.actions("activate") if a["source"]==self.field[SYLEX]["id"]]
        for a in sorted(options,key=lambda a:a["choices"].get("x",0)):
            x = a["choices"].get("x",0)
            if self.doom and x>=cost(DOOM): break
            if sum(v for mv,v in power.items() if mv>x)<life:
                return a

    def unlock(self):
        # Search only for cards that can actually answer the obstruction.
        locks = (self.enemy & LOCKS) | self.auras
        if DOOM not in self.act: locks.update(self.enemy & ARTIFACT_LOCKS)
        if self.stranded and DOOM not in self.cast: locks.add(MAGISTRATE)
        if DOOM in self.act: locks.discard(REVOKER)
        if not locks: return
        # Sweep different mana values together while preserving Doom.
        small = {n for n in locks if 1<=cost(n)<=3}
        can_sweep = small and "Damping Matrix" not in self.enemy and "Collector Ouphe" not in self.enemy
        if can_sweep and SYLEX in self.field and not self.hold_shared:
            x = max(map(cost,small))
            for a in self.p.actions("activate"):
                if a["source"]==self.field[SYLEX]["id"] and a["choices"].get("x")==x:
                    return a
        if can_sweep and len(small)>1 and SYLEX in self.cast:
            return self.cast[SYLEX]
        blast = self.blast_zone(locks)
        if blast: return blast
        targets = [c for c in self.board if c["controller"] in self.foes and c["name"] in locks
                   and (c["name"] not in SUPPRESS or c.get("attachedTo")==self.doom["id"])]
        if "Damping Matrix" in locks and EXILE in self.cast and not self.save_lock:
            matrix = self.removal(0,{c["id"] for c in targets if c["name"]=="Damping Matrix"})
            if matrix: return matrix
        kill = self.removal(0,{c["id"] for c in targets})
        if kill: return kill
        if can_sweep and SYLEX in self.cast: return self.cast[SYLEX]
        if can_sweep and locks==small and SYLEX in self.field: return
        if self.defer_lock and locks=={MAGISTRATE}:
            ids = {c["id"] for c in targets}
            for a,n in self.spells:
                if n in KILL and any(t.get("object") in ids for t in sdk.action_targets(a)):
                    if a["choices"].get("alt") is not None: return
                    return {"kind":"pass"}
        if not self.unblocked or DOOM in self.grave: return
        spent = set(self.grave) | {c["name"] for c in self.me["exile"]}
        for c in sorted(targets,key=lambda c:(c["name"]!="Damping Matrix",c["name"] not in self.auras)):
            if any(sdk.has_keyword(c,k) for k in ("Ward","Hexproof","Shroud","Protection")): continue
            destroy = not sdk.has_keyword(c,"Indestructible")
            snuff = destroy and "B" not in flags(c["name"])
            answers = []
            if self.doom: answers.append("Deadly Rollick")
            if snuff and self.me["life"]>4 and ("Swamp" in self.land or "Urborg, Tomb of Yawgmoth" in self.field):
                answers.append("Snuff Out")
            if (c.get("toughness") or 0)<=5: answers.append("Dismember")
            if destroy and c["name"] not in (ANGEL,REVOKER): answers.append("Go for the Throat")
            answers.append(BALEFUL)
            if destroy and self.me["life"]>2: answers.append(INFERNAL)
            if snuff: answers.append("Snuff Out")
            answers.append("Deadly Rollick")
            if c["name"] in ARTIFACT_LOCKS | self.auras | {REVOKER}:
                if c["name"] in self.auras or c["name"]=="Suppression Field":
                    answers = [TORMENT,EXILE,BLAST]
                elif c["name"]!=REVOKER:
                    answers = [BLAST,EXILE] if cost(c["name"])<=2 else [EXILE,BLAST]
                if can_sweep:
                    answers.insert(0 if len(small)>1 else 1,SYLEX)
                if BLAST in self.field or BLAST in self.hand:
                    if len(locks)==1 and cost(c["name"])<=3: continue
                    answers = [n for n in answers if n!=BLAST]
                if self.rivals and self.doom and not self.finish and not self.auras:
                    # Get the instant before lifting the final shared lock.
                    answers[:0] = [PACT,CONSULT] if self.draw_risk else [CONSULT,PACT]
            if c["name"]==MAGISTRATE and self.defer_lock and len(self.land)>=self.needed-1:
                # Beacon frees only our own commander, even before any tax.
                answers.insert(0,BEACON)
            answers = tuple(n for n in dict.fromkeys(answers) if n not in spent)
            # Holding a four-mana answer needn't delay a free one.
            if not answers or answers[0] in self.hand: continue
            search = self.act.get(WISH) or self.tutor_spell(tuple(n for n in (*TUTORS[:-1],WISH,*TOP,RHYSTIC) if n!=GRASP))
            if not search and "Go for the Throat" in answers:
                search = self.act.get(SHRED)
            if search:
                self.answers = answers
                return search

    def pitch_value(self, action):
        # Only use a free Unmask when the offered cost identifies exactly
        # one expendable card in hand. Never guess an opaque cost index.
        pick = action["choices"].get("costPicks")
        while isinstance(pick,list) and len(pick)==1:
            pick = pick[0]
        if isinstance(pick,dict):
            pick = pick.get("object",pick.get("cards",pick.get("exile")))
            if isinstance(pick,list) and len(pick)==1: pick = pick[0]
        hand = {c["id"]:c["name"] for c in self.me["hand"]}
        if type(pick)!=int or pick not in hand or pick==action["card"]:
            return
        if WITCH in self.field and len(hand)<=2: return
        name = hand[pick]
        if name in DISCARD: return 3
        if self.names.get(action["card"])==FORCE:
            if name in (CONSULT,PACT,DOOM): return
            if name in FIND and not (self.hand & FIND - {name} or self.finish): return
            if name in (REANIMATE,GORYO) and DOOM in self.grave: return
            return -self.keep_value(name)
        if name in KILL and len(self.hand.intersection(KILL))>1: return 2
        if name in (*TUTORS,*TOP,SHRED) and (
                self.finish or self.hand.intersection({TUTOR,WISH,VAMP})-{name}):
            return 1

    def disruption(self, budget=None, reserve_life=None):
        engines = {c["controller"] for c in self.board if c["name"] in FAST_LEADERS}
        doom = {c["controller"] for c in self.board if c["name"]==DOOM}
        choices = []
        for a,n in self.spells:
            if n not in DISCARD: continue
            alt = a["choices"].get("alt") is not None
            free = n==UNMASK and alt
            mana = 0 if free else 4 if n==UNMASK else 1
            if budget is not None and mana>budget: continue
            if reserve_life is not None and (free or self.me["life"]<=LIFE_LOSS.get(n,0)+reserve_life):
                continue
            pitch = self.pitch_value(a) if free else 0
            if pitch is None: continue
            for t in sdk.action_targets(a):
                i = t.get("player")
                if i not in self.foes or not self.foes[i]["handCount"]: continue
                # A rival can untap and win before our next main phase.
                # Strip their tutor even while Doom is in the command zone.
                score = (i in doom,DOOM in leaders[i],i in engines,self.danger[i],free,pitch,-mana)
                choices.append((score,a))
        if choices:
            return max(choices,key=lambda t:t[0])[1]

    def resources(self, renewable=False, next_turn=False):
        # Count only available mana actions. Cavern's colored mana is restricted
        # and newly cast mana creatures can appear untapped but unable to tap.
        sources = {a["source"] for a in self.p.actions("activateMana")}
        names = [self.names.get(i) for i in sources]
        if self.p.kind!="priority":
            names = self.available
        if next_turn:
            names = [c["name"] for c in self.mine if c["name"] in (LANDS | RAMP) - {BAUBLE,JET}]
            if self.hand & (BLACK-TAPPED-{CAVERN}): names.append("Swamp")
        if renewable:
            names = [n for n in names if n not in (PETAL,PET)]
        pool = [0]*6 if next_turn else self.me["manaPool"]
        unrestricted = (BLACK - {CAVERN}) | {PET,PETAL,"Arcane Signet","Charcoal Diamond",
                        "Coldsteel Heart","Star Compass","The Soul Stone","Leaden Myr","Ornithopter of Paradise"}
        available = sum(pool) + sum(1+(n in (SOL,CITY,BOG)) for n in names if n!=UNT)
        colored = pool[2] + sum(1+(n==BOG) for n in names if n in unrestricted)
        return available,colored

    def haste_win(self, next_turn=False):
        # Goryo exiles Doom at the next end step. Reserve the finisher's mana.
        if self.enemy & (LOCKS | GRAVE_LOCKS | SHARED):
            return False
        total,black = self.resources(next_turn=next_turn)
        left = total - 2 + int(JET in self.field)
        if left<0 or black<1: return False
        ready = self.act if self.p.kind=="priority" else self.field
        if self.lib<=1 or MIRROR in ready and self.can_mirror: return True
        if black<2: return False
        routes = self.hand | self.stolen
        if (CONSULT in routes and self.can_exile_all and left>=1 or PACT in routes and left>=2) and not self.enemy & {"Archon of Emeria","Rule of Law","Eidolon of Rhetoric"}:
            return True
        return self.can_exile_all and WITCH in ready and left>=2 and bool(self.hand-{GORYO})

    def keep_in_grave(self):
        if self.enemy & GRAVE_LOCKS: return False
        life = self.me["life"]
        haste = self.haste_win(next_turn=True)
        if haste and GORYO in self.hand: return True
        # Rivals can steal a dead commander during their main phase. Keep
        # concrete recovery lines but don't rely on slow speculative tutors.
        if self.mirrors and self.p.view["active"]==self.p.seat and self.main and self.resources()[0]>=6:
            return False
        if REANIMATE in self.hand and life>4 or ANIMATE in self.hand: return True
        if any((i-self.p.view["active"])%len(self.p.view["seats"]) <
               ((self.p.seat-self.p.view["active"])%len(self.p.view["seats"]) or len(self.p.view["seats"]))
               and self.foes[i]["handCount"] and not any(c["name"]==REANIMATE for c in self.foes[i]["graveyard"])
               for i in self.mirrors) and tax<=2 and len(self.land)>=4:
            return False
        if not self.unblocked: return False
        spent = set(self.grave) | {c["name"] for c in self.me["exile"]}
        tutors = self.hand.intersection(TUTORS[:-1])-{GRASP}
        if WISH in self.field: tutors.add(WISH)
        if haste and GORYO not in spent and (
                SHRED in self.hand or any(life>LIFE_LOSS.get(n,0) for n in tutors)):
            return True
        return (REANIMATE not in spent and (self.finish or len(self.hand & FIND)>=2)
                and any(life>4+LIFE_LOSS.get(n,0) for n in tutors))

    def spare_black(self, total, black):
        available,colored = self.resources()
        return available>total and colored>black

    def search_cost(self, a):
        if a["kind"]=="activate":
            return (3,2) if self.names.get(a["source"])==SHRED else (1,0)
        n = self.names[a["card"]]
        if n=="Beseech the Queen": return 3,3
        if n==AVARICE:
            both = a["choices"].get("modes")==[0,1]
            return (5 if both else 3)-int(JET in self.field),3 if both else 1
        black = {"Grim Tutor":2,GRASP:2,"Diabolic Tutor":2,"Mastermind's Acquisition":2,
                 "Beseech the Mirror":3}.get(n,1)
        return max(black,cost(n)-int(JET in self.field)),black

    def protect_search(self, a, finish=False):
        if not self.hand.intersection(DISCARD): return a
        n = self.names.get(a.get("card",a.get("source")))
        total,black = self.search_cost(a)
        if finish:
            total += 1 + (n==WISH and a["kind"]=="cast")
            black += 1
        available,colored = self.resources(renewable=not finish)
        if available>total and colored>black:
            both = n==AVARICE and a["choices"].get("modes")==[0,1]
            if both and self.lib<=3: return a
            loss = 3 if both else LIFE_LOSS.get(n,0)
            return self.disruption(1,reserve_life=loss) or a
        return a

    def mana_boost(self, target, legendary=False):
        have = self.mana + int(legendary and UNT in self.available)
        if have>=target:
            return
        boosts = {DARK:2,CABAL:1}
        candidates = [(n,boosts[n]) for n in RITUALS if n in self.cast and boosts[n]>0]
        if have + sum(x for n,x in candidates)>=target and candidates:
            return self.cast[candidates[0][0]]
        if have+1==target:
            for a in self.p.actions("activateMana"):
                if self.names.get(a["source"]) in (EBON,VEIN) and a.get("index")==1:
                    return a

    def tutor_spell(self, sequence):
        if not self.unblocked:
            return
        for n in sequence:
            if n == GRASP:
                if self.answers or not self.mirrors: continue
                candidates = []
                for a,k in self.spells:
                    if k!=GRASP: continue
                    for t in sdk.action_targets(a):
                        i = t.get("player")
                        if i not in self.mirrors: continue
                        s = self.foes[i]
                        if any(c.get("name")==CONSULT for z in ("knownHand","exile","graveyard")
                               for c in (s.get(z) or ())): continue
                        candidates.append(((i in self.dead_rivals,s["handCount"]),a))
                if candidates: return min(candidates,key=lambda v:v[0])[1]
            elif n == SHRED:
                if SHRED in self.act:
                    return self.act[n]
            elif n == SYM:
                valid = [a for a,k in self.spells if k==SYM and {'player':self.p.seat} in sdk.action_targets(a)]
                if valid:
                    active = {c["controller"] for c in self.board if c["name"] in FAST_LEADERS}
                    def gift(a):
                        rivals = [t["player"] for t in sdk.action_targets(a) if t.get("player") in self.foes]
                        return sum(40*(i in active)+25*(DOOM in leaders[i])+15*bool(leaders[i]&FAST_LEADERS)
                                   +self.danger[i] for i in rivals)
                    return min(valid,key=gift)
            elif n in self.cast:
                if n==AVARICE:
                    if self.me["life"]>3 and self.lib>3:
                        both = next((a for a,k in self.spells if k==AVARICE and a["choices"].get("modes")==[0,1] and {"player":self.p.seat} in sdk.action_targets(a)),None)
                        if both: return both
                    if self.cast[n]["choices"].get("modes")!=[0]: continue
                if n=="Mastermind's Acquisition" and self.cast[n]["choices"].get("modes")!=[0]:
                    continue
                if n==WISH and WISH in self.act:
                    return self.act[n]
                return self.cast[n]

    def defend(self):
        rivals = self.rivals
        if self.shared: return
        if not rivals: return
        ready = DOOM in self.act
        if not self.doom and DOOM in self.cast:
            # Preparing mana gives priority back before casting. Hall may already be tapped.
            hall = (HALL in self.available and self.me["life"]>3 or
                    hall_turn==self.p.view["turn"] and self.me["manaPool"][5])
            if (hall or self.field.keys() & {GREAVES,ELIXIR} or BRIDGE in self.act or "Deadly Rollick" in self.hand
                    or any(c["name"] in {"Mass Hysteria","Concordant Crossroads"} for c in self.board)):
                return
        if not ready and self.finish and (self.field.keys() & {GREAVES,ELIXIR} or BRIDGE in self.act or HALL in self.available):
            return
        if ready and (MIRROR in self.cast or INVERT in self.cast and len(self.grave)<=1):
            return
        total,black = self.resources()
        searches = []
        if self.unblocked:
            if WISH in self.act:
                if ready and (self.spare_black(1,0) or self.mana_boost(2)): return
                searches.append(self.act[WISH])
            for n in (*TUTORS[:-1],WISH,AVARICE,VAMP,"Cruel Tutor",SYM,RHYSTIC):
                a = self.tutor_spell((n,))
                if not a: continue
                mana,pips = self.search_cost(a)
                if ready and (n not in TOP or n==AVARICE and pips==3):
                    need = mana+1+(n==WISH)
                    if (total>=need and black>pips) or self.mana_boost(need):
                        return
                searches.append(a)
        if ready and SHRED in self.act and total>=5 and black>=3: return
        kill = self.removal(0,{c["id"] for c in rivals})
        if kill: return kill
        if top_plan and top_plan[1] in (*KILL,SHATTER) and ready and self.me["life"]>1:
            return self.act[DOOM]
        if DOOM in self.grave and REANIMATE not in self.hand: return
        spent = self.hand | set(self.grave) | {c["name"] for c in self.me["exile"]}
        exposed = [c for c in rivals if not any(sdk.has_keyword(c,k) for k in
                   ("Ward","Hexproof","Shroud","Protection"))]
        shatter = any(not any(other["controller"]==c["controller"] and
                      (other.get("power") is not None or other.get("loyalty") is not None)
                      and other!=c and cost(other["name"])>=cost(DOOM) for other in self.board)
                      for c in rivals)
        for a in searches:
            n = self.names.get(a.get("card",a.get("source")))
            if n==GRASP: continue
            mana,pips = self.search_cost(a)
            draw = n in TOP and not (n==AVARICE and pips==3)
            if draw and not ready: continue
            life = self.me["life"]-LIFE_LOSS.get(n,0)-int(draw)-(3 if n==AVARICE and not draw else 0)
            if life<=0: continue
            left = total-mana-(n==WISH and a["kind"]=="cast")
            if left<0: continue
            answers = []
            if shatter and (len(rivals)>1 or not exposed) and left>=3-int(JET in self.field) and black>pips:
                answers.append(SHATTER)
            if self.doom and exposed: answers.append("Deadly Rollick")
            if left>=1-int(JET in self.field) and life>4 and any((c.get("toughness") or 0)<=5 for c in exposed):
                answers.append("Dismember")
            if exposed and left>=2-int(JET in self.field) and black>pips:
                answers.extend((BALEFUL,"Go for the Throat",INFERNAL))
            if exposed and left>=4-int(JET in self.field) and black>pips: answers.append("Deadly Rollick")
            self.answers = tuple(k for k in answers if k not in spent)
            if self.answers: return a

    def safe_payment(self, action):
        """Autopay can reject a listed action if its sources cost lethal life."""
        if not action or action["kind"] not in ("activate","cast","activateMana"): return action
        n = self.names.get(action.get("card",action.get("source")))
        life = self.me["life"]
        if action["kind"]=="activateMana":
            return action if life>PAIN.get(n,0) else None
        alt = action["choices"].get("alt") is not None
        reserve = LIFE_LOSS.get(n,0)+(action["choices"].get("phyrexianLife") or 0)
        if n==REANIMATE: reserve += 4
        if alt and n=="Snuff Out": reserve += 4
        actions = self.p.actions("activateMana")
        risk = sum(PAIN.get(self.names.get(i),0) for i in {a["source"] for a in actions})
        if not risk or risk+reserve<life: return action
        # Pay from the pool first. Use reliable unrestricted sources, then
        # cheap pain lands one at a time, re-evaluating life after each tap.
        pool = self.me["manaPool"]
        if action["kind"]=="activate":
            total,black = {WITCH:(2,1), SHRED:(3,2), "Plaza of Heroes":(3,0)}.get(n,
                          (2,0) if n in DRAW_LANDS else (1,0))
            if n in (DOOM,MIRROR,BRIDGE,BEACON,GREAVES,*FETCH): total,black=0,0
            if n==BLAST: total,black=(2*action["choices"].get("x",0) or 3),0
            if n==SYLEX: total,black=action["choices"].get("x",0),0
            if n==BELL: total,black=0,0
        elif n==PETAL or alt and n in (FORCE,UNMASK,"Deadly Rollick","Snuff Out"):
            total,black=0,0
        else:
            total,black = self.search_cost(action)
            if n==DOOM: total,black=self.needed,2
            elif n==BALEFUL and alt: total,black=2,1
            elif n in (WITCH,"The Soul Stone"): total,black=2,1
            elif n==INVERT: total,black=4,2
            elif n==EXILE: total,black=5,0
            elif n in (FELL,FORCE): black=2
            elif n in RAMP-{PET,JET} or n in (*EQUIP,GRID,BRIDGE,ELIXIR,MIRROR,JET,BELL,SYLEX):
                total,black=(2 if n==CHALICE else cost(n)),0
            elif n=="Dismember": total,black=3-reserve//2,2-reserve//2
        if sum(pool)>=total and pool[2]>=black:
            # Even alternative and zero-mana costs can be taxed.
            if action["kind"]=="cast":
                if self.enemy & {"Thalia, Guardian of Thraben","Trinisphere","Sphere of Resistance",
                                 "Grand Arbiter Augustin IV","Lodestone Golem","Thorn of Amethyst",
                                 "Damping Sphere","Disruptor Flute"}: return
                if GRID in self.enemy|self.field.keys() and self.p.view["active"]!=self.p.seat: return
            elif "Suppression Field" in self.enemy:
                return
            return action
        options = []
        for a in actions:
            if a["source"]==action.get("source"): continue
            name = self.names.get(a["source"])
            if a.get("color") not in (None,"B","C") or name==UNT: continue
            if name not in LANDS | RAMP or name in FETCH: continue
            if name in {VEIN,EBON} and a.get("index")!=0: continue
            if name==CAVERN and n!=DOOM and a.get("color")=="B": continue
            pain = PAIN.get(name,0)
            if pain+reserve>=life: continue
            colored = a.get("color")=="B" or (name in BLACK-LIMITED-{CAVERN} and a.get("color") is None)
            options.append(((pain,pool[2]<black and not colored,name in (PET,PETAL),name!=SOL),a))
        if options: return min(options,key=lambda item:item[0])[1]

    def prepare_mana(self, action):
        """Spend colorless sources first so a search leaves black for Consultation."""
        if not action or action["kind"]!="cast" or self.stack:
            return action
        if self.reserving: return action
        name = self.names.get(action["card"])
        if name in DISCARD and action["choices"].get("alt") is None and not self.me["manaPool"][2]:
            # Avoid sacrificing single-use black sources to automatic payment.
            for a in self.p.actions("activateMana"):
                if self.names.get(a["source"]) in BLACK-{CAVERN,BOG} and a.get("color") in (None,"B") and a.get("index")==0:
                    return a
        if name==DOOM:
            for a in self.p.actions("activateMana"):
                n = self.names.get(a["source"])
                if n==CAVERN and a.get("color")=="B":
                    return a
                if n==HALL and self.me["life"]>7 and not sum(self.me["manaPool"]):
                    return a
        if name in (*TUTORS, WISH, AVARICE, GRID, DOOM, GORYO, *EQUIP):
            if name=="Beseech the Queen":
                return action
            generic = {DOOM:2+(tax if DOOM not in self.hand else 0), WISH:1, AVARICE:2, GRID:2,
                       BARGAIN:2,RHYSTIC:2,
                       "Diabolic Tutor":2,"Mastermind's Acquisition":2,"Splinter's Technique":3,
                       "Grim Servant":3,GREAVES:2,BOOTS:2}.get(name,1)
            if JET in self.field and name not in (GRID,*EQUIP):
                generic -= 1
            if generic>self.me["manaPool"][5]:
                for a in self.p.actions("activateMana"):
                    n = self.names.get(a["source"])
                    if n in {SOL,CITY,VEIN,BEACON,*DRAW_LANDS,"Mind Stone","Thought Vessel","Liquimetal Torque",
                             "Prismatic Lens",CHALICE,"Fractured Powerstone",CAVERN,HALL} and a.get("index")==0:
                        if n==HALL and (self.me["life"]<=7 or name==DOOM): continue
                        if n==CAVERN and a.get("color") not in (None,"C"): continue
                        return a
        return action

    def survivable(self, action, name):
        # Evaluate the actual payment alternative. Paying mana for the same
        # removal spell can remain legal and safe at low life.
        choices = action["choices"]
        loss = LIFE_LOSS.get(name,0) + (choices.get("phyrexianLife") or 0)
        if name=="Snuff Out" and choices.get("alt") is not None:
            loss += 4
        if name in (REANIMATE,IMP):
            loss += max((cost(self.names.get(t.get("object"))) for t in sdk.action_targets(action)),default=0)
        return loss<self.me["life"]

    def hold_draw(self):
        """Keep an instant draw available against a competing finish."""
        if not self.guard or self.doom or BELL in self.act or not any(n in self.act for n in DRAW_LANDS):
            return False
        if self.me["life"]<10: return False
        # At a table of Doom decks even a clear board can turn into a
        # same-turn Goryo's Vengeance win. Keep the draw up through that
        # window when a rival is set up to reanimate and we can't win yet.
        recursion = (self.mirrors==set(self.foes) and len(self.mirrors)>1
                     and any(self.foes[i]["handCount"] and not any(
                         c["name"]==GORYO for c in self.foes[i]["graveyard"]+self.foes[i]["exile"])
                         for i in self.dead_rivals))
        if not self.rivals and not recursion:
            return False
        # One restriction can disappear just before an opponent's untap.
        if self.shared and (len(self.shared)>1 or not self.rivals or
                            not (self.enemy & {WISH,BLAST,SYLEX} and len(self.mirrors)>=2)):
            return False
        if self.finish and DOOM in self.cast and self.mana>self.needed and (
                BRIDGE in self.act or HALL in self.available or self.field.keys() & {GREAVES,ELIXIR}):
            return False
        return True

    def spare_play(self):
        """Spend only mana beyond the draw activation, prepaying from other sources."""
        self.reserving = True
        if len(self.rivals)==1 and not self.shared:
            # A single forced draw cannot reliably beat Pact with one left.
            defense = self.defend()
            if defense: return defense
            if DOOM in self.cast and "Deadly Rollick" in self.hand:
                return self.cast[DOOM]
        draw = next(self.act[n]["source"] for n in DRAW_LANDS if n in self.act)
        total,black = self.resources(renewable=True)
        budget = total-3
        if budget<1: return
        plays = []
        if DOOM in self.cast and not self.doom:
            plays.append((self.cast[DOOM],self.needed,2))
        for a,n in self.spells:
            if n in (REANIMATE,ANIMATE) and not self.doom and not self.enemy & GRAVE_LOCKS and any(
                    self.names.get(t.get("object"))==DOOM for t in sdk.action_targets(a)):
                plays.append((a,cost(n),1))
        discard = self.disruption(1)
        if discard: plays.append((discard,1,1))
        for n in (SOL,*ROCKS,GREAVES,BRIDGE,BOOTS,LAVA,ELIXIR):
            if n in self.cast:
                plays.append((self.cast[n],2 if n==CHALICE else cost(n),int(n=="The Soul Stone")))
        pool = self.me["manaPool"]
        for action,price,pips in plays:
            if price>budget or pips>black: continue
            if sum(pool)>=price and pool[2]>=pips: return action
            sources = []
            for a in self.p.actions("activateMana"):
                n = self.names.get(a["source"])
                if a["source"]==draw or n in (PET,PETAL,UNT,CAVERN,HALL) or a.get("index")!=0: continue
                if a.get("color") not in (None,"C","B") or n not in LANDS | RAMP: continue
                value = 1+(n in (SOL,CITY,BOG))
                if total-sum(pool)-value<3: continue
                colored = a.get("color")=="B" or n in (BLACK-LIMITED) | {"Arcane Signet","Charcoal Diamond","The Soul Stone"}
                if pool[2]<pips and not colored: continue
                sources.append(((n!=SOL,PAIN.get(n,0),-value),a))
            if sources: return min(sources,key=lambda pair:pair[0])[1]

    def draw_land_tutor(self):
        if (self.doom or not self.unblocked or self.shared or set(DRAW_OUTLETS).intersection(self.hand|self.field.keys())
                or DOOM in self.grave or self.finish
                or not self.guard or len(self.mirrors)<2):
            return
        spent = set(self.grave) | {c["name"] for c in self.me["exile"]}
        plan = tuple(n for n in DRAW_LANDS if n not in spent)
        if not plan: return
        search = self.act.get(WISH) or self.tutor_spell(("Grim Tutor","Beseech the Queen",BARGAIN,
                      "Diabolic Tutor","Mastermind's Acquisition","Splinter's Technique","Beseech the Mirror",RHYSTIC))
        if search and self.resources()[0]>=self.search_cost(search)[0]+2:
            self.answers = plan
            return search

    def priority(self):
        p = self.p
        self.reserving = False
        self.spells = [(a,self.names.get(a['card'])) for a in p.actions('cast')]
        self.spells = [(a,n) for a,n in self.spells if self.survivable(a,n)]
        cast = self.cast = {n:a for a,n in reversed(self.spells)}
        act = self.act = {self.names.get(a['source']):a for a in p.actions("activate")}
        if PACT in cast or CONSULT in cast and not self.draw_open: self.finish = True
        # Make the opponent draw after their library has been exiled,
        # before the pending ability checks for an empty library.
        empty_foes = {i for i,s in self.foes.items() if s["libraryCount"]==0}
        outlets = [act[n] for n in (BELL,*DRAW_LANDS) if n in act]
        # With one remaining, the first draw exposes the opponent to a
        # second outlet, Baleful Mastery, or another player's intervention.
        # Let the first resolve before committing the second.
        last_card = {item["controller"] for item in self.stack if item["controller"] in self.foes
                     and self.foes[item["controller"]]["libraryCount"]==1
                     and item["source"]["name"]==DOOM and not item["isSpell"]}
        if last_card and self.lib and not any(item["source"]["name"] in DRAW_OUTLETS
                                             or item["source"]["name"]==BALEFUL for item in self.stack):
            if outlets: return outlets[0]
            for a,n in self.spells:
                if n==BALEFUL and a["choices"].get("alt") is not None and any(
                        self.cards.get(t.get("object"),{}).get("controller") in self.foes for t in sdk.action_targets(a)):
                    return a
        if empty_foes and self.lib:
            for land in (BELL,*DRAW_LANDS):
                if land in act: return act[land]
            for a,n in self.spells:
                if n==BALEFUL and a["choices"].get("alt") is not None and any(
                        self.cards.get(t.get("object"),{}).get("controller") in self.foes for t in sdk.action_targets(a)):
                    return a
        # A spell may be paid for in several ways. Restrict the choices here to
        # complete, engine-offered actions, including the selected additional costs.
        cast.pop(CHALICE,None)
        for a,n in self.spells:
            ch = a["choices"]
            if n==CHALICE and ch.get("times")==1:
                cast[n]=a
            if n in ("Mastermind's Acquisition",AVARICE) and ch.get("modes")==[0]:
                cast[n]=a
        empty = cast.get(CONSULT) or act.get(MIRROR) or act.get(WITCH) or cast.get(PACT)
        # Pact can leave one card. With an active forced draw, wait for
        # a safe window instead of exiling everything into a visible loss.
        if self.draw_open:
            empty = cast.get(PACT)
            if not empty and self.can_exile_all: empty = cast.get(CONSULT) or act.get(WITCH)
            if not empty and self.can_mirror: empty = act.get(MIRROR)
        if ANGEL in self.enemy:
            empty = None
            cast.pop(INVERT,None)
            if self.lib<=1: act.pop(DOOM,None)
        if self.lib<=1 and DOOM in act:
            return act[DOOM]
        if not self.stack and GORYO in cast and DOOM in self.grave and not self.doom and self.haste_win():
            for a,n in self.spells:
                if n==GORYO and any(self.names.get(t.get("object"))==DOOM and self.cards[t["object"]]["owner"]==p.seat for t in sdk.action_targets(a)):
                    return a
        if self.stack:
            top = self.stack[-1]
            if top["controller"] == p.seat:
                if top["source"]["name"]==DOOM and not top["isSpell"] and self.lib>1:
                    return empty
                return
            # With a winning activation available, respond even to removal.
            if empty and DOOM in act:
                return act[DOOM]
            ids = [t.get("object") for t in targets(top)]
            # Remove a reanimation target before it enters with haste.
            dead = {i for i in ids if self.names.get(i)==DOOM and any(
                    c["id"]==i for s in p.view["seats"] for c in s["graveyard"])}
            if dead:
                if GORYO in cast and DOOM in self.grave and self.haste_win():
                    return cast[GORYO]
                for a,n in self.spells:
                    if n==SHRED and len(sdk.action_targets(a))==1 and sdk.action_targets(a)[0].get("object") in dead:
                        return a
            if self.doom and self.doom["id"] in ids:
                protect = next((a for a in p.actions("activate") if self.names.get(a["source"])=="Plaza of Heroes"
                              and {"object":self.doom["id"]} in sdk.action_targets(a)),None)
                if protect: return protect
            if self.doom and self.doom["id"] in ids and DOOM in act and self.me["life"]>1:
                return act[DOOM]
            aimed = any(self.names.get(i) in {DOOM, CONSULT, PACT, WITCH, MIRROR, INVERT} and
                        self.cards[i].get("controller")==p.seat for i in ids)
            if aimed and top["isSpell"]:
                return next((a for a,n in self.spells if n==IMP and {"object":top["source"]["id"]} in sdk.action_targets(a)),None)
            if top["source"]["name"]==BRIDGE and not top["isSpell"]:
                return self.removal(40,{c["id"] for c in self.board if c["controller"]==top["controller"] and c["name"]==DOOM})
            if top["source"]["name"] in (*EQUIP,"Lavaspur Boots","Whispersilk Cloak","Champion's Helm","Mithril Coat",
                                         "Tyvar's Stand","Tamiyo's Safekeeping","Snakeskin Veil","Blacksmith's Skill"):
                protected = {i for i in ids if self.cards.get(i,{}).get("controller")==top["controller"]}
                if protected:
                    return self.removal(24,protected)
            return
        if empty and DOOM in act:
            return act[DOOM]
        if not self.main:
            if self.hold_draw(): return
            if not self.doom and self.p.view["active"]!=p.seat and self.p.view["step"]=="end" and VAMP in cast and self.unblocked and not self.finish:
                return cast[VAMP]
            if p.view["active"]!=p.seat:
                return self.removal(24)
            return
        if self.stranded and BEACON in act:
            return act[BEACON]
        if self.unblocked and self.me["life"]>1:
            fetch = next((a for n,a in act.items() if n in FETCH),None)
            if fetch: return fetch
        if self.doom and not self.doom["tapped"] and DOOM not in act and BRIDGE in act and not self.enemy & (ARTIFACT_LOCKS|LOCKS):
            return act[BRIDGE]
        if p.actions("playLand"):
            before_land = self.draw_land_tutor()
            if before_land: return before_land
        land = self.choose_land()
        if land:
            return land
        if PETAL in cast:
            return cast[PETAL]
        if SYLEX in act:
            sweep = self.emergency_sweep()
            if sweep: return sweep
        if BELL in cast and self.guard and not self.doom and not self.shared and DOOM not in cast:
            return cast[BELL]
        if self.hold_draw():
            return self.spare_play()
        # A rival can remove the last restriction and win before we untap.
        # Even if our own commander is out, preserve the response when
        # neither a safe finish nor enough mana for a tutor plus draw exists.
        if (self.doom and self.rivals and self.save_lock and not self.finish
                and any(n in act for n in DRAW_LANDS) and self.me["life"]>=10
                and self.resources(renewable=True)[0]<6):
            return self.spare_play()
        if SOL in cast:
            return cast[SOL]
        unlock = self.unlock()
        if unlock: return unlock
        if (not self.unblocked and not top_plan) or any(c["name"] in HATE and c["controller"] in self.foes for c in self.board):
            a = self.removal(60)
            if a:
                return a
        if not self.doom and (DOOM in self.grave or self.dead_rivals) and not self.enemy & GRAVE_LOCKS:
            for spell in (REANIMATE,ANIMATE):
                for a,n in self.spells:
                    if n==spell and any(self.names.get(t.get("object"))==DOOM for t in sdk.action_targets(a)):
                        return a
        defense = self.defend()
        if defense: return defense
        rock = next((cast[n] for n in ROCKS if n in cast),None)
        if not self.doom:
            if tax and BEACON in act and DOOM not in self.hand and DOOM not in self.grave:
                return act[BEACON]
            if DOOM in cast:
                haste = self.field.keys() & {GREAVES,ELIXIR} or HALL in self.available or BRIDGE in act
                reserve = (1 if CONSULT in self.hand else 2 if PACT in self.hand else 0) if haste else 0
                if self.hand.intersection(DISCARD):
                    a = self.disruption(int(self.spare_black(self.needed+reserve,2+reserve)))
                    if a: return a
                if self.mana>=self.needed+2 and GREAVES in cast:
                    return cast[GREAVES]
                return cast[DOOM]
            if (self.dead_rivals and not self.enemy & GRAVE_LOCKS and self.unblocked
                    and REANIMATE not in self.grave and self.me["life"]>7 and self.mana>=3):
                search = self.act.get(WISH) or self.tutor_spell(tuple(n for n in (*TUTORS[:-1],WISH) if n!=GRASP))
                if search and self.spare_black(*self.search_cost(search)):
                    self.answers = (REANIMATE,ANIMATE)
                    return search
            # Commander tax is irrelevant to a recovery tutor. Use it before
            # spending mana on rocks or rituals to reach the recast cost.
            if (DOOM in self.grave and not self.enemy & GRAVE_LOCKS
                    and (REANIMATE not in self.hand or self.me["life"]<=4)
                    and not (GORYO in self.hand and self.finish)):
                if WISH in act and self.unblocked: return act[WISH]
                recover = self.tutor_spell(tuple(n for n in (*TUTORS[:-1],WISH,*TOP,SHRED,RHYSTIC) if n!=GRASP))
                if recover: return recover
            boost = self.mana_boost(self.needed,True)
            if boost:
                return boost
            if tax and "Deadly Rollick" in cast and self.mana<self.needed:
                urgent = self.removal(40)
                if urgent: return urgent
            if self.mana<self.needed-1 or len(self.land)<3 and not self.hand.intersection(LANDS):
                if rock: return rock
                if not top_plan and BAUBLE in act: return act[BAUBLE]
                if PET in cast: return cast[PET]
            # Use the setup turn for protection. A tutor can wait for the
            # untap, but playing equipment after Doom leaves him exposed.
            if (self.hand & FIND and self.mana + bool(self.hand & LANDS) >= self.needed
                    and not self.field.keys() & set(EQUIP) and HALL not in self.available
                    and max(self.danger.values(),default=0)>=6):
                for n in (GREAVES,BRIDGE,BOOTS,LAVA):
                    if n in cast: return cast[n]
            if not self.finish and WITCH in cast:
                return cast[WITCH]
            if (self.finish or self.hand.intersection({MIRROR,INVERT}) or WISH in self.field) and (not tax or len(self.land)+1>=self.needed):
                for n in (GREAVES,BRIDGE,GRID,BOOTS,LAVA,ELIXIR):
                    if n in cast: return cast[n]
            if not self.finish or tax or len(self.land)<3:
                early = self.tutor_spell((VAMP,SYM,WISH,*TUTORS,"Cruel Tutor",AVARICE,SHRED))
                if early: return self.protect_search(early)
            if WISH in act and tax and self.unblocked:
                return act[WISH]
        else:
            if DOOM in act:
                if GRID in cast and max(self.danger.values(),default=0)>=6:
                    needed = [cost(n)+1-int(JET in self.field) for n in TUTORS if n in cast]
                    if MIRROR in cast: needed.append(5)
                    if INVERT in cast and len(self.grave)<=1: needed.append(4)
                    if WISH in act: needed.append(2)
                    if needed and self.mana>=2+min(needed):
                        return cast[GRID]
                if INVERT in cast and len(self.grave)<=1:
                    return cast[INVERT]
                if MIRROR in cast:
                    return cast[MIRROR]
                if WISH in act and self.unblocked:
                    return self.protect_search(act[WISH],True)
                # Reserve one black mana for Consultation after the search.
                if not self.finish:
                    for n in (TUTOR, WISH, *TUTORS[1:], MIRROR, INVERT):
                        if n not in self.hand or n==INVERT and len(self.grave)>1:
                            continue
                        need = {WISH:4, "Beseech the Queen":4, MIRROR:5, INVERT:4}.get(n,cost(n)+1)
                        boost = self.mana_boost(need)
                        if boost: return boost
                        break
                    a = self.tutor_spell((TUTOR,WISH,*TUTORS[1:]))
                    if a: return self.protect_search(a,True)
                    if AVARICE in cast and self.spare_black(5-int(JET in self.field),3):
                        a = self.tutor_spell((AVARICE,))
                        if a and a["choices"].get("modes")==[0,1]: return self.protect_search(a,True)
            if not self.doom["tapped"] or GREAVES in self.field:
                for a in p.actions("activate"):
                    src = self.field.get(self.names.get(a["source"]),{})
                    if src.get("name") in EQUIP and src.get("attachedTo")!=self.doom["id"] and {"object":self.doom["id"]} in sdk.action_targets(a):
                        if not sdk.has_keyword(self.doom,"haste") or src.get("name")==GREAVES:
                            return a
            if self.doom["tapped"]:
                for a in p.actions("activate"):
                    if self.names.get(a["source"])==ELIXIR and {"object":self.doom["id"]} in sdk.action_targets(a):
                        return a
            if self.finish and DOOM not in act:
                for n in (GREAVES,BOOTS,LAVA,ELIXIR,GRID):
                    if n in cast: return cast[n]
                if IMP in self.hand and self.mana>=2: return
            if not self.finish:
                if WISH in act and self.unblocked: return act[WISH]
                for n in (WITCH,MIRROR):
                    if n in cast: return cast[n]
                a = self.tutor_spell((TUTOR,WISH,*TUTORS[1:],SHRED,AVARICE,VAMP,SYM,"Cruel Tutor"))
                if a: return a
            if DOOM in act and self.me["life"]>1:
                return act[DOOM]
        if WITCH in self.field and len(self.me["hand"])==1 and self.doom:
            return
        if BELL in cast and self.mirrors: return cast[BELL]
        if GRID in cast: return cast[GRID]
        budget = None
        if not self.doom and self.hand.intersection(DISCARD) and self.field.keys() & {PETAL,PET}:
            total,black = self.resources(renewable=True)
            budget = int(bool(black and total))
        a = self.disruption(budget)
        if a: return a
        if not top_plan and BAUBLE in act: return act[BAUBLE]
        if rock: return rock
        for n in (PET,BAUBLE,GREAVES,BRIDGE,BOOTS,LAVA,ELIXIR):
            if n in cast: return cast[n]
        if "Mind Stone" in act and self.mana>=5 and not self.finish:
            return act["Mind Stone"]
        return self.removal(15)

    def search(self, options):
        global top_plan
        by_name = {self.names.get(i):k for k,i in enumerate(options)}
        choices = []
        if last_search in FETCH:
            for n in ("Swamp","Snow-Covered Swamp","Witch's Cottage"):
                if n in by_name: return by_name[n]
        if last_search==GRASP and any(self.cards.get(i,{}).get("owner") in self.foes for i in options):
            instant = (PACT,CONSULT) if self.draw_risk else (CONSULT,PACT)
            for name in (*instant,"Dismember",TUTOR,REANIMATE,VAMP,SOL,DARK,MIRROR,WITCH,"Deadly Rollick"):
                if name in by_name: return by_name[name]
        if self.stranded or self.enemy & (LOCKS | ARTIFACT_LOCKS) or self.auras:
            # Search costs can change which alternative payments are safe.
            paid = 2 - min(2,(self.me["life"]-1)//2)
            mana = {"Deadly Rollick":0 if self.doom else 4, "Go for the Throat":2,
                    "Snuff Out":0 if self.me["life"]>4 and ("Swamp" in self.land or "Urborg, Tomb of Yawgmoth" in self.field) else 4,
                    "Dismember":1+paid}
            # Lands and ordinary spells use their catalog mana values.
            if set(answer_plan) & {TORMENT,SYLEX,EXILE,BLAST,PACT,CONSULT}:
                choices.extend(answer_plan)
            else:
                choices.extend(sorted(answer_plan,key=lambda n:mana.get(n,cost(n))))
        if DOOM in self.grave and not self.enemy & GRAVE_LOCKS:
            if self.haste_win() or self.me["life"]<=4:
                choices.append(GORYO)
            if self.me["life"]>4: choices.append(REANIMATE)
            choices.append(ANIMATE)
            if self.haste_win(next_turn=True):
                choices.append(GORYO)
        if DOOM in self.enemy or self.dead_rivals and not self.doom:
            choices.extend(answer_plan)
        if last_search == SHRED and not self.finish:
            choices.extend((PACT,TUTOR))
        backup = self.hand & (FIND - {SHRED, WITCH}) or WISH in self.field
        if (not self.doom and len(self.mirrors)>=2 and DOOM not in self.grave and not self.shared
                and not set(DRAW_OUTLETS).intersection(self.hand|self.field.keys())
                and len(self.land)>=2 and (self.finish or len(self.mirrors)>=3)):
            choices.extend(DRAW_LANDS)
        if (last_search in (VAMP,SYM) and not self.doom and not tax and DOOM not in self.grave
                and len(self.land)==1 and self.hand & (BLACK-TAPPED-{CAVERN})
                and self.hand & {CONSULT,PACT,TUTOR,WISH,"Grim Tutor",BARGAIN,"Beseech the Queen"}
                and not self.hand & {DARK,SOL} and SOL not in self.field):
            choices.append(DARK)
        if not self.doom and (self.finish or backup) and DOOM not in self.grave:
            if tax or (len(self.land)<3 and not self.field.keys() & RAMP):
                choices += [SOL,DARK,CITY]
            if self.finish:
                choices += [GREAVES, CAVERN, GRID, DARK]
        if not self.finish:
            mana,black = self.resources()
            immediate = (self.doom and not self.doom["tapped"] and not self.auras and not self.shared
                         and last_search not in TOP and not self.draw_open and mana==1 and black)
            if self.draw_open and self.mirror_buffer:
                choices.extend((PACT,MIRROR,CONSULT))
            else:
                choices.extend((PACT,CONSULT) if self.draw_risk and not immediate else (CONSULT,PACT))
            if self.doom:
                if len(self.grave)<=1:
                    choices.append(INVERT)
                choices += [MIRROR,WITCH,TUTOR]
            else:
                choices += [TUTOR,WITCH,MIRROR,INVERT]
        choices += [DARK,SOL,TUTOR,GREAVES,WITCH,VAMP,BOG,CITY,"Swamp"]
        for name in choices:
            if name in by_name:
                if last_search in TOP:
                    top_plan = (self.lib,name)
                return by_name[name]
        return 0

    def keep_value(self,n):
        if n==DOOM: return 150
        if n in FIND: return 80+reach(n)
        if n in (REANIMATE,ANIMATE,GORYO,GREAVES,IMP,DARK,SOL): return 70
        if n in DRAW_OUTLETS and self.mirrors: return 75
        if n in LANDS: return 5 if len(self.land)>=4 else 58
        if n in RAMP: return 10 if len(self.land)>=4 else 50
        return 35

    def pick(self):
        p = self.p
        opts = p.options
        d = p.decision
        count = d["min"]
        order = list(range(len(opts)))
        if not order: return p.pick([])
        if p.kind=="pickCards":
            hand_ids = {c["id"] for c in self.me["hand"]}
            if (last_search==MIRROR and d["min"]==0 and d["max"]>0
                    and set(opts).issubset({c["id"] for c in self.me["exile"]})):
                return p.pick([0])
            if p.purpose=="search" and not hand_ids.intersection(opts):
                first = self.search(opts)
                order.remove(first)
                order.insert(0,first)
                count = min(d["max"],max(1,count))
            elif any(self.cards.get(i,{}).get('owner') in self.foes for i in opts) and not hand_ids.intersection(opts):
                engines = {c["controller"] for c in self.board if c["name"] in FAST_LEADERS}
                engines.update(i for i in self.foes if DOOM in leaders[i])
                order.sort(key=lambda i:-disruption(self.names.get(opts[i]),self.cards.get(opts[i],{}).get("owner") in engines))
            else:
                order.sort(key=lambda i:self.keep_value(self.names.get(opts[i])))
                if p.purpose in ("scry","surveil"):
                    count = max(count,min(d["max"],sum(self.keep_value(self.names.get(i))<35 for i in opts)))
        elif p.kind=="pickOptions":
            bounce = DOOM in self.hand or any(o.get("kind")=="destination" and isinstance(o.get("value"),dict)
                                               and o["value"].get("zone")=="hand" for o in opts)
            stay = p.purpose=="commandZone" and (bounce or DOOM in self.grave and self.keep_in_grave())
            def preference(i):
                o = opts[i]
                k,v = o.get("kind"),o.get("value")
                if stay and k=="destination" and isinstance(v,dict) and v.get("zone")=="hand": return 30
                if k=="destination" and isinstance(v,dict) and v.get("zone")=="command": return -20 if stay else 20
                if k=="player":
                    if v in self.foes and self.foes[v]["libraryCount"]<=1: return 50-self.foes[v]["libraryCount"]
                    return -self.danger.get(v,0)
                if v in ("B","Human","Swamp"): return 10
                if k=="yes":
                    # Pact has already exiled the offered card. Leave one
                    # draw for Doom or an opposing Mikokoro activation.
                    if p.purpose=="optional" and (last_search==PACT or self.names.get(d.get("source"))==PACT):
                        return 10 if self.lib==1 else -10
                    if p.purpose=="payCost" and self.names.get(d.get("source")) in ("Mystic Remora","Rhystic Study","Smothering Tithe","Esper Sentinel","Wandering Archaic"):
                        return -10
                    return -10 if stay else 5
                if k=="no": return 0
                return 1
            order.sort(key=preference,reverse=True)
        else:
            def priority(i):
                t = opts[i]
                c = self.cards.get(t.get('object'))
                if c:
                    if c["name"]==IMP: return 200
                    if c["controller"]==p.seat: return -100
                    return self.threat(c)
                return self.danger.get(t.get("player"),-10)
            order.sort(key=priority,reverse=True)
        return p.pick(order[:count])

    def attack(self):
        # There is no required-attacker list. Cover every free attacker once,
        # including tokens and creatures given to us for the turn.
        options = {}
        for a,t in self.p.attacks or ():
            options.setdefault(a, []).append(t)
        limit = len(options)
        room = dict.fromkeys(self.foes, limit)
        risk = dict.fromkeys(self.foes, 0)
        goaders = set()
        for c in self.board:
            i,n = c["controller"],c["name"]
            if n in ("Silent Arbiter","Dueling Grounds"):
                limit = min(limit,1)
            elif n=="Caverns of Despair":
                limit = min(limit,2)
            if i not in room: continue
            if n in ("Propaganda","Ghostly Prison","Sphere of Safety","Windborn Muse",
                     "Norn's Annex","Archon of Absolution","Baird, Steward of Argive",
                     "Koskun Falls","Collective Restraint","Elephant Grass") or (
                    n=="Archangel of Tithes" and not c["tapped"]):
                room[i] = 0
            if n=="Crawlspace": room[i] = min(room[i],2)
            if n=="Judoon Enforcers" or (n=="Mirri, Weatherlight Duelist" and c["tapped"]):
                room[i] = min(room[i],1)
            if n in ("Marisi, Breaker of the Coil","Komainu Battle Armor","Geode Rager",
                     "Agitator Ant","Baeloth Barrityl, Entertainer","Bloodthirsty Blade",
                     "Karazikar, the Eye Tyrant","Bothersome Quasit") or n.startswith("Vow of "):
                goaders.add(i)
            if not c["tapped"] and c.get("power") is not None:
                risk[i] += max(1,c["power"]) + 10*sdk.has_keyword(c,"deathtouch")
        pairs = []
        def priority(a):
            c = self.cards.get(a,{})
            return (c.get("owner")==self.p.seat, len(options[a]), c.get("name") in (DOOM,WITCH))
        for a in sorted(options,key=priority):
            if len(pairs)>=limit: break
            owner = self.cards.get(a,{}).get("owner")
            players = [t for t in options[a] if room.get(t.get("player"),0)]
            if players:
                def score(t):
                    i = t["player"]
                    return (i==owner, i in goaders, risk[i], self.foes[i]["life"])
                target = min(players,key=score)
                room[target["player"]] -= 1
            else:
                target = next((t for t in options[a] if "object" in t and
                               room.get(self.cards.get(t["object"],{}).get("controller"),0)),None)
                if not target: continue
            pairs.append((a,target))
        return sdk.attack(pairs)

    def block(self):
        p = self.p
        pairs = []
        used = set()
        attackers = [self.cards[i] for i in p.decision["attackers"] if i in self.cards]
        board = {c["name"] for c in self.board}
        limit = len(p.blocks or ())
        if board & {"Silent Arbiter","Dueling Grounds"} or any(c["name"]=="Mirri, Weatherlight Duelist" for c in attackers):
            limit = 1
        elif "Caverns of Despair" in board:
            limit = 2
        force_all = bool(board & {"Grand Melee","Invasion Plans"})
        lure = {c["id"] for c in attackers if c["name"] in {
            "Taunting Elf","Shinen of Life's Roar","Ochran Assassin","Golgari Decoy",
            "Prized Unicorn","Elvish Bard","Nath's Elite","Nessian Boar","Noble Quarry",
            "Treeshaker Chimera","Breaker of Armies"}}
        lure.update(c.get("attachedTo") for c in self.board if c["name"] in {
            "Lure","Nemesis Mask","Noble Quarry","Tempting Licid","Indrik Umbra"})
        # Fulfil visible requirements before voluntary blocks. Assign a whole
        # group at once so a lone blocker never gets committed to menace.
        choices = {}
        for b,a in p.blocks or ():
            if b in self.cards:
                choices.setdefault(a,[]).append(b)
        forced = [c for c in attackers if force_all or c["id"] in lure]
        def order(c):
            commander = c["name"] in leaders.get(c.get("owner"),()) and (c.get("power") or 0)>=5
            return (c["id"] not in lure, not commander, not sdk.has_keyword(c,"menace"),
                    sdk.has_keyword(c,"deathtouch"), c.get("power") or 0)
        covered = set()
        for c in sorted(forced,key=order):
            a = c["id"]
            group = [b for b in choices.get(a,()) if b not in used][:limit-len(pairs)]
            if len(group)<1+sdk.has_keyword(c,"menace"): continue
            pairs.extend((b,a) for b in group)
            used.update(group)
            covered.add(a)
        attackers = [c for c in attackers if c["id"] not in covered]
        incoming = sum(max(c.get("power") or 0,0)*(1+sdk.has_keyword(c,"double strike")) for c in attackers)
        for c in sorted(attackers,key=lambda c:-(c.get("power") or 0)):
            if len(pairs)>=limit: break
            if sdk.has_keyword(c,"menace"): continue
            power = (c.get("power") or 0)*(1+sdk.has_keyword(c,"double strike"))
            a = c["id"]
            for b in choices.get(a,()):
                if b in used: continue
                blocker = self.cards[b]
                safe = (blocker.get("toughness") or 0)-blocker.get("damage",0)>power and not sdk.has_keyword(c,"deathtouch")
                if safe or (incoming>=self.me["life"]-3 and (blocker["name"]!=DOOM or incoming>=self.me["life"])):
                    pairs.append((b,a))
                    used.add(b)
                    if not sdk.has_keyword(c,"trample"):
                        incoming -= power
                    break
        return sdk.block(pairs)


def decide(p):
    global tax, last_search, answer_plan, hall_turn
    global observed_turn, previous_board, new_creatures
    d = p.decision
    if observed_turn!=p.view["turn"]:
        observed_turn = p.view["turn"]
        new_creatures.clear()
    current = {(c["controller"],c["name"]) for c in p.view["battlefield"] if c.get("power") is not None}
    new_creatures.update(current-previous_board)
    previous_board = current
    if p.kind=="priority" and len(p.options)==1 and p.options[0]["kind"]=="pass":
        return p.options[0]
    g = Game(p)
    if p.kind=="mulligan":
        return mulligan(p,g.names)
    if p.kind=="priority":
        a = g.safe_payment(g.prepare_mana(g.priority()))
        if a and a["kind"]=="activateMana" and g.names.get(a["source"])==HALL:
            hall_turn = p.view["turn"]
        if a and a["kind"] in ("cast","activate"):
            hall_turn = None
            last_search = g.names.get(a.get("card",a.get("source")))
            answer_plan = g.answers
        if a and a["kind"]=="cast" and any(c["id"]==a["card"] and c["name"]==DOOM for c in p.me["command"]):
            tax+=2
        return a or {"kind":"pass"}
    if p.kind in ("pickCards","pickOptions","pickTargets"):
        return g.pick()
    if p.kind=="declareBlockers": return g.block()
    if p.kind=="declareAttackers": return g.attack()
    if p.kind=="pickNumber": return sdk.number(d["min"])
    if p.kind=="arrange": return sdk.arrange([d["cards"]]+[[] for _ in d["piles"][1:]])
    if p.kind=="allocate": return sdk.allocate(d["suggested"])
    if p.kind=="nameCard":
        if not d.get("filter") and last_search in (CONSULT,WITCH) and g.tail_name:
            return sdk.name_card(g.tail_name)
        # A real nonland creature absent from our mono-black library.
        return sdk.name_card("Llanowar Elves")
    raise ValueError(p.kind)


if __name__=="__main__":
    sdk.run(decide)
