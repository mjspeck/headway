import json, shutil, subprocess, unittest
from pathlib import Path

APP = Path(__file__).resolve().parent / "static" / "app.js"

# Runs app.js with a stubbed page, feeds it one poll, and prints where each train is drawn.
HARNESS = """
const { app, shapes, list } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const document = { getElementById: () => ({ style: {} }) };
const maplibregl = { Map: class { on() {} } };
const draw = new Function('document', 'maplibregl', 'shapes', 'list', app + `
  net = { lines: [{ id: 'GREEN', color: '#0f0', shapes: Object.keys(shapes) }] };
  for (const id in shapes) paths[id] = makePath(shapes[id].map(ll));
  update(list.map(t => ({ ...t, lon: ll(t.at)[0], lat: ll(t.at)[1] })));
  return [...trains.values()].map(t => place(t, t.start));
`);
console.log(JSON.stringify(draw(document, maplibregl, shapes, list)));
"""

# Metres east and north. Both tracks run due north with a 7 m sideways stub.
X, Y = -8600000, 4300000
MID_KINK = [[X, Y], [X, Y + 1000], [X + 7, Y + 1000], [X, Y + 1000], [X, Y + 2000]]
END_KINK = [[X + 7, Y], [X, Y], [X, Y + 2000]]


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Heading(unittest.TestCase):
    def draw(self, shape, route, east, north):
        data = {"app": APP.read_text(), "shapes": {"s": shape},
                "list": [{"id": "1", "route": route, "at": [X + east, Y + north]}]}
        out = subprocess.run(["node", "-e", HARNESS], input=json.dumps(data),
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)[0]

    def assertNorthSouth(self, train):
        degrees = abs(train["angle"]) * 180 / 3.141592653589793
        self.assertAlmostEqual(degrees, 90, delta=10)

    def test_kink_mid_line(self):
        self.assertNorthSouth(self.draw(MID_KINK, "GREEN", 5, 1000))

    def test_kink_at_terminal(self):
        self.assertNorthSouth(self.draw(END_KINK, "GREEN", 5, 0))

    def test_train_without_route_follows_nearest_track(self):
        train = self.draw(MID_KINK, "NR", 20, 500)
        self.assertNorthSouth(train)
        self.assertAlmostEqual(train["p"][0], X + 20, places=3)  # still at its reported position

    def test_train_far_from_its_line(self):
        self.assertNorthSouth(self.draw(MID_KINK, "GREEN", 400, 500))


if __name__ == "__main__":
    unittest.main()
