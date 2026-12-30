from app import select45 as s


def test_source():
    panel=s.inputs()
    assert sum(x[0] is None for p in panel.values() for x in p.values())==2
    assert len(s.factors(panel['2018-04-27'])[3])==29
    assert all(len(s.factors(p)[2])==30 for p in panel.values())


def test_ties_and_missing():
    x={i:i//2 for i in range(16)}
    x[16]=None
    r=s.ranks(x)
    assert r[0]==r[1]<r[2] and 16 not in r
    assert not s.ranks({i:i for i in range(14)})


def test_confirmation():
    p={i:[i,-i,-i,-i] for i in range(20)}
    _,rev,flow,both=s.factors(p)
    assert both[19]==flow[19]<0<rev[19]
    rows=[dict(name=i,score=0.) for i in range(20)]
    assert s.select(rows,{})==list(range(5))
    assert s.select(rows,rev)==[19,18,17,16,15]
