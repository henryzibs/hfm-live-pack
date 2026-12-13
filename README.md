# Henry Football Manager – live data pack

This small repository rebuilds the game's live data pack every week (from Wikipedia and Wikidata, no paid service)
and publishes it with GitHub Pages. It contains no game code and no keys or passwords.

Setup steps are in HOSTING.md. The pack is built by `scripts/build_live_pack.py` and checked by `scripts/validate_live_pack.js`
before it is published; if the build or the check fails, the previous pack stays online.

Data sources: English Wikipedia (CC BY-SA 4.0), Wikidata (CC0), and the EA SPORTS FC ratings file bundled with the game (new players only).
