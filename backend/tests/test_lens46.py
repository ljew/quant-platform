from app.lens46 import stats,turnover
from test_equity import attach,FastAPI,TestClient
import pytest


def test_windows():
    x=[.01,-.01]*10
    q=stats([2*v for v in x],x,x,20)
    assert q['beta']==pytest.approx(2) and q['wins']==10
    assert q['drawdown']<-.02 and q['curves'][0][-1]==pytest.approx((1.02*.98)**10-1)
    assert stats(x,[],[0]*20,20)['beta'] is None
    assert stats(x,[],x,20)['wins'] is None
    assert stats(x+[None],x,x,5)['curves'][0] is None
    assert stats(x,x,x,60)['vol'] is None


def test_amount():
    assert turnover([100000]*20+[200000]*5)==dict(amount=2,ratio=2)
    assert turnover([1]*24)['ratio'] is None
    assert turnover([1]*24+[0])['amount'] is None


def test_local(tmp_path,monkeypatch):
    path=tmp_path/'demo.db'
    monkeypatch.setenv('QUANT_RESEARCH_DB',str(path))
    app=FastAPI()
    attach(app,path)
    c=TestClient(app)
    u='/api/v1/equity/688166'
    assert 'lens' not in c.get(u).json()
    d=c.get(u+'?lens=true').json()
    assert d['lens']['dates'][-1]==d['asOf']
    for w,p in zip(d['lens']['windows'],d['perf']):
        assert [line[-1] for line in w['curves']]==pytest.approx([p['stock'],p['sector'],p['market']])
