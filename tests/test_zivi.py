import unittest
from pathlib import Path
from unittest import mock

from zivi import actions, agent, fast


class Fast(unittest.TestCase):
    def test_plain_requests(self):
        for text, want in {
            "Open Spotify.": ("open", "spotify"),
            "hey zivi please open the browser": ("open", "browser"),
            "go to workspace three": ("workspace", "3"),
            "set volume to 40%": ("volume", "40"),
            "turn up the volume": ("volume", "up"),
            "mute": ("volume", "mute"),
            "next song": ("media", "next"),
            "search for trek domane tyres and tubes": ("web", "trek domane tyres and tubes"),
            "close this window": ("close", ""),
        }.items():
            self.assertEqual(fast.match(text), want, text)

    def test_the_rest_goes_to_the_model(self):
        for text in ("open spotify and mute", "open the browser then go to workspace 3", "what is on my screen",
                     "close everything except the browser", "open the file in my downloads", "", "remind me to stretch"):
            self.assertIsNone(fast.match(text), text)


class Actions(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(actions.parse("open Spotify "), ("open", "Spotify"))
        self.assertEqual(actions.parse("screenshot"), ("screenshot", ""))
        self.assertIsNone(actions.parse("rm -rf ~"))
        self.assertIsNone(actions.parse("Sure, opening it"))

    def test_app_match(self):
        names = {"spotify": 1, "google chrome": 1, "files": 1, "telegram": 1}
        self.assertEqual(actions.match("chrome", names), "google chrome")
        self.assertEqual(actions.match("telegarm", names), "telegram")
        self.assertIsNone(actions.match("youtube", names))

    def test_risky_verbs_need_a_yes(self):
        for verb in ("close", "type", "key"):
            with mock.patch.dict(actions.ACTIONS, {verb: mock.Mock()}) as a:
                with self.assertRaises(actions.ActionError):
                    actions.perform(verb, "x", lambda w: False)
                a[verb].assert_not_called()

    def test_read_refuses_secrets_and_outside_paths(self):
        for p in ("~/.ssh/config", "/etc/passwd", "~/x/../../../etc/hosts", "~/proj/.env", "~/passwords.txt"):
            with self.assertRaises(actions.ActionError, msg=p):
                actions.read(p)

    def test_bad_arguments(self):
        for verb, arg in (("workspace", "11"), ("volume", "300"), ("key", "ctrl+$(x)"), ("remind", "soon"),
                          ("media", "explode"), ("workspace", '1" })')):
            with self.assertRaises(actions.ActionError, msg=verb):
                actions.ACTIONS[verb](arg)


def fake_chat(*replies):
    left = list(replies)

    def chat(messages, on_text=None, **kw):
        text = left.pop(0)
        for ch in text:
            on_text(ch)
        return text, {}
    return chat


class AgentTest(unittest.TestCase):
    def go(self, text, *replies, do=None):
        did, shown = [], []

        def perform(verb, arg, confirm):
            did.append((verb, arg))
            return do(verb, arg) if do else "ok"
        r = agent.Agent(show=shown.append, do=perform, chat=fake_chat(*replies)).handle(text)
        return r, did, shown

    def test_instant_route_skips_the_model(self):
        r, did, _ = self.go("open spotify")
        self.assertEqual((r["route"], did), ("instant", [("open", "spotify")]))

    def test_commands_run_in_order(self):
        r, did, _ = self.go("open the browser and mute", "open browser\nvolume mute")
        self.assertEqual(did, [("open", "browser"), ("volume", "mute")])
        self.assertEqual(r["route"], "model")

    def test_lookup_result_goes_back(self):
        _, did, shown = self.go("where is my cv file and read it", "find cv\nsay guess", "say In Documents.",
                                do=lambda v, a: "~/Documents/cv.pdf")
        self.assertEqual(did, [("find", "cv")])
        self.assertEqual(shown, ["In Documents."])

    def test_failed_instant_falls_back_to_the_model(self):
        def do(verb, arg):
            if verb == "open":
                raise actions.ActionError("no app")
            return "ok"
        r, did, shown = self.go("open youtube", "web youtube.com", do=do)
        self.assertEqual(did, [("open", "youtube"), ("web", "youtube.com")])
        self.assertEqual(shown, ["ok"])

    def test_no_ends_the_request(self):
        def do(verb, arg):
            raise actions.Declined("stopped")
        r, did, shown = self.go("close this", do=do)
        self.assertEqual((r["route"], len(did), shown), ("stopped", 1, ["Stopped"]))
        r, did, shown = self.go("type hi and then open the browser", "type hi\nopen browser", do=do)
        self.assertEqual((r["route"], len(did), shown), ("stopped", 1, ["Stopped"]))

    def test_loop_is_bounded(self):
        _, did, _ = self.go("find it and then again", *["find x"] * 10, do=lambda v, a: "none")
        self.assertEqual(len(did), agent.MAX_TURNS)

    def test_prompt_lists_every_verb(self):
        for verb in [*actions.ACTIONS, "say"]:
            self.assertIn(f'"{verb}"', agent.GRAMMAR)
            self.assertRegex(agent.SYSTEM, rf"(?m)(^|, ){verb}\b")


if __name__ == "__main__":
    unittest.main()
