from datetime import date,timedelta
import json,sqlite3
from app.score32 import score,evaluate,local_eval,monthly,z,summarize


def test_window():
    days=[(date(2026,1,31)+timedelta(days=i)).isoformat() for i in range(23)]
    m=dict(date=days[0],trade=days[1],rows=[dict(name=str(i),score=30-i) for i in range(30)])
    prices={day:{str(i):100 if j==1 else 110 if i<5 else 90 for i in range(30)} for j,day in enumerate(days)}
    assert evaluate(m,days[:-1],prices)["count"]==20
    r=evaluate(m,days,prices)
    assert r["start"]==days[1] and r["end"]==days[-1] and abs(r["top"]-.1)<1e-9
    assert summarize([r,dict(status="未到期")])["wins"]==1
    del prices[days[3]]["26"]
    assert evaluate(m,days,prices)["status"]=="行情不全"
    m["rows"][5]["score"]=m["rows"][4]["score"]
    prices[days[3]]["26"]=90
    assert evaluate(m,days,prices)["status"]=="第五名并列"


def test_monthly(tmp_path):
    db=sqlite3.connect(":memory:")
    db.execute("create table sw_calendar20(day,opened)")
    db.execute("create table sw_industry_daily(industry,trade_date,close)")
    start=date(2026,1,30)
    dates=[start+timedelta(days=i) for i in range(40)]
    names=[str(i) for i in range(30)]
    for d in dates:
        db.execute("insert into sw_calendar20 values(?,?)",(d.strftime("%Y%m%d"),int(d.weekday()<5)))
        if d.weekday()<5:
            db.executemany("insert into sw_industry_daily values(?,?,100)",[(n,d.strftime("%Y%m%d")) for n in names])
    x=dict(date=str(start),source="synthetic",columns=list("LPNAH"),values={n:[v]*5 for n,v in zip(names,z(range(30)))})
    path=tmp_path/(str(start)+".json")
    path.write_text(json.dumps(x))
    def read():return monthly(tmp_path,db,dates[-1],"2025-12-31",names)
    rows,issues=read()
    assert len(rows)==1 and not issues and rows[0]["rows"][0]["name"]=="29"
    result=local_eval(db,rows[0],dates[-1])
    assert result["diff"]==0 and summarize([result])["wins"]==0
    db.execute("delete from sw_calendar20 where day='20260210'")
    assert local_eval(db,rows[0],dates[-1])["status"]=="缺交易日历"
    del x["values"]["29"]
    path.write_text(json.dumps(x))
    assert read()[0]==[]
