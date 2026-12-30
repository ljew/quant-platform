from datetime import datetime
import json
import pytest
from app import lab40 as l,sw_guard as g


def rows():
    return [dict(name=n,score=i,factors=[-i,4*i,-i,-i,4*i]) for i,n in enumerate(sorted(l.POOL))]


def test_fixed_rules():
    rs=rows()
    original,equal,three=l.picks(rs)
    assert original==equal and original==[r['name'] for r in rs[-5:][::-1]]
    assert three==[r['name'] for r in rs[:5]]
    rs[-5]['score']=rs[-6]['score']
    with pytest.raises(g.Stop):
        l.picks(rs)


def test_drift_no_double_cost():
    dates=['a','b','c']
    names=['1','2','3','4','5']
    prices={d:dict.fromkeys(names,1) for d in dates}
    plans={d:dict(targets=[names]) for d in dates}
    nav,dd,turn=l.simulate(dates,prices,plans,0,5)
    assert turn==pytest.approx(1/1.0005)
    assert nav[-1]==pytest.approx(1/1.0005)
    assert dd==pytest.approx(nav[-1]-1)
    prices['b']['1']=2
    n0,_,_=l.simulate(dates,prices,plans,0,0)
    assert n0==pytest.approx([1,1.2,1.08])


def test_plans(tmp_path,monkeypatch):
    now=datetime(2026,12,31,22)
    monkeypatch.setattr(g,'today',lambda:now)
    source=tmp_path/'factors32'
    source.mkdir()
    path=source/'2026-12-31.receipt34'
    path.write_text(json.dumps(dict(digest='sample',issued='2026-12-31T21:00:00+08:00')))
    rs=rows()
    x=dict(date='2026-12-31',values={r['name']:r['factors'] for r in rs},
           ranking=[(r['name'],r['score']) for r in rs])
    m=dict(forward=True,date=x['date'],rows=rs,check=dict(status='等待下一交易日'))
    assert not l.forward(tmp_path,[m])['logs']
    folder=tmp_path/'lab40'
    l.freeze(folder,x,path)
    with pytest.raises(FileExistsError):
        l.freeze(folder,x,path)
    assert not l.forward(tmp_path,[dict(m,forward=False)])['logs']
    assert 'diff' not in l.forward(tmp_path,[m])['logs'][0]
    m['check']=dict(status='已结算',returns=dict.fromkeys(l.POOL,.1),base=.1)
    assert l.forward(tmp_path,[m])['logs'][0]['diff']==[0,0,0]
    p=folder/'2026-12-31.json'
    item=json.loads(p.read_text())
    item['targets'][0]=[]
    p.write_text(json.dumps(item))
    assert l.forward(tmp_path,[m])['issues']
    assert not l.forward(tmp_path,[m])['logs']
