import unittest
from datetime import date

from insta.config import load_config
from insta.github import build_body, parse_body, set_preview
from insta.posts import default_caption, make_spec, photo_slots, slides
from insta.sportlink import SampleClient, parse_match, recent_results, upcoming_matches

CFG = load_config()


class SportlinkParsing(unittest.TestCase):
    def test_upcoming_filters_other_teams_and_sorts(self):
        ms = upcoming_matches(SampleClient(), CFG, date(2027, 1, 6))
        self.assertEqual([m.team_id for m in ms], ["heren1", "heren2", "heren3"])
        self.assertEqual(ms[0].kickoff.strftime("%H:%M"), "21:00")
        self.assertEqual(ms[0].home, "Drive in Units/Quintus HS1")  # suffix stripped
        self.assertFalse(ms[1].we_are_home)
        self.assertEqual(ms[1].opponent, "Swift (H) HS1")
        self.assertEqual(ms[2].competition, "Hoofdklasse")  # cancelled match skipped

    def test_name_matching(self):
        t = CFG.team("heren1")
        self.assertTrue(t.matches_name("Drive in Units/Quintus HS1 (h)"))
        self.assertTrue(t.matches_name("Quintus HS1#"))
        self.assertFalse(t.matches_name("Quintus Handbal HS10 (h)"))
        self.assertFalse(CFG.team("heren2").matches_name("UniVerde HA1 (h)"))

    def test_window_excludes_out_of_range(self):
        self.assertEqual(upcoming_matches(SampleClient(), CFG, date(2027, 1, 20)), [])

    def test_results_scores_and_outcome(self):
        ms = recent_results(SampleClient(), CFG, date(2027, 1, 4))
        self.assertEqual([m.outcome for m in ms], ["win", "draw", "loss"])
        self.assertEqual((ms[0].our_score, ms[0].their_score), (27, 26))

    def test_score_alias_fields_and_formats(self):
        row = {"wedstrijddatum": "2027-01-02", "thuisteam": "Quintus HS1",
               "uitteam": "X", "uitslag": "30:28"}
        self.assertEqual(parse_match(row, CFG).home_score, 30)
        row = {"wedstrijddatum": "02-01-2027", "thuisteam": "X", "uitteam": "UniVerde  HS1 (h)",
               "uitslag-thuis": "20", "uitslag-uit": "21"}
        m = parse_match(row, CFG)
        self.assertEqual((m.team_id, m.outcome), ("heren2", "win"))


class Posts(unittest.TestCase):
    def test_results_carousel_is_overview_plus_team_slides(self):
        spec = make_spec("results", recent_results(SampleClient(), CFG, date(2027, 1, 4)),
                         date(2027, 1, 4))
        names = [s[0] for s in slides(spec, CFG)]
        self.assertEqual(names, ["results_overview.html"] + ["result_team.html"] * 3)
        self.assertIn("[Schrijf hier", default_caption(spec, CFG))

    def test_announcement_overview_plus_next_match_slides(self):
        spec = make_spec("announcement", upcoming_matches(SampleClient(), CFG, date(2027, 1, 6)),
                         date(2027, 1, 6))
        names = [s[0] for s in slides(spec, CFG)]
        n = len(spec["matches"])
        self.assertEqual(names, (["announcement.html"] if n > 1 else []) + ["next_match.html"] * n)
        self.assertEqual([s for s, _ in photo_slots(spec)],
                         list(dict.fromkeys(m["team_id"] for m in spec["matches"])))

    def test_league_header_markup(self):
        from insta.render import league_markup
        self.assertEqual(str(league_markup("Next Handball League Men")),
                         "<b>Next</b> <i>Handball</i><br><i>League</i> <b>Men</b>")


class IssueBody(unittest.TestCase):
    def test_roundtrip_with_user_edits(self):
        spec = make_spec("results", recent_results(SampleClient(), CFG, date(2027, 1, 4)),
                         date(2027, 1, 4))
        body = build_body(spec, "orig", ["https://x/1.jpg"], photo_slots(spec))
        # simulate the user editing caption and dropping a photo
        body = body.replace("orig", "Mooie zege! 💪\n\n#quintus")
        body = body.replace(
            "<!-- photo:heren2:start -->\n_Sleep hier een foto in (optioneel)_",
            "<!-- photo:heren2:start -->\n![IMG_1](https://github.com/user-attachments/assets/abc)", 1)
        body = body.replace(
            "<!-- photo:heren3:start -->\n_Sleep hier een foto in (optioneel)_",
            '<!-- photo:heren3:start -->\n<img width="300" alt="x" src="https://github.com/user-attachments/assets/def" />', 1)
        p = parse_body(body)
        self.assertEqual(p["spec"]["key"], spec["key"])
        self.assertEqual(p["caption"], "Mooie zege! 💪\n\n#quintus")
        self.assertEqual(p["photo_urls"], {
            "heren2": "https://github.com/user-attachments/assets/abc",
            "heren3": "https://github.com/user-attachments/assets/def"})
        new = set_preview(body, ["https://x/2.jpg"])
        self.assertIn("https://x/2.jpg", new)
        self.assertNotIn("https://x/1.jpg", new)
        self.assertEqual(parse_body(new)["caption"], p["caption"])


if __name__ == "__main__":
    unittest.main()
