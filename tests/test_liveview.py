import asyncio
import aiohttp
from aiohttp import web
import pytest
from custom_components.wled_visualizer.decoder import Geometry
from custom_components.wled_visualizer.liveview import Controller, LiveView, StreamPool

MAC='aabbccddeeff'

async def wait_for(predicate, timeout=2):
    async with asyncio.timeout(timeout):
        while not predicate(): await asyncio.sleep(.005)


async def server(*, mac=MAC, stall_first=False):
    stats={'connections':0,'active':0,'peak':0,'commands':[]}
    async def info(request):
        return web.json_response({'mac':mac,'leds':{'count':108}})
    async def ws(request):
        socket=web.WebSocketResponse(); await socket.prepare(request)
        stats['connections']+=1; attempt=stats['connections']; stats['active']+=1
        stats['peak']=max(stats['peak'],stats['active'])
        try:
            stats['commands'].append(await socket.receive_json())
            while not socket.closed:
                if stall_first and attempt==1:
                    await socket.send_json({'state':{'on':True}})
                else:
                    await socket.send_bytes(b'L\x01'+bytes([1,2,3])*108)
                # receive close promptly without losing the periodic frame cadence
                try:
                    m=await asyncio.wait_for(socket.receive(), .02)
                    if m.type in (aiohttp.WSMsgType.CLOSE,aiohttp.WSMsgType.CLOSED,aiohttp.WSMsgType.ERROR): break
                except TimeoutError: pass
        except (ConnectionError, RuntimeError): pass
        finally:
            stats['active']-=1
            await socket.close()
        return socket
    app=web.Application();app.router.add_get('/json/info',info);app.router.add_get('/ws',ws)
    runner=web.AppRunner(app);await runner.setup(); site=web.TCPSite(runner,'127.0.0.1',0);await site.start()
    return runner, f'http://127.0.0.1:{runner.addresses[0][1]}',stats


def test_shared_rate_limit_and_cleanup():
    async def run():
        runner,url,stats=await server()
        try:
            async with aiohttp.ClientSession() as session:
                pool=StreamPool(session); c=Controller(url,MAC,Geometry(108)); stream=pool.get(c)
                assert pool.get(c) is stream
                a=[];b=[]
                u=stream.subscribe(a.append,15);v=stream.subscribe(b.append,1)
                await wait_for(lambda:any(x.mode=='live' for x in a) and any(x.mode=='live' for x in b))
                await asyncio.sleep(.3)
                assert stats['connections']==1 and stats['peak']==1
                assert len([x for x in a if x.mode=='live'])>=3
                assert len([x for x in b if x.mode=='live'])==1
                u();v()
                await wait_for(lambda:stats['active']==0)
                assert stats['commands']==[{'lv':True}]
                await pool.close()
        finally: await runner.cleanup()
    asyncio.run(run())


def test_timeout_reconnect_even_with_state_messages():
    async def run():
        runner,url,stats=await server(stall_first=True)
        try:
            async with aiohttp.ClientSession() as session:
                stream=LiveView(session,Controller(url,MAC,Geometry(108)),frame_timeout=.1,retry_min=.02,retry_max=.04)
                events=[];stream.subscribe(events.append)
                await wait_for(lambda:any(e.mode=='live' for e in events))
                assert stats['connections']==2
                assert any(e.mode=='waiting' and e.reason!='Connecting' for e in events)
                assert stats['commands']==[{'lv':True},{'lv':True}]
                await stream.close()
        finally: await runner.cleanup()
    asyncio.run(run())


def test_mac_mismatch_no_stream():
    async def run():
        runner,url,stats=await server(mac='112233445566')
        try:
            async with aiohttp.ClientSession() as session:
                stream=LiveView(session,Controller(url,MAC,Geometry(108)),retry_min=.02,retry_max=.04)
                events=[];stream.subscribe(events.append)
                await wait_for(lambda:any('identity mismatch' in e.reason for e in events))
                assert stats['connections']==0
                await stream.close()
        finally: await runner.cleanup()
    asyncio.run(run())


def test_rapid_unsubscribe_resubscribe():
    async def run():
        runner,url,stats=await server()
        try:
            async with aiohttp.ClientSession() as session:
                stream=LiveView(session,Controller(url,MAC,Geometry(108)))
                a=[];b=[];u=stream.subscribe(a.append)
                await wait_for(lambda:any(e.mode=='live' for e in a))
                u();stream.subscribe(b.append)
                await wait_for(lambda:any(e.mode=='live' for e in b))
                assert stats['peak']==1
                await stream.close()
        finally: await runner.cleanup()
    asyncio.run(run())
