const POLL_MS = 10000;
const TRAIN_LENGTH = 110, TRAIN_WIDTH = 26; // metres
const $ = id => document.getElementById(id);
const START_PITCH = 55;
const trains = new Map();
let net, paths = {}, followed = null;
const map = new maplibregl.Map({
  container: 'map', style: 'https://tiles.openfreemap.org/styles/positron',
  center: [-77.03, 38.897], zoom: 13.6, pitch: START_PITCH, bearing: -15, maxPitch: 70,
  // Keeps the followed train centred while the user turns, tilts or zooms.
  transformCameraUpdate: () => followed ? { center: followedCentre() } : {},
});

// Flat-earth metres are accurate enough at city scale.
const KX = 111320 * Math.cos(38.9 * Math.PI / 180), KY = 110540;
const xy = ([lon, lat]) => [lon * KX, lat * KY];
const ll = ([x, y]) => [x / KX, y / KY];

function makePath(coords) {
  const pts = coords.map(xy), at = [0];
  for (let i = 1; i < pts.length; i++)
    at.push(at[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  return { pts, at };
}

// Nearest distance along the path, and how far off it the point is.
function snap(path, point) {
  const p = xy(point);
  let best = { off: Infinity, d: 0 };
  for (let i = 1; i < path.pts.length; i++) {
    const a = path.pts[i - 1], b = path.pts[i];
    const dx = b[0] - a[0], dy = b[1] - a[1], len2 = dx * dx + dy * dy;
    const t = len2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2)) : 0;
    const off = Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
    if (off < best.off) best = { off, d: path.at[i - 1] + t * Math.sqrt(len2) };
  }
  return best;
}

function pointAt(path, d) {
  let i = 1;
  while (i < path.pts.length - 1 && path.at[i] < d) i++;
  const a = path.pts[i - 1], b = path.pts[i];
  const t = Math.max(0, Math.min(1, (d - path.at[i - 1]) / (path.at[i] - path.at[i - 1] || 1)));
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}

// WMATA's shapes have sideways kinks a few metres long at some stations, so the
// heading spans the train's length instead of using the one segment under it.
function along(path, d) {
  const a = pointAt(path, d - TRAIN_LENGTH / 2), b = pointAt(path, d + TRAIN_LENGTH / 2);
  return { p: pointAt(path, d), angle: Math.atan2(b[1] - a[1], b[0] - a[0]) };
}

function nearest(ids, point) {
  let best = null;
  for (const id of ids) {
    const s = snap(paths[id], point);
    if (!best || s.off < best.off) best = { id, ...s };
  }
  return best;
}

// Heading for a train drawn at its raw position: that of the closest track on any line.
function trackHeading(point) {
  const track = nearest(Object.keys(paths), point);
  return along(paths[track.id], track.d).angle;
}

function place(train, now) {
  const f = Math.min(1, (now - train.start) / POLL_MS);
  if (!train.path) {
    const [a, b] = [xy(train.fromLL), xy(train.toLL)];
    return { p: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], angle: train.heading };
  }
  return along(train.path, train.from + (train.to - train.from) * f);
}

function update(list) {
  const now = performance.now(), seen = new Set();
  for (const t of list) {
    seen.add(t.id);
    const line = net.lines.find(l => l.id === t.route);
    const point = [t.lon, t.lat];
    const ids = t.shape && paths[t.shape] ? [t.shape] : (line ? line.shapes : []);
    let hit = nearest(ids, point);
    if (hit && hit.off > 300) hit = null; // too far from track: show the raw position
    const key = hit ? hit.id : null;
    const old = trains.get(t.id);
    const same = old && hit && old.key === key;
    // Searching every track is slow, so a parked train keeps its heading.
    const parked = old && old.heading != null && old.toLL[0] === t.lon && old.toLL[1] === t.lat;
    trains.set(t.id, {
      info: t, color: line ? line.color : '#666', key, start: now,
      path: hit ? paths[key] : null,
      heading: hit ? null : parked ? old.heading : trackHeading(point),
      to: hit ? hit.d : 0,
      from: same ? old.from + (old.to - old.from) * Math.min(1, (now - old.start) / POLL_MS) : (hit ? hit.d : 0),
      fromLL: old ? old.toLL : point, toLL: point,
    });
  }
  for (const id of trains.keys()) if (!seen.has(id)) trains.delete(id);
  if (followed && !trains.has(followed)) stopFollowing();
  showCard();
}

// An extruded rectangle per train, so it reads as a 3D car.
function carShape({ p, angle }, length, width) {
  const c = Math.cos(angle), s = Math.sin(angle);
  return [[1, 1], [-1, 1], [-1, -1], [1, -1], [1, 1]].map(([u, v]) =>
    ll([p[0] + u * length / 2 * c - v * width / 2 * s, p[1] + u * length / 2 * s + v * width / 2 * c]));
}

function followedCentre() {
  return maplibregl.LngLat.convert(ll(place(trains.get(followed), performance.now()).p));
}

