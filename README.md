# Headway

A live 3D map of DC Metrorail. Needs Python 3.11+ and no packages.

Headway is unofficial. It is not affiliated with, sponsored by, or endorsed by the Washington Metropolitan Area Transit Authority (WMATA). WMATA provides the transit data, which may be late, incomplete, or wrong.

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

## Deploy

The Dockerfile runs on any container host. Loading the schedule takes a few seconds and peaks at about 130 MB of memory, so a 256 MB instance is enough.

    docker build -t headway .
    docker run -p 8080:8080 -e WMATA_API_KEY headway

- Store `WMATA_API_KEY` as a secret on the host. Never put it in the image or in the repo.
- Use a host that provides HTTPS and can limit requests per visitor. The server does neither.
- Run one instance. It keeps WMATA's data in memory, so all visitors share one live request every 10 seconds.
- Read the [WMATA terms](https://developer.wmata.com/license) and the [OpenFreeMap terms](https://openfreemap.org/tos/). WMATA prohibits offering its data to others through your own API, so `/api/*` is only for this page.

## License

[MIT](LICENSE). The license covers the code, not WMATA's data or the map tiles.
