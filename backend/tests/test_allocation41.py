import pytest
from app import allocation41 as a


def test_breadth():
    keys=sorted(a.POOL)
    data=[dict.fromkeys(keys,10.) for _ in range(120)]
    assert a.rule(data,keys[:5])['exposure']==.2
    for k in keys[:19]:
        data[-1][k]=11
    assert a.rule(data,keys[:5])['exposure']==.5
    data[-1][keys[19]]=11
    assert a.rule(data,keys[:5])['exposure']==.8
    with pytest.raises(a.Stop):
        a.rule(data[:-1],keys[:5])


def test_matched():
    for i in range(4):
        p=dict(exposure=.8,vol=.5,leaders=sorted(a.POOL)[:5])
        w=a.targets(p,i)
        b=a.targets(p,i,True)
        for code in ('511010','518880'):
            assert w.get(code)==b.get(code)
        assert sum(w.values())==pytest.approx(sum(b.values()))
        assert sum(w.get(n,0) for n in a.POOL)==pytest.approx(.2 if i==3 else .8)
        assert w.get(a.GOLD,0)<=.25
        if i>1:
            assert sum(w.values())==pytest.approx(1)
            assert a.GOLD not in a.targets(p,i,no_gold=True)


def test_gold_attribution():
    p=dict(exposure=.5,vol=.1,leaders=sorted(a.POOL)[:5])
    days=['1','2','3']
    px={d:dict.fromkeys([*p['leaders'],a.BOND,a.GOLD],10.) for d in days}
    px['2'][a.GOLD]=12
    px['3'][a.GOLD]=9
    result=a.path(days,px,{'1':p},2,5)
    w=result['worst']
    assert w['start']=='2' and w['end']=='3'
    assert w['parts']['gold']==pytest.approx(result['dd'])
    assert w['parts']['stock']==0 and result['goldGain']<0
    assert a.path(days,px,{'1':p},2,5,no_gold=True)==a.path(days,px,{'1':p},1,5)


def test_timing():
    dates=[str(i+1000) for i in range(122)]
    px={d:dict.fromkeys(a.POOL,10.) for d in dates}
    px[dates[120]]=dict.fromkeys(a.POOL,1000.)
    plans={dates[120]:dict(signal=dates[119],targets=[sorted(a.POOL)[:5]])}
    for lag in (0,1):
        span,orders=a.schedule(dates,px,plans,'1000',lag)
        assert span[0]==dates[120+lag]
        assert orders[span[0]]['breadth']==0
