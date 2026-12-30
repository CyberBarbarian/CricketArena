"""Offline unit tests for the parameterized Solo Arcanum replay/frames/render pipeline."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import solo_frames as sf
from tools import solo_render as srd
from tools import solo_replay as sr


def _synthetic_4p_trace(game_id="r1-g21", seed=2865354817468060):
    decks = [
        {
            "commanders": ["Lathril, Blade of the Elves"],
            "main": {"Forest": 60, "Swamp": 38, "Sol Ring": 1},
        },
        {
            "commanders": ["Tatyova, Benthic Druid"],
            "main": {"Forest": 50, "Island": 48, "Kodama's Reach": 1},
        },
        {
            "commanders": ["Krenko, Mob Boss"],
            "main": {"Mountain": 98, "Lightning Bolt": 1},
        },
        {
            "commanders": ["Voja, Jaws of the Conclave"],
            "main": {"Forest": 34, "Mountain": 32, "Plains": 32, "Arcane Signet": 1},
        },
    ]
    header = {
        "format": 1,
        "game": {
            "id": game_id,
            "seats": ["deepseek-dsh", "claude-code", "codex", "gemini"],
            "seed": seed,
        },
        "decks": decks,
    }
    rows = [
        header,
        # Seat 0 casts commander (object 0 -> remaps to 99)
        {
            "step": 0,
            "turn": 1,
            "actor": 0,
            "kind": "priority",
            "action": {"kind": "cast", "card": 0, "choices": {"targets": []}},
            "events": [],
        },
        # Seat 1 searches library (object 148 -> remaps to 147)
        {
            "step": 1,
            "turn": 2,
            "actor": 1,
            "kind": "pickCards",
            "action": {"kind": "pickCards", "cards": [148]},
            "events": [],
        },
        # Seat 2 arranges top of library (objects 205, 412 -> 204, 412)
        {
            "step": 2,
            "turn": 3,
            "actor": 2,
            "kind": "arrange",
            "action": {"kind": "arrange", "piles": [[205], [412]]},
            "events": [],
        },
        # Seat 3 casts commander (object 300 -> remaps to 399)
        {
            "step": 3,
            "turn": 4,
            "actor": 3,
            "kind": "priority",
            "action": {"kind": "cast", "card": 300},
            "events": [],
        },
        # Terminal row
        {
            "step": 4,
            "turn": 4,
            "kind": "gameOver",
            "winners": [2],
            "events": [{"type": "gameOver", "winners": [2]}],
        },
    ]
    return rows


def _synthetic_2p_trace(game_id="r2-g1", seed=3237324846726041):
    decks = [
        {"commanders": ["Kraum, Ludevic's Opus"], "main": {"Island": 50, "Mountain": 49}},
        {"commanders": ["Kalakscion, Hunger Tyrant"], "main": {"Swamp": 99}},
    ]
    return [
        {
            "format": 1,
            "game": {"id": game_id, "seats": ["deepseek-b", "deepseek-a"], "seed": seed},
            "decks": decks,
        },
        {
            "step": 0,
            "turn": 1,
            "actor": 0,
            "kind": "priority",
            "action": {"kind": "cast", "card": 0},
            "events": [],
        },
        {
            "step": 1,
            "turn": 2,
            "actor": 1,
            "kind": "priority",
            "action": {"kind": "cast", "card": 100},
            "events": [],
        },
        {
            "step": 2,
            "turn": 2,
            "actor": 1,
            "kind": "priority",
            "action": {"kind": "playLand", "card": 205},
            "events": [],
        },
        {
            "step": 3,
            "turn": 2,
            "kind": "gameOver",
            "winners": [1],
            "events": [],
        },
    ]


class CliArgumentParsingTests(unittest.TestCase):
    def test_solo_replay_defaults_and_custom_args(self):
        defaults = sr.parse_args([])
        self.assertEqual(defaults.trace, sr.TRACE)
        self.assertIsNone(defaults.out)
        self.assertEqual(defaults.runtime, sr.RUNTIME)
        self.assertEqual(defaults.cache, sr.CACHE)
        self.assertIsNone(defaults.card_source)
        self.assertEqual(sr.default_out_dir(sr.TRACE), sr.ROOT / ".arena/solo-r1-g1")
        self.assertEqual(
            sr.default_out_dir(Path(".arena/exp-b3/round-1/r1-g21/trace.jsonl"), game_id="r1-g21"),
            sr.ROOT / ".arena/solo-r1-g21",
        )

        custom = sr.parse_args([
            "--trace", "custom/r1-g21/trace.jsonl",
            "--out", "tmp/out-g21",
            "--runtime", "D:/Solo/runtime",
            "--cache", "tmp/cache",
            "--card-source", "src/cards1",
            "--card-source", "src/cards2",
        ])
        self.assertEqual(custom.trace, Path("custom/r1-g21/trace.jsonl"))
        self.assertEqual(custom.out, Path("tmp/out-g21"))
        self.assertEqual(custom.runtime, Path("D:/Solo/runtime"))
        self.assertEqual(custom.cache, Path("tmp/cache"))
        self.assertEqual(custom.card_source, [Path("src/cards1"), Path("src/cards2")])

    def test_solo_frames_defaults_and_custom_args(self):
        defaults = sf.parse_args([])
        self.assertEqual(defaults.trace, sr.TRACE)
        self.assertIsNone(defaults.out)
        self.assertEqual(defaults.workers, 2)
        self.assertEqual(defaults.runtime, sr.RUNTIME)
        self.assertEqual(defaults.cache, sr.CACHE)

        custom = sf.parse_args([
            "--trace", "x/trace.jsonl",
            "--out", "x/out",
            "--workers", "4",
            "--runtime", "x/rt",
            "--cache", "x/cache",
        ])
        self.assertEqual(custom.trace, Path("x/trace.jsonl"))
        self.assertEqual(custom.out, Path("x/out"))
        self.assertEqual(custom.workers, 4)
        self.assertEqual(custom.runtime, Path("x/rt"))
        self.assertEqual(custom.cache, Path("x/cache"))

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            sf.parse_args(["--workers", "0"])

    def test_solo_render_defaults_and_custom_args(self):
        defaults = srd.parse_args([])
        self.assertEqual(defaults.out, srd.OUT)
        self.assertIsNone(defaults.output_mp4)
        self.assertFalse(defaults.check)
        self.assertEqual(defaults.fps, 25)
        self.assertFalse(defaults.wgc)

        custom = srd.parse_args([
            "--out", "out/g21",
            "--output-mp4", "videos/g21.mp4",
            "--check",
            "--fps", "60",
            "--wgc",
        ])
        self.assertEqual(custom.out, Path("out/g21"))
        self.assertEqual(custom.output_mp4, Path("videos/g21.mp4"))
        self.assertTrue(custom.check)
        self.assertEqual(custom.fps, 60)
        self.assertTrue(custom.wgc)

        schedule, total_out = srd.wgc_frame_schedule([({"t": 1}, 10), ({"t": 2}, 25), ({"t": 3}, 60)], fps=60)
        self.assertEqual(total_out, round(95 * 0.08 * 60))
        self.assertEqual(sum(count for _, count, _ in schedule), total_out)
        self.assertTrue(all(1 <= live <= count for _, count, live in schedule))

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            srd.parse_args(["--fps", "0"])


class SeedAndRemappingTests(unittest.TestCase):
    def test_match_seed_inversion_roundtrip(self):
        gamma = 0x9E3779B97F4A7C15
        for trace_seed in (0, 1, 42, 1409315647670065, 2865354817468060, 3237324846726041, (1 << 64) - 1):
            mseed = sr.match_seed(trace_seed)
            # Forward derivation: domain-separate match seed with gamma, then one SplitMix64 step.
            _, forward = sr.splitmix64_next(mseed ^ gamma)
            self.assertEqual(forward, trace_seed, f"failed roundtrip for {trace_seed}")

        self.assertEqual(sr.match_seed(1409315647670065), 4888004244563680226)
        self.assertEqual(sr.match_seed(2865354817468060), 1547384047950802690)

    def test_choose_first_seat(self):
        self.assertEqual(sr.choose_first_seat(sr.match_seed(1409315647670065), 4), 3)
        self.assertEqual(sr.choose_first_seat(sr.match_seed(2865354817468060), 4), 2)
        self.assertEqual(sr.choose_first_seat(sr.match_seed(3237324846726041), 2), 0)
        with self.assertRaises(ValueError):
            sr.choose_first_seat(123, 0)

    def test_card_id_remapping_4seat_2seat_and_partners(self):
        # Default 4-seat single-commander behavior
        self.assertEqual(sr.card(0), 99)
        self.assertEqual(sr.card(1), 0)
        self.assertEqual(sr.card(99), 98)
        self.assertEqual(sr.card(100), 199)
        self.assertEqual(sr.card(148), 147)
        self.assertEqual(sr.card(200), 299)
        self.assertEqual(sr.card(300), 399)
        self.assertEqual(sr.card(399), 398)
        self.assertEqual(sr.card(400), 400)
        self.assertEqual(sr.card(999), 999)

        # 2-seat Commander: initial object boundary is 200
        self.assertEqual(sr.card(0, seats=2), 99)
        self.assertEqual(sr.card(1, seats=2), 0)
        self.assertEqual(sr.card(100, seats=2), 199)
        self.assertEqual(sr.card(199, seats=2), 198)
        self.assertEqual(sr.card(200, seats=2), 200)
        self.assertEqual(sr.card(250, seats=2), 250)

        # Partner commanders on seat 0 (2 commanders), single commander on seats 1..3
        cps = [2, 1, 1, 1]
        self.assertEqual(sr.card(0, seats=4, commanders_per_seat=cps), 98)
        self.assertEqual(sr.card(1, seats=4, commanders_per_seat=cps), 99)
        self.assertEqual(sr.card(2, seats=4, commanders_per_seat=cps), 0)
        self.assertEqual(sr.card(99, seats=4, commanders_per_seat=cps), 97)
        self.assertEqual(sr.card(100, seats=4, commanders_per_seat=cps), 199)

    def test_action_remapping_all_fields_and_no_mutation(self):
        raw_cast = {
            "kind": "cast",
            "card": 0,
            "choices": {
                "targets": [[{"object": 100}, {"player": 2}]],
                "sacrifice": [200],
                "discard": [401],
                "costPicks": [[300, 301]],
                "tap": [405],
                "permit": 10,
                "counterTakes": [{"card": 300, "kind": "P1P1", "n": 1}],
            },
        }
        snapshot = json.dumps(raw_cast, sort_keys=True)
        mapped = sr.action(raw_cast)
        self.assertEqual(json.dumps(raw_cast, sort_keys=True), snapshot)
        self.assertEqual(mapped["card"], 99)
        self.assertEqual(mapped["choices"]["targets"], [[{"object": 199}, {"player": 2}]])
        self.assertEqual(mapped["choices"]["sacrifice"], [299])
        self.assertEqual(mapped["choices"]["discard"], [401])
        self.assertEqual(mapped["choices"]["costPicks"], [[399, 300]])
        self.assertEqual(mapped["choices"]["tap"], [405])
        self.assertEqual(mapped["choices"]["permit"], 9)
        self.assertEqual(mapped["choices"]["counterTakes"], [{"card": 399, "kind": "P1P1", "n": 1}])

        self.assertEqual(sr.action({"kind": "activate", "source": 300, "index": 0})["source"], 399)
        self.assertEqual(sr.action({"kind": "pickCards", "cards": [148, 456]})["cards"], [147, 456])
        self.assertEqual(sr.action({"kind": "arrange", "piles": [[1, 2], [410]]})["piles"], [[0, 1], [410]])
        self.assertEqual(sr.action({"kind": "mulligan", "keep": True, "bottom": [400, 10]})["bottom"], [400, 9])
        self.assertEqual(
            sr.action({"kind": "pickTargets", "targets": [{"object": 200}, {"player": 1}]})["targets"],
            [{"object": 299}, {"player": 1}],
        )
        self.assertEqual(
            sr.action({"kind": "declareAttackers", "attackers": [[100, {"player": 0}]]})["attackers"],
            [[199, {"player": 0}]],
        )
        self.assertEqual(
            sr.action({"kind": "declareBlockers", "blocks": [[200, 300]]})["blocks"],
            [[299, 399]],
        )
        self.assertEqual(sr.action({"kind": "pass"}), {"kind": "pass"})


class DeckAndRecordsTests(unittest.TestCase):
    def test_deck_formatting_single_and_partner_commanders(self):
        text = sr.deck("gemini", {
            "commanders": ["Voja, Jaws of the Conclave"],
            "main": {"Forest": 30, "Sol Ring": 1},
        })
        self.assertEqual(
            text,
            "[metadata]\nName=gemini\nFormat=commander\n[Commander]\n"
            "1 Voja, Jaws of the Conclave\n[Main]\n30 Forest\n1 Sol Ring\n",
        )

        partner_text = sr.deck("duo", {
            "commanders": ["Tymna the Weaver", "Kraum, Ludevic's Opus"],
            "main": {"Island": 98},
        })
        self.assertIn("1 Tymna the Weaver\n1 Kraum, Ludevic's Opus\n", partner_text)

    def test_records_generation_synthetic_4p_and_2p(self):
        rows4 = _synthetic_4p_trace()
        recs4 = list(sr.records(rows4))
        self.assertEqual(len(recs4), 3 + 4)  # header + start + chooseFirst + 4 actions
        header, start, choose_first, *moves = recs4
        self.assertEqual(header["k"], "header")
        self.assertEqual(header["localMode"], "ffa")
        self.assertEqual([d["seat"] for d in header["decks"]], [0, 1, 2, 3])
        self.assertIn("Name=deepseek-dsh", header["decks"][0]["list"])
        self.assertIn("1 Lathril, Blade of the Elves", header["decks"][0]["list"])
        self.assertIn("Name=gemini", header["decks"][3]["list"])
        self.assertIn("1 Voja, Jaws of the Conclave", header["decks"][3]["list"])

        self.assertEqual(start["m"]["start"]["totalSeats"], 4)
        self.assertEqual(start["m"]["start"]["seed"], sr.match_seed(rows4[0]["game"]["seed"]))
        self.assertEqual(choose_first["m"]["seq"], 0)
        self.assertEqual(choose_first["m"]["entry"]["seat"], 2)
        self.assertEqual(choose_first["m"]["entry"]["action"], {"kind": "chooseFirst", "first": 0})

        self.assertEqual(moves[0]["m"]["entry"]["action"]["action"]["card"], 99)
        self.assertEqual(moves[1]["m"]["entry"]["action"]["action"]["cards"], [147])
        self.assertEqual(moves[2]["m"]["entry"]["action"]["action"]["piles"], [[204], [412]])
        self.assertEqual(moves[3]["m"]["entry"]["action"]["action"]["card"], 399)

        # 2-seat Commander trace
        rows2 = _synthetic_2p_trace()
        recs2 = list(sr.records(rows2))
        self.assertEqual(recs2[0]["localMode"], "duel")
        self.assertEqual(recs2[1]["m"]["start"]["totalSeats"], 2)
        self.assertEqual(recs2[2]["m"]["entry"]["seat"], 0)
        self.assertEqual(recs2[3]["m"]["entry"]["action"]["action"]["card"], 99)
        self.assertEqual(recs2[4]["m"]["entry"]["action"]["action"]["card"], 199)
        self.assertEqual(recs2[5]["m"]["entry"]["action"]["action"]["card"], 205)

        # Unsupported seat count
        bad = _synthetic_2p_trace()
        bad[0]["game"]["seats"] = ["a", "b", "c"]
        with self.assertRaises(ValueError):
            list(sr.records(bad))

    def test_records_backward_compatibility_on_real_traces_if_present(self):
        showcase = sr.ROOT / ".arena/showcase/round-1/r1-g1/trace.jsonl"
        if showcase.is_file():
            rows = [json.loads(line) for line in showcase.read_bytes().splitlines()]
            data = b"".join(json.dumps(r).encode() + b"\n" for r in sr.records(rows))
            atrec_sha = sr.digest(gzip.compress(data, mtime=0))
            self.assertEqual(atrec_sha, "cb3ad18f38c2f435025f4a4858fc643c137ee750f38e3e91798b2563276a566c")

        exp_trace = sr.ROOT / ".arena/exp-b3-60m30m-20261219-01/round-1/r1-g21/trace.jsonl"
        if exp_trace.is_file():
            rows = [json.loads(line) for line in exp_trace.read_bytes().splitlines()]
            recs = list(sr.records(rows))
            self.assertEqual(len(recs), len(rows) - 2 + 3)
            self.assertEqual(recs[2]["m"]["entry"]["seat"], 2)
            self.assertEqual(sr.game_id_from_trace(exp_trace, rows[0]), "r1-g21")


class DynamicCardPatchingTests(unittest.TestCase):
    def _write_card(self, cardsfolder: Path, rel: str, text: str):
        p = cardsfolder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf8")
        return p

    def test_script_stem_and_resolve_variants(self):
        self.assertEqual(sr.script_stem("Odric, Master Tactician"), "odric_master_tactician")
        self.assertEqual(sr.script_stem("Voja, Jaws of the Conclave"), "voja_jaws_of_the_conclave")
        self.assertEqual(sr.script_stem("Wear // Tear"), "wear_tear")
        self.assertEqual(sr.script_stem("Will-o'-the-Wisp"), "will_o_the_wisp")

        with tempfile.TemporaryDirectory() as tmp:
            cf = Path(tmp) / "cardsfolder"
            self._write_card(cf, "s/sol_ring.txt", "Name:Sol Ring\nTypes:Artifact\n")
            self._write_card(cf, "w/wear_tear.txt", "Name:Wear\nAlternateMode:Split\nName:Tear\n")
            self._write_card(cf, "b/bala_ged_recovery_bala_ged_sanctuary.txt",
                             "Name:Bala Ged Recovery\nALTERNATE\nName:Bala Ged Sanctuary\n")
            self._write_card(cf, "l/lim_dûls_vault.txt", "Name:Lim-Dûl's Vault\nTypes:Instant\n")

            self.assertEqual(sr.resolve_card_script(cf, "Sol Ring"), Path("s/sol_ring.txt"))
            self.assertEqual(sr.resolve_card_script(cf, "Wear // Tear"), Path("w/wear_tear.txt"))
            self.assertEqual(
                sr.resolve_card_script(cf, "Bala Ged Recovery"),
                Path("b/bala_ged_recovery_bala_ged_sanctuary.txt"),
            )
            self.assertEqual(sr.resolve_card_script(cf, "Lim-Dûl's Vault"), Path("l/lim_dûls_vault.txt"))
            self.assertEqual(sr.resolve_card_script(cf, "Lim-Dul's Vault"), Path("l/lim_dûls_vault.txt"))
            self.assertIsNone(sr.resolve_card_script(cf, "Nonexistent Card"))

    def test_patch_card_overlay_missing_and_updated_never_modifies_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            native_res = root / "native_install/data/res"
            source_a = root / "locked_sa_engine/cards"
            source_b = root / "locked_arcane/res"
            cache_dir = root / "isolated_cache"

            # Native install has Sol Ring + old Kodama's Reach; lacks Odric and Arcane-only card
            self._write_card(native_res / "cardsfolder", "s/sol_ring.txt", "Name:Sol Ring\n")
            self._write_card(native_res / "cardsfolder", "k/kodamas_reach.txt", "Name:Kodama's Reach\n# old\n")
            (native_res / "tokenscripts").mkdir(parents=True, exist_ok=True)
            (native_res / "tokenscripts/g_1_1_elf.txt").write_text("Name:Elf Token\n", encoding="utf8")

            # Source A has Odric, updated Kodama's Reach, and a new token script
            self._write_card(source_a / "cardsfolder", "o/odric_master_tactician.txt", "Name:Odric, Master Tactician\n")
            self._write_card(source_a / "cardsfolder", "k/kodamas_reach.txt", "Name:Kodama's Reach\n# updated\n")
            (source_a / "tokenscripts").mkdir(parents=True, exist_ok=True)
            (source_a / "tokenscripts/rg_3_3_wolf.txt").write_text("Name:Wolf Token\n", encoding="utf8")

            # Source B (.cache/arcane/res layout) has Voja
            self._write_card(source_b / "cardsfolder", "v/voja_jaws_of_the_conclave.txt", "Name:Voja, Jaws of the Conclave\n")

            decks = [
                {"commanders": ["Voja, Jaws of the Conclave"], "main": {"Sol Ring": 1, "Kodama's Reach": 1}},
                {"commanders": ["Odric, Master Tactician"], "main": {"Mystery Unreleased Card": 1}},
            ]

            missing = sr.find_missing_cards(decks, native_res)
            self.assertEqual(missing, ["Mystery Unreleased Card", "Odric, Master Tactician", "Voja, Jaws of the Conclave"])

            # Step 1: missing-only patching
            res1 = sr.patch_card_overlay(decks, native_res, cache_dir, [source_a, source_b], include_differing=False)
            self.assertEqual(
                [(p["card"], p["reason"]) for p in res1["patched_cards"]],
                [
                    ("Odric, Master Tactician", "missing"),
                    ("Voja, Jaws of the Conclave", "missing"),
                ],
            )
            self.assertEqual(res1["unpatched_missing_cards"], ["Mystery Unreleased Card"])
            self.assertEqual([t["path"] for t in res1["patched_tokens"]], ["tokenscripts/rg_3_3_wolf.txt"])

            # Isolated overlay has native + patched scripts; native install is UNTOUCHED!
            self.assertTrue((cache_dir / "res/cardsfolder/s/sol_ring.txt").is_file())
            self.assertTrue((cache_dir / "res/cardsfolder/o/odric_master_tactician.txt").is_file())
            self.assertTrue((cache_dir / "res/cardsfolder/v/voja_jaws_of_the_conclave.txt").is_file())
            self.assertTrue((cache_dir / "res/tokenscripts/rg_3_3_wolf.txt").is_file())
            self.assertFalse((native_res / "cardsfolder/o/odric_master_tactician.txt").exists())
            self.assertFalse((native_res / "cardsfolder/v/voja_jaws_of_the_conclave.txt").exists())
            self.assertEqual((native_res / "cardsfolder/k/kodamas_reach.txt").read_text(encoding="utf8"),
                             "Name:Kodama's Reach\n# old\n")

            # Step 2: differing-script patching updates Kodama's Reach in overlay only
            res2 = sr.patch_card_overlay(decks, native_res, cache_dir, [source_a, source_b], include_differing=True)
            reasons = {p["card"]: p["reason"] for p in res2["patched_cards"]}
            self.assertEqual(reasons["Kodama's Reach"], "updated")
            self.assertEqual(reasons["Odric, Master Tactician"], "missing")
            self.assertEqual((cache_dir / "res/cardsfolder/k/kodamas_reach.txt").read_text(encoding="utf8"),
                             "Name:Kodama's Reach\n# updated\n")
            self.assertEqual((native_res / "cardsfolder/k/kodamas_reach.txt").read_text(encoding="utf8"),
                             "Name:Kodama's Reach\n# old\n")

    def test_solo_replay_run_end_to_end_mocked_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            trace_path = root / "round-1/r1-g21/trace.jsonl"
            trace_path.parent.mkdir(parents=True, exist_ok=True)
            rows = _synthetic_4p_trace()
            trace_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf8")

            runtime_dir = root / "solo_runtime"
            eng = runtime_dir / "native/mtg-engine-sidecar.exe"
            eng.parent.mkdir(parents=True, exist_ok=True)
            eng.write_bytes(b"fake-engine-binary")
            native_res = runtime_dir / "data/res"
            for name in ("Forest", "Island", "Mountain", "Plains", "Swamp", "Sol Ring", "Arcane Signet",
                         "Kodama's Reach", "Lightning Bolt", "Lathril, Blade of the Elves",
                         "Tatyova, Benthic Druid", "Krenko, Mob Boss"):
                stem = sr.script_stem(name)
                self._write_card(native_res / "cardsfolder", f"{stem[0]}/{stem}.txt", f"Name:{name}\n")
            (native_res / "tokenscripts").mkdir(parents=True, exist_ok=True)

            # Voja is missing from native_res and present in source_dir
            source_dir = root / "locked_cards"
            self._write_card(
                source_dir / "cardsfolder",
                "v/voja_jaws_of_the_conclave.txt",
                "Name:Voja, Jaws of the Conclave\n",
            )

            out_dir = root / "out"
            cache_dir = root / "cache"

            def fake_native(data, *args, engine=None, cache=None):
                data = Path(data)
                if args[0] == "--atrec-probe":
                    voja = data / "res/cardsfolder/v/voja_jaws_of_the_conclave.txt"
                    if not voja.is_file():
                        return {"exit_code": 1, "output": 'BadDeck("Voja, Jaws of the Conclave")'}
                    return {"exit_code": 0, "output": "== 第 1 局打完，胜者 Some([PlayerId(2)])；第 2 局\n"}
                if args[0] == "--atrec-samples":
                    sample_dir = Path(args[2])
                    lines = [json.dumps({"turn": r["turn"], "seat": r["actor"]}) for r in rows[1:-1]]
                    (sample_dir / "g1.jsonl").write_text("\n".join(lines) + "\n", encoding="utf8")
                    return {"exit_code": 0, "output": "ok"}
                raise AssertionError(f"unexpected args {args}")

            with patch.object(sr, "native", side_effect=fake_native):
                report = sr.run(
                    trace_path, out_dir,
                    runtime=runtime_dir, cache=cache_dir, card_sources=[source_dir],
                )

            self.assertEqual(report["game_id"], "r1-g21")
            self.assertEqual(report["record_file"], "r1-g21.atrec")
            self.assertEqual(report["seats"], ["deepseek-dsh", "claude-code", "codex", "gemini"])
            self.assertTrue(report["used_overlay"])
            self.assertTrue(report["winner_matches"])
            self.assertTrue(report["turns_and_seats_match"])
            self.assertEqual([p["card"] for p in report["patched_cards"]], ["Voja, Jaws of the Conclave"])
            self.assertTrue((out_dir / "r1-g21.atrec").is_file())
            self.assertTrue((out_dir / "validation.json").is_file())
            self.assertFalse((native_res / "cardsfolder/v/voja_jaws_of_the_conclave.txt").exists())


class FramesAndRenderHelperTests(unittest.TestCase):
    def test_solo_frames_standby_request_and_input_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            trace_path = root / "r1-g21/trace.jsonl"
            trace_path.parent.mkdir(parents=True)
            rows = _synthetic_4p_trace()
            trace_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf8")
            out_dir = root / "out"
            out_dir.mkdir()
            (out_dir / "validation.json").write_text(json.dumps({
                "game_id": "r1-g21",
                "record_file": "r1-g21.atrec",
                "seats": ["deepseek-dsh", "claude-code", "codex", "gemini"],
                "used_overlay": False,
            }), encoding="utf8")

            ctx = sf.resolve_replay_inputs(trace_path, out_dir, runtime=root / "rt", cache=root / "cache")
            self.assertEqual(ctx["game_id"], "r1-g21")
            self.assertEqual(ctx["record_path"], out_dir / "r1-g21.atrec")
            self.assertEqual(ctx["frames_path"], out_dir / "r1-g21-frames.atrec")
            self.assertEqual(ctx["seats"], ["deepseek-dsh", "claude-code", "codex", "gemini"])

            # Legacy validation.json without game_id/seats falls back to trace header
            (out_dir / "validation.json").write_text(json.dumps({"supplemented": {"exit_code": 0}}), encoding="utf8")
            ctx_legacy = sf.resolve_replay_inputs(trace_path, out_dir, runtime=root / "rt", cache=root / "cache")
            self.assertEqual(ctx_legacy["game_id"], "r1-g21")
            self.assertEqual(ctx_legacy["data_dir"], root / "cache")
            self.assertEqual(ctx_legacy["seats"], ["deepseek-dsh", "claude-code", "codex", "gemini"])

            # 4-seat standby request
            recs4 = list(sr.records(rows))
            req4, n4 = sf.build_standby_request(recs4[0], recs4[1], out_dir)
            self.assertEqual(n4, 4)
            self.assertEqual(req4["localMode"], "freeForAll")
            self.assertEqual(req4["ffaSeats"], 4)
            for k in ("humanDeck", "aiDeck", "opponentAiDeck2", "opponentAiDeck3"):
                self.assertTrue(Path(req4[k]).is_file())

            # 2-seat standby request
            out2 = root / "out2"
            recs2 = list(sr.records(_synthetic_2p_trace()))
            req2, n2 = sf.build_standby_request(recs2[0], recs2[1], out2)
            self.assertEqual(n2, 2)
            self.assertEqual(req2["localMode"], "duel")
            self.assertNotIn("ffaSeats", req2)
            self.assertTrue(Path(req2["humanDeck"]).is_file())
            self.assertTrue(Path(req2["aiDeck"]).is_file())

    def test_solo_render_context_seat_names_and_captions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "solo-r1-g21"
            out_dir.mkdir()
            (out_dir / "frames.json").write_text(json.dumps({
                "game_id": "r1-g21",
                "frames_file": "r1-g21-frames.atrec",
                "seats": ["deepseek-dsh", "claude-code", "codex", "gemini"],
            }), encoding="utf8")

            ctx = srd.load_render_context(out_dir)
            self.assertEqual(ctx["game_id"], "r1-g21")
            self.assertEqual(ctx["frames_path"], out_dir / "r1-g21-frames.atrec")
            self.assertEqual(ctx["output_mp4"], out_dir / "r1-g21-solo.mp4")

            ctx_custom = srd.load_render_context(out_dir, output_mp4=Path(tmp) / "custom.mp4")
            self.assertEqual(ctx_custom["output_mp4"], Path(tmp) / "custom.mp4")

            # Priority: frames.json -> validation.json -> .atrec header -> Seat i
            names = srd.resolve_seat_names(out_dir, seat_count=4)
            self.assertEqual(names, ["deepseek-dsh", "claude-code", "codex", "gemini"])

            names_val = srd.resolve_seat_names(
                frames_meta={},
                validation_meta={"seats": ["alpha", "beta"]},
                seat_count=2,
            )
            self.assertEqual(names_val, ["alpha", "beta"])

            header = {
                "decks": [
                    {"seat": 1, "list": "[metadata]\nName=p1-deck\nFormat=commander\n"},
                    {"seat": 0, "list": "[metadata]\nName=p0-deck\nFormat=commander\n"},
                ]
            }
            self.assertEqual(srd.resolve_seat_names(header=header, seat_count=2), ["p0-deck", "p1-deck"])
            self.assertEqual(srd.resolve_seat_names(seat_count=2), ["Seat 0", "Seat 1"])

            # Verify no showcase names leak into captions/viewpoint preparation
            frames = [
                {
                    "turnNumber": 1,
                    "activePlayerId": 2,
                    "stack": [],
                    "combat": {"attackers": [{"defender": {"kind": "player", "id": 0}}]},
                    "players": [
                        {"id": 0, "life": 40, "hasLost": False, "hand": [{"name": "A", "hidden": True}, {"name": "B"}]},
                        {"id": 1, "life": 40, "hasLost": False, "hand": []},
                        {"id": 2, "life": 40, "hasLost": False, "hand": []},
                        {"id": 3, "life": 40, "hasLost": False, "hand": []},
                    ],
                },
                {
                    "turnNumber": 23,
                    "activePlayerId": 2,
                    "stack": [],
                    "combat": None,
                    "players": [
                        {"id": 0, "life": 0, "hasLost": True, "hand": []},
                        {"id": 1, "life": 0, "hasLost": True, "hand": []},
                        {"id": 2, "life": 28, "hasLost": False, "hand": []},
                        {"id": 3, "life": 0, "hasLost": True, "hand": []},
                    ],
                },
            ]
            srd.prepare_viewpoint_frames(frames, names)
            self.assertEqual(frames[0]["activePlayer"], "codex")
            self.assertEqual(frames[0]["viewingPlayerId"], 0)
            self.assertEqual([c["name"] for c in frames[0]["players"][0]["hand"]], ["B"])
            self.assertEqual(frames[1]["viewingPlayerId"], 2)

            captions, timeline, total = srd.build_captions_and_timeline(frames, names)
            joined = "\n".join(captions)
            self.assertIn("deepseek-dsh", joined)
            self.assertIn("claude-code", joined)
            self.assertIn("codex获胜", joined)
            self.assertIn("gemini", joined)
            for forbidden in ("龙兽", "鬼怪", "士兵", "精灵", "drakes", "goblins", "soldiers", "elves"):
                self.assertNotIn(forbidden, joined)
            self.assertEqual(total, 25 + 60)
            self.assertEqual(len(timeline), 2)

            self.assertEqual(srd.select_check_indices(2), [0, 1])
            self.assertEqual(len(srd.select_check_indices(200)), 4)
            self.assertEqual(srd.expected_output_frames(100, fps=25), (200, 0))
            self.assertEqual(srd.expected_output_frames(100, fps=30), (240, 0))
            self.assertEqual(srd.expected_output_frames(101, fps=30), (242, 2))

    def test_select_frame_points_and_2seat_render_helpers(self):
        trace = [
            {"kind": "mulligan", "events": []},
            {"kind": "priority", "events": [{"type": "stepBegan", "step": "upkeep"}]},
            {"kind": "priority", "events": [{"type": "stepBegan", "step": "untap"}]},
            {"kind": "priority", "events": [{"type": "lifeChanged", "player": 1, "life": 35}]},
            {"kind": "gameOver", "events": [{"type": "gameOver", "winners": [0]}]},
        ]
        points, lives = sf.select_frame_points(trace, seat_count=2)
        self.assertEqual(sorted(points.keys()), [0, 2, 3, 4])
        self.assertEqual(lives[0], [40, 40])
        self.assertEqual(lives[3], [40, 35])
        self.assertEqual(points[4], [40, 35])

        # 2-seat rendering with ASS-special characters in seat names
        frames2 = [
            {
                "turnNumber": 1,
                "activePlayerId": 1,
                "stack": [{"name": "Bolt"}],
                "combat": None,
                "players": [
                    {"id": 0, "life": 40, "hasLost": False, "hand": []},
                    {"id": 1, "life": 40, "hasLost": False, "hand": []},
                ],
            },
            {
                "turnNumber": 5,
                "activePlayerId": 0,
                "stack": [],
                "combat": None,
                "players": [
                    {"id": 0, "life": 22, "hasLost": False, "hand": []},
                    {"id": 1, "life": 0, "hasLost": True, "hand": []},
                ],
            },
        ]
        names2 = ["alpha{1}", "beta\\2"]
        srd.prepare_viewpoint_frames(frames2, names2)
        self.assertEqual(frames2[0]["viewingPlayerId"], 0)
        self.assertEqual(frames2[0]["activePlayer"], "beta\\2")
        captions, _, total = srd.build_captions_and_timeline(frames2, names2)
        joined = "\n".join(captions)
        self.assertIn("alpha(1)", joined)
        self.assertIn("beta\\\\2", joined)
        self.assertIn("alpha(1)获胜", joined)
        self.assertEqual(total, 25 + 60)

    def test_solo_frames_pass_window_empty_attackers_and_recovery(self):
        trace = [
            {"turn": 1, "kind": "priority", "events": [{"type": "attackersDeclared", "attackers": []}]},
            {"turn": 1, "kind": "priority", "events": []},
            {"turn": 2, "kind": "pickTargets", "events": [{"type": "spellCast", "card": 10}]},
            {"turn": 2, "kind": "priority", "events": [{"type": "triggerPut", "source": 11}, {"type": "spellCast", "card": 12}]},
            {"turn": 2, "kind": "priority", "events": []},
            {"turn": 2, "kind": "priority", "events": [{"type": "resolved"}]},
            {"turn": 2, "kind": "priority", "events": [{"type": "attackersDeclared", "attackers": [[1, {"player": 0}]]}]},
            {"turn": 2, "kind": "priority", "events": []},
            {"turn": 2, "kind": "priority", "events": []},
            {"turn": 2, "kind": "gameOver", "events": [{"type": "gameOver", "winners": [0]}]},
        ]
        self.assertEqual(sf.pass_window(trace, 2), [2, 3, 4])
        self.assertEqual(sf.pass_window(trace, 6), [6, 7, 8])
        self.assertEqual(sf.pass_window(trace, 9), [9])

        # Empty attackersDeclared requires no combat frame; spellCast satisfied after triggerPut/pass at i+2.
        frames = {
            0: {"turnNumber": 1, "stack": [], "combat": None},
            4: {"turnNumber": 2, "stack": [{"name": "Lightning Bolt"}], "combat": None},
            8: {"turnNumber": 2, "stack": [], "combat": {"attackers": [{"id": 1}]}},
        }
        sf.verify_event_frames(trace, frames)

        # Missing active attackersDeclared or spellCast across the whole pending window still fails.
        with self.assertRaisesRegex(ValueError, "missed spellCast at 2"):
            sf.verify_event_frames(trace, {0: frames[0], 8: frames[8]})
        with self.assertRaisesRegex(ValueError, "missed attackersDeclared at 6"):
            sf.verify_event_frames(trace, {0: frames[0], 4: frames[4]})

        # recover_frame falls back across contiguous pending/pass rows when AI diverges at i+1.
        calls = []

        def fake_resume(request, entries, n, **kwargs):
            calls.append(n)
            if n == 7:  # i=6 -> n=7 diverges
                return None, -1
            if n == 8:  # k=7 -> n=8 advances 1 matching AI pass to idx=8
                return {
                    "turnNumber": 2,
                    "stack": [],
                    "combat": {"attackers": [{"id": 1}]},
                    "players": [{"id": 0, "life": 40}, {"id": 1, "life": 40}],
                }, 8
            raise AssertionError(f"unexpected n={n}")

        _, lives = sf.select_frame_points(trace, seat_count=2)
        idx, state = sf.recover_frame(
            6,
            len(trace) - 1,
            final=None,
            request={},
            entries=[{}] * len(trace),
            trace=trace,
            lives=lives,
            seat_count=2,
            engine=None,
            data_dir=None,
            cache_dir=None,
            points={0, 2, 3, 5, 6, 9},
            resume_fn=fake_resume,
        )
        self.assertEqual(calls, [7, 8])
        self.assertEqual(idx, 8)
        self.assertEqual(state["combat"], {"attackers": [{"id": 1}]})


if __name__ == "__main__":
    unittest.main()
