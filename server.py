#!/usr/bin/env python3
"""Headway: live 3D DC Metrorail map. Standard library only."""
import csv, io, json, math, os, signal, struct, sys, threading, time, urllib.request, zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = "https://api.wmata.com/gtfs/"
STATIC_TTL, LIVE_TTL, RETRY = 86400, 10, 60


def load_key():
    key = os.environ.get("WMATA_API_KEY", "").strip()
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "WMATA_API_KEY":
                key = value.strip().strip("\"'")
    return key


def fetch(name, key):
    req = urllib.request.Request(BASE + name, headers={"api_key": key})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


# --- Minimal protobuf reader (only what GTFS-realtime needs) ---
def varint(buf, i):
    out = shift = 0
    while True:
        b = buf[i]
        i += 1
        out |= (b & 0x7F) << shift
        if b < 0x80:
            return out, i
        shift += 7


def fields(buf):
    """Return {field_number: [values]} for one message."""
    out, i = {}, 0
    while i < len(buf):
        tag, i = varint(buf, i)
        num, wire = tag >> 3, tag & 7
        if wire == 0:
            val, i = varint(buf, i)
        elif wire == 1:
            val, i = buf[i:i + 8], i + 8
        elif wire == 2:
            size, i = varint(buf, i)
            val, i = buf[i:i + size], i + size
        elif wire == 5:
            val, i = buf[i:i + 4], i + 4
        else:
            raise ValueError(f"unsupported wire type {wire}")
        out.setdefault(num, []).append(val)
    return out


def one(msg, num, default=None):
    return msg[num][0] if num in msg else default


def text(msg, num):
    return one(msg, num, b"").decode("utf-8", "replace")


def parse_vehicles(data):
    feed = fields(data)
    header_time = one(fields(one(feed, 1, b"")), 3, 0)
    trains = []
    for raw in feed.get(2, []):
        entity = fields(raw)
        if 4 not in entity:
            continue
        v = fields(entity[4][0])
        if 2 not in v:
            continue
        pos, trip = fields(v[2][0]), fields(one(v, 1, b""))
        if 1 not in pos or 2 not in pos:
            continue
        veh = fields(one(v, 8, b""))
        trains.append({
            "id": text(veh, 1) or text(entity, 1),
            "trip": text(trip, 1),
            "route": text(trip, 5),
            "lat": struct.unpack("<f", pos[1][0])[0],
            "lon": struct.unpack("<f", pos[2][0])[0],
            "stop": text(v, 7),
            "time": one(v, 5, header_time),
        })
    return header_time, trains


# --- Static schedule ---
def table(zf, name):
    if name in zf.namelist():
        with zf.open(name) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"))


def parse_static(data):
    zf = zipfile.ZipFile(io.BytesIO(data))
    routes = {r["route_id"]: r for r in table(zf, "routes.txt")}
    stops = {s["stop_id"]: s for s in table(zf, "stops.txt")}
    trips = {t["trip_id"]: t for t in table(zf, "trips.txt")}

    points = {}
    for p in table(zf, "shapes.txt"):
        points.setdefault(p["shape_id"], []).append(
            (int(p["shape_pt_sequence"]), float(p["shape_pt_lon"]), float(p["shape_pt_lat"])))
    shapes, same_as, first = {}, {}, {}
    for k, v in points.items():  # WMATA repeats each track under many ids: keep one copy
        track = tuple((x, y) for _, x, y in sorted(v))
        same_as[k] = first.setdefault(track, k)
        if same_as[k] == k:
            shapes[k] = [list(p) for p in track]

    sequences = {}
    for st in table(zf, "stop_times.txt"):
        sequences.setdefault(st["trip_id"], []).append((int(st["stop_sequence"]), st["stop_id"]))

    def station_of(stop_id):
        stop = stops[stop_id]
        parent = stop.get("parent_station")
        return stops.get(parent, stop) if parent else stop

    lines, station_ids, trip_info = {}, set(), {}
    for trip_id, trip in trips.items():
        rid = trip["route_id"]
        if rid not in routes:
            continue
        seq = [s for _, s in sorted(sequences.get(trip_id, [])) if s in stops]
        sid = same_as.get(trip.get("shape_id"))
        if sid not in shapes:  # fall back to straight segments between stations
            sid = "seq:" + ">".join(seq)
            shapes[sid] = [[float(stops[s]["stop_lon"]), float(stops[s]["stop_lat"])] for s in seq]
        if len(shapes[sid]) < 2:
            continue
        lines.setdefault(rid, set()).add(sid)
        station_ids.update(station_of(s)["stop_id"] for s in seq)
        trip_info[trip_id] = {"route": rid, "shape": sid,
                              "headsign": trip.get("trip_headsign", "")}

    network = {
        "lines": [{
            "id": rid,
            "name": routes[rid].get("route_long_name") or routes[rid].get("route_short_name") or rid,
            "color": "#" + (routes[rid].get("route_color") or "888888"),
            "shapes": sorted(sids),
        } for rid, sids in sorted(lines.items())],
        "shapes": {s: shapes[s] for sids in lines.values() for s in sids},
        "stations": [{
            "name": stops[s]["stop_name"],
            "lon": float(stops[s]["stop_lon"]),
            "lat": float(stops[s]["stop_lat"]),
        } for s in sorted(station_ids)],
    }
    names = {s: station_of(s)["stop_name"] for s in stops}
    return network, trip_info, names


