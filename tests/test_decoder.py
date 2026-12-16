import json
import pytest
from custom_components.wled_visualizer.decoder import Geometry, decode_frame


def test_tree_split():
    g = Geometry(108)
    pixels = bytes([255,0,0])*100 + bytes([0,0,255])*8
    f = decode_frame(b'L\x01'+pixels,g)
    assert f.segment(0,100) == ('ff0000',)*100
    assert f.segment(100,108) == ('0000ff',)*8
    with pytest.raises(ValueError): f.segment(100,109)


def test_matrix():
    g = Geometry(20,20,True)
    f = decode_frame(b'L\x02\x14\x14'+b'\x01\x02\x03'*400,g)
    assert f.pixels == ('010203',)*400
    with pytest.raises(ValueError): f.segment(0,10)


@pytest.mark.parametrize('raw', [b'',b'L',b'L\x03'+bytes(324), b'L\x01'+bytes(321),b'L\x01'+bytes(325),b'L\x02\x6c\x01'+bytes(324),'{','[]','{"state":{}}','{"leds":[]}'])
def test_invalid(raw):
    assert decode_frame(raw,Geometry(108)) is None


def test_sampled_and_wrong_matrix():
    g = Geometry(20,20,True)
    assert decode_frame(b'L\x02\x0a\x0a'+bytes(300),g) is None
    assert decode_frame(b'L\x02\x14\x14'+bytes(1203),g) is None
    assert decode_frame(b'L\x01'+bytes(1200),g) is None


@pytest.mark.parametrize('n',[0,2,True,'1'])
def test_json_sampling(n):
    assert decode_frame(json.dumps({'leds':['AABBCC']*108,'n':n}),Geometry(108)) is None


def test_json_full():
    assert decode_frame(json.dumps({'leds':['AABBCC']*108}),Geometry(108)).pixels == ('aabbcc',)*108
    assert decode_frame(json.dumps({'leds':['AABBCZ']*108}),Geometry(108)) is None


@pytest.mark.parametrize('args',[(0,),(-1,),(108,2),(True,),(256,2,True)])
def test_invalid_geometry(args):
    with pytest.raises(ValueError): Geometry(*args)
