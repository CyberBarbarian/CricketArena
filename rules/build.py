"""Regenerate the checked-in pool from Scryfall Oracle Cards and SA CardDb's index."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re

SOURCE = "https://data.scryfall.io/oracle-cards/oracle-cards-20261214220203.jsonl.gz"
SHA256 = "181fcaf0969f9d4c8035e4c0b02a5715e567b0f37484d0d9d587c76833a1420f"
ENGINE = "f705f406aeff04ed08277618412f5d5f1769ffab"
POOL_SHA256 = "36276e923aa2285a710a18a20b812f2d9e3a7024fe5503f6610743615d6a67a4"
RULEBREAKERS = {
    "Maular, the Next Evolution": "large",
    "Grizzlegom, Hurloon Hero": "land",
    "Tolabow, Loch Rascal": "spell",
    "Valko Indorian": "phyrexian",
    "The Everforger": "gear",
    "The Unluckiest Planeswalker": "aura",
    "Seluma, Light of Aysen": "angel",
    "Whtz, the Bibliophile": None,  # Arena fixes deck size for every entry.
}


def playable(index):
    _, rows = json.loads(index.read_bytes())
    names = set()
    for _, outside, script in rows:
        if outside:
            continue
        faces = re.findall(r"^Name:(.+)$", script, re.M)
        if faces:
            names.add(faces[0])
            if "AlternateMode:Split" in script:
                names.add(" // ".join(faces))
    return names


def metadata(card):
    face = card.get("card_faces", [card])[0]
    name = face["name"]
    text = face.get("oracle_text", "")
    # Split cards combine both halves outside the stack. Other layouts use the front.
    types = set((card if card["layout"] == "split" else face)["type_line"].split())
    keywords = card["keywords"]
    data = {"id": "".join(sorted(card["color_identity"]))}
    creature = "Creature" in types or name == "Grist, the Hunger Tide"
    ship = bool(types & {"Spacecraft", "Vehicle"}) and "power" in face
    if ("Legendary" in types and (creature or ship)) or "can be your commander." in text:
        data["leader"] = True
    if "Background" in types and {"Legendary", "Enchantment"} <= types:
        data["background"] = True
    if "Choose a background" in keywords:
        data["choose"] = True
    if "Doctor's companion" in keywords:
        data["companion"] = True
    if face["type_line"].endswith("— Time Lord Doctor"):
        data["doctor"] = True
    if "Partner" in keywords:
        partner = re.search(r"^Partner([^(\n]*)", text, re.M)[1].strip()
        if partner.startswith("with "):
            data["with"] = partner[5:]
        else:
            data["partner"] = partner or "ordinary"
    if "choose a color before the game begins" in text:
        data["choice"] = True
    if "Basic" in types or "A deck can have any number" in text:
        data["max"] = 100
    elif "A deck can have up to" in text:
        data["max"] = {"seven": 7, "nine": 9}[text.split("up to ")[1].split()[0]]
    if "Rulebreaker" in keywords and RULEBREAKERS[name]:
        data["rule"] = RULEBREAKERS[name]
    exceptions = []
    if "Land" in types:
        exceptions.append("land")
    if "Basic" in types:
        exceptions.append("basic")
    if creature and card["cmc"] >= 7:
        exceptions.append("large")
    if types & {"Instant", "Sorcery"}:
        exceptions.append("spell")
    if "Equipment" in types or (creature and "Artifact" in types):
        exceptions.append("gear")
    if "Aura" in types:
        exceptions.append("aura")
    for subtype in ("Angel", "Phyrexian"):
        if subtype in types or "Changeling" in keywords or name == "Mistform Ultimus":
            exceptions.append(subtype.lower())
    if exceptions:
        data["exceptions"] = exceptions
    return data


def build(oracle, index):
    if hashlib.sha256(oracle.read_bytes()).hexdigest() != SHA256:
        raise ValueError(f"expected pinned download {SOURCE}")
    available = playable(index)
    pool, banned, unavailable = {}, [], []
    with gzip.open(oracle) as source:
        for line in source:
            card = json.loads(line)
            name = card["name"]
            if card["layout"] != "split":
                name = name.split(" // ")[0]
            status = card["legalities"]["commander"]
            if status == "banned":
                banned.append(name)
            if status != "legal" or any(
                p["component"] == "meld_result" and p["name"] == name
                for p in card.get("all_parts", [])
            ):
                continue
            if name not in available:
                unavailable.append(name)
                continue
            if name in pool:
                raise ValueError(f"ambiguous name {name}")
            pool[name] = metadata(card)
    for name, entry in pool.items():
        if "with" in entry and pool.get(entry["with"], {}).get("with") != name:
            raise ValueError(f"unmatched partner {name}")
    return dict(engine=ENGINE, source=SOURCE, cards=pool, banned=sorted(banned),
                unavailable=sorted(unavailable))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("oracle", type=Path)
    parser.add_argument("index", type=Path)
    args = parser.parse_args()
    data = build(args.oracle, args.index)
    print(len(data["cards"]), "cards", len(data["unavailable"]), "unavailable")
    payload = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    encoded = payload.encode("utf-8")
    if hashlib.sha256(encoded).hexdigest() != POOL_SHA256:
        raise ValueError("unexpected pool, check SA-engine revision and index")
    Path(__file__).with_name("pool.json").write_bytes(encoded)

