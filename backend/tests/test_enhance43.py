from app import enhance43 as e
from statistics import fmean,pstdev
import pytest


def test_inputs():
    data=e.inputs()
    assert len(data)==105 and all(set(x)==set(e.a.POOL) for x in data.values())
    assert max(data)=='2026-11-30'


def test_skips():
    t,prev='2021-01-29','2020-12-31'
    data={t:{i:[i,i] for i in range(15)},prev:{i:[0,0] for i in range(15)}}
    assert not e.changes(data,t,prev,0)
    z=e.changes(data,t,prev,1)
    assert abs(fmean(z.values()))<1e-10 and abs(pstdev(z.values())-1)<1e-10
    data[t][1][1]=None
    assert not e.changes(data,t,prev,1)


def test_breadth():
    assert [e.size(3,i) for i in (10,11,19,20)]==[8,5,5,3]
    with pytest.raises(e.Stop):
        e.r.covariance([{}]*61,['a','a','b'],3)