# --- Demo data: approximate downtown coordinates, simulated trains ---
DEMO_LINES = {
    "RED": ("Red (demo)", "#bf0d3e", [
        ("Dupont Circle", -77.0434, 38.9096), ("Farragut North", -77.0397, 38.9032),
        ("Metro Center", -77.0281, 38.8983), ("Gallery Place", -77.0219, 38.8983),
        ("Judiciary Square", -77.0166, 38.8960), ("Union Station", -77.0074, 38.8977)]),
    "ORANGE": ("Orange (demo)", "#ed8b00", [
        ("Foggy Bottom", -77.0503, 38.9006), ("Farragut West", -77.0406, 38.9013),
        ("McPherson Square", -77.0321, 38.9013), ("Metro Center", -77.0281, 38.8983),
        ("Federal Triangle", -77.0281, 38.8932), ("Smithsonian", -77.0281, 38.8888),
        ("L'Enfant Plaza", -77.0219, 38.8848)]),
}


def demo_network():
    stations = {n: {"name": n, "lon": x, "lat": y}
                for _, _, stops in DEMO_LINES.values() for n, x, y in stops}
    return {
        "lines": [{"id": k, "name": v[0], "color": v[1], "shapes": [k]} for k, v in DEMO_LINES.items()],
        "shapes": {k: [[x, y] for _, x, y in v[2]] for k, v in DEMO_LINES.items()},
        "stations": list(stations.values()),
    }


def demo_trains(now):
    trains = []
    for rid, (_, _, stops) in DEMO_LINES.items():
        for n in range(3):
            phase = (now / 240 + n / 3) % 2
            frac = phase if phase <= 1 else 2 - phase  # out and back
            pos = frac * (len(stops) - 1)
            i = min(int(pos), len(stops) - 2)
            a, b, t = stops[i], stops[i + 1], pos - i
            end, nxt = (stops[-1], b) if phase <= 1 else (stops[0], a)
            trains.append({"id": f"{rid}-{n + 1}", "route": rid, "shape": rid,
                           "headsign": end[0], "next": nxt[0], "time": int(now),
                           "lon": a[1] + (b[1] - a[1]) * t, "lat": a[2] + (b[2] - a[2]) * t})
    return trains


class Cached:
    """load()'s last good value, refreshed every ttl seconds and kept when a refresh fails."""
    def __init__(self, load, ttl):
        self.load, self.ttl, self.lock = load, ttl, threading.Lock()
        self.value, self.error, self.next_load = None, "", 0

    def get(self):
        # While one request refreshes, the others get the old value instead of waiting.
        if not self.lock.acquire(blocking=self.value is None):
            return self.value
        try:
            if time.time() >= self.next_load:
                try:
                    self.value = self.load()
                    self.next_load = time.time() + self.ttl
                except Exception as e:
                    print("feed error:", e, file=sys.stderr)
                    self.error = str(e)
                    self.next_load = time.time() + min(self.ttl, RETRY)
            if self.value is None:
                raise RuntimeError(self.error)
            return self.value
        finally:
            self.lock.release()


class Feed:
    def __init__(self, key):
        self.key = key
        self.schedule = Cached(self.load_schedule, STATIC_TTL)
        self.live = Cached(self.load_live, LIVE_TTL)

    def load_schedule(self):
        return parse_static(fetch("rail-gtfs-static.zip", self.key))

    def load_live(self):
        _, trips, names = self.schedule.get()
        stamp, trains = parse_vehicles(fetch("rail-gtfsrt-vehiclepositions.pb", self.key))
        for t in trains:
            info = trips.get(t["trip"], {})
            t["route"] = t["route"] or info.get("route", "")
            t["shape"] = info.get("shape")
            t["headsign"] = info.get("headsign", "")
            t["next"] = names.get(t.pop("stop"), "")
        return {"time": stamp, "trains": trains}

    def network(self):
        if not self.key:
            return {"demo": True, **demo_network()}
        return {"demo": False, **self.schedule.get()[0]}

    def trains(self):
        if not self.key:
            return {"time": int(time.time()), "trains": demo_trains(time.time())}
        return self.live.get()


def make_handler(feed):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(ROOT / "static"), **kw)

        def do_GET(self):
            route = {"/api/network": feed.network, "/api/trains": feed.trains}.get(self.path.split("?")[0])
            if not route:
                return super().do_GET()
            try:
                status, body = 200, route()
            except Exception as e:  # report upstream failures to the page
                status, body = 502, {"error": str(e)}
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    return Handler


if __name__ == "__main__":
    key = load_key()
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", 8000))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # containers ignore it by default
    print(f"Headway on http://localhost:{port} ({'live' if key else 'DEMO: no WMATA_API_KEY'})")
    ThreadingHTTPServer((host, port), make_handler(Feed(key))).serve_forever()
