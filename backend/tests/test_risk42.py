import pytest
from app import risk42 as r
from app.allocation41 import BOND,GOLD,POOL,targets


def test_contributions():
    cov=[[.16,.001,.035],[.001,.002,-.002],[.035,-.002,.09]]
    original=[.38,.4,.22]
    w=r.overlay(original,cov)
    assert all(0<=x<=y for x,y in zip(w,original))
    sigma,rc=r.risk(w,cov)
    assert sum(rc)==pytest.approx(sigma)
    assert sigma<=.100000001
    assert all(v<=limit+1e-10 for v,limit in zip(rc,r.CAPS))
    assert w[0]<original[0] and w[2]<original[2]


def test_hedge_and_zero():
    cov=[[.01,-.001,0],[-.001,.0004,0],[0,0,.0001]]
    w=[.4,.4,.2]
    assert r.risk(w,cov)[1][1]<0
    assert r.overlay(w,cov)==w
    assert r.overlay(w,[[0.]*3 for _ in range(3)])==w


def test_matched():
    leaders=sorted(POOL)[:5]
    p=dict(joint=[.3,.4,.1],leaders=leaders,exposure=.8,vol=.3)
    s=targets(p,4)
    b=targets(p,4,benchmark=True)
    assert len(s)==7 and len(b)==32
    for v in (s,b):
        assert (v[GOLD],v[BOND])==(.1,.4)
        assert sum(v.values())==pytest.approx(.8)
    alt=targets(p,4,no_gold=True)
    assert alt[BOND]==.5 and GOLD not in alt
    assert sum(alt.values())==pytest.approx(sum(s.values()))


def test_no_future_and_missing():
    dates=['2018-%03d'%i for i in range(122)]
    px={d:dict.fromkeys(POOL,100.) for d in dates}
    for i,d in enumerate(dates):
        px[d][BOND]=10+i*.01
        px[d][GOLD]=10+i%2
    leaders=sorted(POOL)[:5]
    plans={dates[120]:dict(signal=dates[119],targets=[leaders])}
    _,orders=r.schedule(dates,px,plans,'2018',0)
    px[dates[120]][GOLD]=5555.
    _,delayed=r.schedule(dates,px,plans,'2018',1)
    assert orders[dates[120]]==delayed[dates[121]]
    del px[dates[119]][BOND]
    with pytest.raises(r.Stop):
        r.schedule(dates,px,plans,'2018',0)
