import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from arena import encode
from judge import ENGINE, Rejected, digest, public_lines, replay, request, validate_mulligan


class Visibility(unittest.TestCase):
    def test_opening_hand_boundary_uses_bottom_not_redraw_count(self):
        hand = list(range(7))
        redraw = dict(kind="mulligan",keep=False,bottom=[])
        for free in (0,1):
            d = dict(kind="mulligan",hand=hand,taken=6+free,bottom=6)
            validate_mulligan(d,redraw)
            d.update(taken=7+free,bottom=7)
            with self.assertRaisesRegex(Rejected,"zero opening hand"):
                validate_mulligan(d,redraw)
            validate_mulligan(d,dict(kind="mulligan",keep=True,bottom=hand))

    def test_controller_data_not_forwarded(self):
        d = {"kind": "priority", "player": 1}
        state = {"actor": 1, "view": {"viewer": 1, "pending": d},
                 "decision": {"private": True}, "seed": 77, "turn": 8,
                 "events": [{"type": "lookedAtHand", "viewer": 2, "cards": [171]},
                            {"type": "zoneChanged", "card": "hidden card"},
                            {"type": "spellCast", "player": 2, "card": 91}]}
        self.assertEqual(request(state), {"seat": 1, "view": state["view"], "protocol": 1,
                                          "decision": d, "options": []})
        self.assertEqual(list(public_lines(state, ["a", "b", "c", "d"])), ["T8 c spellCast"])
        state["actor"] = 0
        with self.assertRaisesRegex(ValueError, "wrong player view"):
            request(state)


@unittest.skipUnless(ENGINE.exists(), "build the Rust adapter first")
class Trace(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_step_rejected(self):
        # No Bot required. Deliberately wrong digest on the opening engine prompt.
        from arena import ROOT, read
        info = {"format": 1, "engine_sha256": digest(ENGINE.read_bytes()),
                "game": {"seed": 42, "seats": ["a", "b", "c", "d"]},
                "decks": read(ROOT / "engine/example.json")}
        with TemporaryDirectory() as temp:
            trace = Path(temp) / "trace.jsonl"
            row = {"step": 0, "actor": 0, "turn": 1, "kind": "mulligan", "events": [],
                   "state_sha256": "0" * 64, "action": {"kind": "mulligan", "keep": True, "bottom": []}}
            trace.write_bytes(encode(info) + b"\n" + encode(row) + b"\n")
            with self.assertRaisesRegex(ValueError, "replay mismatch at step 0"):
                await replay(trace)