// setCenter() cancels any gesture, including one MapLibre has not recognised yet,
// so frame() must not call it between a press or scroll and the gesture's end.
const pointers = new Set();
let lastWheel = -Infinity;
const gesturing = () => pointers.size > 0 || performance.now() - lastWheel < 100 || map.isMoving();

function watchGestures() {
  const el = map.getCanvasContainer();
  el.addEventListener('pointerdown', e => pointers.add(e.pointerId));
  for (const type of ['pointerup', 'pointercancel']) window.addEventListener(type, e => pointers.delete(e.pointerId));
  el.addEventListener('wheel', () => { lastWheel = performance.now(); }, { passive: true });
}

function frame() {
  const now = performance.now();
  const scale = Math.max(1, 2 ** (14.5 - map.getZoom())); // stay visible zoomed out
  const features = [...trains.values()].map(t => ({
    type: 'Feature', properties: { id: t.info.id, color: t.color },
    geometry: { type: 'Polygon', coordinates: [carShape(place(t, now), TRAIN_LENGTH * scale, TRAIN_WIDTH * scale)] },
  }));
  map.getSource('trains').setData({ type: 'FeatureCollection', features });
  if (followed && !gesturing()) map.setCenter(followedCentre());
  requestAnimationFrame(frame);
}

function showCard() {
  const t = followed && trains.get(followed);
  $('card').style.display = t ? 'block' : 'none';
  if (!t) return;
  const line = net.lines.find(l => l.id === t.info.route);
  $('info').textContent = [line ? line.name : t.info.route,
    t.info.headsign && 'to ' + t.info.headsign, t.info.next && 'Next: ' + t.info.next]
    .filter(Boolean).join(' · ');
}

function stopFollowing() { followed = null; showCard(); }
$('stop').onclick = stopFollowing;
$('reset').onclick = () => map.easeTo({ bearing: 0, pitch: START_PITCH });

async function getJSON(url) {
  const r = await fetch(url), body = await r.json();
  if (!r.ok) throw new Error(body.error || r.status);
  return body;
}

async function poll() {
  try {
    const data = await getJSON('api/trains');
    update(data.trains);
    const age = Math.round(Date.now() / 1000 - data.time);
    $('status').textContent = net.demo ? 'Demo: simulated trains, not real service'
      : `${age > 60 ? 'Delayed · ' : ''}${trains.size} trains · data ${age}s old`;
  } catch (e) { $('status').textContent = 'Feed error: ' + e.message; }
  setTimeout(poll, POLL_MS);
}

map.on('load', async () => {
  try { net = await getJSON('api/network'); }
  catch (e) { $('status').textContent = 'Could not load network: ' + e.message; return; }
  for (const [id, coords] of Object.entries(net.shapes)) paths[id] = makePath(coords);

  const fc = features => ({ type: 'FeatureCollection', features });
  if (map.getSource('openmaptiles')) map.addLayer({
    id: 'buildings-3d', type: 'fill-extrusion', source: 'openmaptiles', 'source-layer': 'building', minzoom: 13,
    paint: { 'fill-extrusion-color': '#d6d3cd', 'fill-extrusion-opacity': 0.6,
             'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 8] },
  });
  map.addSource('lines', { type: 'geojson', data: fc(net.lines.flatMap((l, i) => l.shapes.map(s => ({
    type: 'Feature', properties: { color: l.color, offset: (i - (net.lines.length - 1) / 2) * 3 },
    geometry: { type: 'LineString', coordinates: net.shapes[s] } })))) });
  map.addLayer({ id: 'lines', type: 'line', source: 'lines',
    paint: { 'line-color': ['get', 'color'], 'line-width': 4, 'line-offset': ['get', 'offset'] } });
  map.addSource('stations', { type: 'geojson', data: fc(net.stations.map(s => ({
    type: 'Feature', properties: { name: s.name },
    geometry: { type: 'Point', coordinates: [s.lon, s.lat] } }))) });
  map.addLayer({ id: 'stations', type: 'circle', source: 'stations',
    paint: { 'circle-radius': 5, 'circle-color': '#fff', 'circle-stroke-color': '#222', 'circle-stroke-width': 2 } });
  map.addLayer({ id: 'station-names', type: 'symbol', source: 'stations', minzoom: 12.5,
    layout: { 'text-field': ['get', 'name'], 'text-font': ['Noto Sans Regular'], 'text-size': 12,
              'text-offset': [0, 1.2], 'text-anchor': 'top' },
    paint: { 'text-halo-color': '#fff', 'text-halo-width': 1.5 } });
  map.addSource('trains', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'trains', type: 'fill-extrusion', source: 'trains',
    paint: { 'fill-extrusion-color': ['get', 'color'], 'fill-extrusion-height': 30 } });
  map.on('click', 'trains', e => { followed = e.features[0].properties.id; showCard(); });
  map.on('mouseenter', 'trains', () => map.getCanvas().style.cursor = 'pointer');
  map.on('mouseleave', 'trains', () => map.getCanvas().style.cursor = '');
  watchGestures();
  await poll();
  frame();
});
