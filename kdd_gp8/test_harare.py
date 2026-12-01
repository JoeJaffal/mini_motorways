import unittest
from run import HERE, Episode, play, read


class HarareTest(unittest.TestCase):
    def test_replay_and_score(self):
        result = play()
        self.assertEqual(result["actions"], read(HERE/"result.json")["actions"])
        episode = Episode(read(HERE/"harare.json"))
        self.assertEqual(len(episode.unserved()), 12)
        self.assertEqual(set(result["entrances"]), set(episode.places))
        for parcel, pair in result["entrances"].items():
            self.assertEqual(len(set(pair)), 2)
            self.assertLessEqual(set(pair), episode.places[parcel])
        for edge in result["actions"]:
            self.assertIn(edge, episode.legal_actions())
            episode.step(edge)
        self.assertEqual(episode.metrics(), result["metrics"])
        self.assertEqual(len(result["actions"]), 33)
        self.assertEqual(episode.metrics()["unreachable_place_pairs"], 0)

    def test_route_trace(self):
        result = play()
        actions = []
        for decision in result["decisions"]:
            built = decision["built"]
            self.assertEqual(list(decision["proposed"][:len(built)]), built)
            actions.extend(built)
        self.assertEqual(actions, result["actions"])
        self.assertTrue(any(len(d["built"]) > 1 for d in result["decisions"]))
