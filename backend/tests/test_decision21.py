from datetime import date, timedelta
from sqlalchemy.orm import Session
import sqlite3
from app.routers.personal import verified_window, IndexKlineDaily
from test_personal import seed


def test_calendar_locked(tmp_path, monkeypatch):
    path=tmp_path/"quotes.db"
    monkeypatch.setenv("QUANT_RESEARCH_DB",str(path))
    engine=seed(path)
    start=date(2025,1,2)
    with Session(engine) as db:
        def check(n=50):
            return verified_window(db,"银行",start,start+timedelta(days=n))
        assert check()["state"]=="研究库或日历待核验"
        with sqlite3.connect(path) as c:
            c.execute("create table sw_calendar20(day text primary key,opened integer)")
            for i in range(1,60):
                day=start+timedelta(days=i)
                c.execute("insert into sw_calendar20 values(?,?)",(day.strftime("%Y%m%d"),int(day.weekday()<5)))
        assert check(10)["state"]=="观察中"
        result=check()
        assert result["state"]=="已到期" and result["end"]==date(2025,2,3)
        assert result["market"]==result["stock"]
        db.query(IndexKlineDaily).filter(IndexKlineDaily.trade_date==date(2025,1,6)).delete()
        assert check()["state"]=="缺行情" and check()["end"]==result["end"]
        with sqlite3.connect(path) as c:
            c.execute("delete from sw_calendar20 where day='20250107'")
        assert check()["state"]=="日历待核验"
