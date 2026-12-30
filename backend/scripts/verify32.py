"""Reproduce the bundled historical comparison with the original R21 engine/data.json."""
import sys,json
from pathlib import Path
from app.score32 import evaluate,signature,score,summarize


def verify(prices,archive):
    dates,assets,_,records=json.loads(Path(prices).read_text())[6]
    obj=json.loads(Path(archive).read_text())
    assert assets[1:]==obj["names"][:30] and dates==sorted(set(dates)) and len(records)==len(dates)
    matrix={day:{k:r[1] for k,r in zip(assets[1:],record[1:],strict=True)}
            for day,record in zip(dates,records)}
    result={}
    error=0
    for m in obj["months"]:
        rows=sorted([dict(name=obj["names"][r["id"]],score=r["s"],factors=r["f"],miss=r["miss"]) for r in m["rows"]],key=lambda r:-r["score"])
        month=dict(date=m["date"],trade=m["trade"],rows=rows)
        error=max(error,max(abs(r["score"]-v) for r,v in zip(rows,score([r["factors"] for r in rows]))))
        ev=evaluate(month,dates,matrix)
        result[m["date"]]=dict(signature=signature(month),complete=all(r["miss"]=="00000" for r in rows),**ev)
    print("max error",error,"all",summarize(result.values()),"complete",summarize([x for x in result.values() if x["complete"]]))
    print(dates[-1],[(k,x["status"]) for k,x in result.items() if x["status"]!="已结算"][:5])
    return dict(through=dates[-1],months=result)


if __name__=="__main__":
    report=verify(*sys.argv[1:3])
    Path(sys.argv[3]).write_text(json.dumps(report,ensure_ascii=False,separators=(",",":"))+"\n")
