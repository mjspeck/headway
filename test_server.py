import io, struct, unittest, zipfile
import server


def vint(n):
    out = bytearray()
    while True:
        b, n = n & 0x7F, n >> 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def ld(num, data):
    return vint(num << 3 | 2) + vint(len(data)) + data


def f32(num, x):
    return vint(num << 3 | 5) + struct.pack("<f", x)


class Parsing(unittest.TestCase):
    def test_vehicles(self):
        vehicle = (ld(1, ld(1, b"t1") + ld(5, b"RED")) + ld(2, f32(1, 38.9) + f32(2, -77.03))
                   + ld(7, b"p1") + ld(8, ld(1, b"101")))
        feed = ld(1, vint(3 << 3) + vint(1700000000)) + ld(2, ld(1, b"e") + ld(4, vehicle))
        stamp, trains = server.parse_vehicles(feed)
        self.assertEqual(stamp, 1700000000)
        self.assertEqual((trains[0]["id"], trains[0]["route"], trains[0]["trip"]), ("101", "RED", "t1"))
        self.assertAlmostEqual(trains[0]["lon"], -77.03, places=4)

    def test_static_without_shapes(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("routes.txt", "route_id,route_long_name,route_color\nRED,Red,BF0D3E\n")
            z.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon,parent_station\n"
                       "s1,A,38.9,-77.04,\np1,A platform,38.9,-77.04,s1\np2,B,38.9,-77.02,\n")
            z.writestr("trips.txt", "route_id,trip_id,trip_headsign\nRED,t1,B\n")
            z.writestr("stop_times.txt", "trip_id,stop_id,stop_sequence\nt1,p2,2\nt1,p1,1\n")
        net, trips, names = server.parse_static(buf.getvalue())
        self.assertEqual([s["name"] for s in net["stations"]], ["B", "A"])
        self.assertEqual(net["shapes"][trips["t1"]["shape"]][0], [-77.04, 38.9])
        self.assertEqual(names["p1"], "A")

    def test_demo(self):
        self.assertEqual(len(server.demo_trains(1000.0)), 6)


if __name__ == "__main__":
    unittest.main()
