from app.budget44 import adjust,drawdowns
import pytest

P=dict(breadth=19,exposure=.8,vol=.2,joint=[.4,.33,.17],cov=[[.04,0,0],[0,.0004,0],[0,0,.01]])


def test_shadow_prefix():
    assert drawdowns([1,2,3],[.9,1.5,2])[1]==pytest.approx(-.1)
    assert drawdowns([1,2],[1.5,1.2])[2]==pytest.approx(-.2)


def test_release():
    strong=dict(P,breadth=20)
    assert adjust(P,-.1,3)['joint']==[.2,.165,.085]
    assert adjust(strong,-.12,3)['joint']==P['joint']
    assert adjust(strong,-.12,2)['cut']
    assert not adjust(P,-.099,2)['cut']


def test_limits():
    from app.risk42 import risk
    assert adjust(P,0,1)['joint']==P['joint']
    q=adjust(dict(P,breadth=20),-.11,4)
    sigma,rc=risk(q['joint'],P['cov'])
    assert sigma<=.125000001 and sum(q['joint'])<=1.00000001
    assert all(x<=cap+1e-9 for x,cap in zip(rc,[.1,.02,.03]))
    assert q['changed'] and not q['cut']
