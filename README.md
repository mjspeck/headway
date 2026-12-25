# Headway

A live 3D map of DC Metrorail. Local prototype; needs Python 3.8+ and no packages.

## Run

    python3 server.py

Open http://localhost:8000. Without a key it runs in demo mode (simulated trains on part of two lines).

## Live data

1. Register at https://developer.wmata.com/ and subscribe to the free tier.
2. Create a file named `.env` in this folder containing `WMATA_API_KEY=your-key`.
3. Restart the server.

The key stays in the server process; the browser never sees it. `.env` is git-ignored.

## Test

    python3 -m unittest

The train-heading tests run `static/app.js` in Node and are skipped if Node is not installed.

## Before making it a public website

- Put it behind a production web server (`http.server` is for local use) with HTTPS.
- Serve stale data when WMATA errors, and rate-limit visitors.
- Review WMATA's developer license and the map tile provider's terms (OpenFreeMap).
- Show data attribution and say the site is not affiliated with WMATA.
