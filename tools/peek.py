"""Run from repository root: python -m tools.peek --help."""
import argparse
import asyncio
import json
import sys
import aiohttp
from custom_components.wled_visualizer.decoder import Geometry
from custom_components.wled_visualizer.liveview import Controller, StreamPool


async def main(args):
    geometry = Geometry(args.width, args.height, args.matrix)
    controller = Controller(args.url, args.mac, geometry)
    received = []
    done = asyncio.Event()
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        pool = StreamPool(session)
        def consume(event):
            if event.mode != 'live':
                print(event.reason, file=sys.stderr)
                return
            if done.is_set(): return
            frame = event.frame
            received.append(frame)
            print(json.dumps({'frame':len(received),'width':geometry.width,'height':geometry.height,
                              'pixels':list(frame.pixels),
                              **({'tree':list(frame.segment(0,100)), 'topper':list(frame.segment(100,108))} if geometry == Geometry(108) else {})}), flush=True)
            if len(received) >= args.frames: done.set()
        unsub = pool.get(controller).subscribe(consume, args.fps)
        try:
            await asyncio.wait_for(done.wait(), args.timeout)
        except TimeoutError:
            print('FAIL: no sufficient full-resolution frames within timeout', file=sys.stderr)
            return 1
        finally:
            unsub()
            await pool.close()
    print(f'PASS: {len(received)} full-resolution frames received', file=sys.stderr)
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url',required=True,help='Trusted controller HTTP origin')
    parser.add_argument('--mac',required=True,help='Expected MAC from /json/info')
    parser.add_argument('--width',type=int,required=True,help='Strip LED count or matrix width')
    parser.add_argument('--height',type=int,default=1)
    parser.add_argument('--matrix',action='store_true')
    parser.add_argument('--frames',type=int,default=5)
    parser.add_argument('--fps',type=int,default=5)
    parser.add_argument('--timeout',type=float,default=15)
    args=parser.parse_args()
    if not 1 <= args.frames <= 1000 or not 1 <= args.fps <= 15 or args.timeout <= 0: parser.error('Invalid frames, FPS or timeout')
    raise SystemExit(asyncio.run(main(args)))
