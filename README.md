# WLED Visualizer v0.1.0 — streaming core

First development milestone, not yet an installable Home Assistant integration. Adapted from the architecture of [HA Matrix Display](https://github.com/bronzedragon/ha-matrix), without modifying that repository. No frontend card, HA config flow, authentication bridge, manifest or HACS package in this milestone. Native WLED remains the owner of all lighting operations.

## Features

- Strict full-resolution strip (`L 1`) and matrix (`L 2`) RGB decoding; legacy JSON support. Sampled or mismatched frames are rejected, never padded with invented pixels.
- Verified configured MAC and LED geometry before subscribing. Origins are trusted configuration only, never browser input.
- One shared stream per MAC **inside a StreamPool**; one pool must be shared by the eventual integration. Per-viewer 1–15 FPS limiting; bounded reconnect backoff, idle cleanup and race-safe resubscription.
- Read-only: GET `/json/info`, WebSocket `/ws`, and `{"lv":true}`. The Peek subscription does not change LED state, preset, playlist or effect. No light commands.
- Segment slices are physical controller-order indices for 1D devices, not inferred geometry. Current Tree map: 0–99 Tree, 100–107 Topper. Matrix support uses complete rectangular frames.

## Important coexistence limitation

WLED Peek permits only one active live-stream recipient on each controller. Opening WLED Peek or the existing Matrix preview on the *same* device can displace this stream; reconnecting may in turn displace the other consumer. Close other previews before testing. The separate Christmas Tree and Matrix controllers do not conflict with each other. Do not run the new broker and the original Matrix broker against the same controller until interoperability is implemented. No changes to Matrix Display in this release.

Reference: [WLED WebSocket documentation](https://github.com/wled/WLED-Docs/blob/main/docs/interfaces/websocket.md), [Matrix Display liveview.py](https://github.com/bronzedragon/ha-matrix/blob/main/custom_components/matrix_display/liveview.py).

## Run the tests

On a Linux machine with Python 3.11+:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install 'aiohttp>=3.12,<4' 'pytest>=8'
python -m pytest -q
```

## Live smoke test — Christmas Tree

Run from the extracted repository root, on a machine that can reach WLED. Leave the Tree's playlist running. Close any browser Peek view for this controller first.

```sh
WLED=http://christmastree.local
MAC=$(curl -fsS "$WLED/json/info" | jq -er '.mac')
curl -fsS "$WLED/json/state" | jq '{on,ps,pl,seg:[.seg[]|{id,n,start,stop,on}]}'
python -m tools.peek --url "$WLED" --mac "$MAC" --width 108 --frames 5 > tree-frames.jsonl
curl -fsS "$WLED/json/state" | jq '{on,ps,pl,seg:[.seg[]|{id,n,start,stop,on}]}'
```

Compare the playlist ID (`pl`) before and after. A normal playlist may advance its current preset (`ps`) during the test. Verify lengths:

```sh
jq -c '{frame, total:(.pixels|length), tree:(.tree|length), topper:(.topper|length)}' tree-frames.jsonl
```

Expected per line: total=108, tree=100, topper=8. Check that topper colors correspond to the actual illumination and that playlist playback continues. Repeat with Topper Off and On, without opening WLED Peek. For a 20×20 controller, use its configured URL and MAC and `--width 20 --height 20 --matrix` instead; stop the original live preview first.

## Next milestones

v0.1.1: native WLED config-entry selection, authenticated HA API, read permission checks, per-controller pool lifecycle, automatic segment discovery; v0.2.0: Safari-compatible canvas card (linear/grid/segment); v0.3.0: tree and interchangeable topper renderers. No live firmware or HA browser testing performed for v0.1.0.
