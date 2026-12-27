"""Evidence-driven checks. Only fixed local queries, never model-supplied parameters."""
from math import isfinite
from time import perf_counter
from sqlalchemy.orm import Session
from . import assistant, rotation


class Gap(Exception):
    """Safe diagnostic for a failed evidence check."""


def options(req, data):
    if not req.adaptive or not data.get("R2") or "R1" not in data:
        return {}
    row = data["R2"]["value"]
    if row["name"] != req.sector or not valid(row, req.period):
        return {}
    choices = {f"rank{n}": f"核对{n}日排名与涨跌方向"
               for n in (5, 20, 60, 120) if n != req.period}
    if "industry" not in req.roles:
        choices["screen"] = "核对低估值与盈利改善筛选"
    return choices


def valid(row, period):
    return all(type(x) in (float,int) and isfinite(x)
               for x in (row.get("rank"), row.get(f"return{period}")))


def explore(req, data, checks, bind, emit=None, selected=None, stopped=None):
    choices = options(req, data)
    if not choices:
        return
    base = data["R2"]
    day, row = base["date"], base["value"]
    name, price = row["name"], row[f"return{req.period}"]
    shorter = req.period >= 60 or (row.get("delta") or 0) < 0
    first = {5:20,20:5 if shorter else 60,60:20,120:60}[req.period]
    key = selected if selected is not None else f"rank{first}"
    why = f"{name}近{req.period}日第{row['rank']}名，涨跌{price:+.2%}。"
    why += "总监选择补查。" if selected else ("核对短期变化。" if shorter else "核对较长周期。")
    for i in (1, 2):
        if key not in choices or (stopped and stopped.is_set()):
            return
        title = "自主补查 · " + choices.pop(key)
        if emit:
            emit(dict(kind="tool",name=title,params=why))
        start = perf_counter()
        ref = f"X{i}"
        following = None
        issue = "补查失败，保留原始证据。"
        try:
            if key == "screen":
                with Session(bind) as db:
                    x = assistant.industries(db)
                if x["benchmark"] is None or str(x["day"]) != day:
                    raise Gap("筛选样本不足或估值日期不同，停止补查。")
                hit = next((a for a in x["rows"] if a["name"] == name), None)
                value = dict(industry=name, match=hit, benchmark=x["benchmark"], period=x["period"])
                result = name + ("入选估值与盈利改善交集。" if hit else "未出现在筛选结果中，可能因样本不足，不能据此断定盈利恶化。")
            else:
                n = int(key[4:])
                snap = rotation.rotation(period=n)
                if not snap["quality"]["ok"] or str(snap["asOf"]) != day:
                    raise Gap("行情未核验或日期不同，停止跨期比较。")
                r = next((a for a in snap["rows"] if a["name"] == name), None)
                if not r or not valid(dict(rank=r["rank"], **{f"return{n}":r["returns"].get(n)}), n):
                    raise Gap("目标行业缺少有效排名或收益，停止补查。")
                ret = r["returns"][n]
                value = dict(industry=name, days=n, rank=r["rank"], change=ret)
                result = f"{name}近{n}日第{r['rank']}名，涨跌{ret:+.2%}。"
                if price * ret < 0:
                    result += f"与{req.period}日方向相反。"
                    if i == 1:
                        following = next((k for k in ("rank120","rank60","rank20") if k in choices),None)
                        why = result + "再核对一个周期，不能据此推断反转。"
                elif i == 1:
                    result += ("两个周期涨跌同向。" if price * ret > 0 else "至少一个周期涨跌为零。") + "结束补查。"
            data[ref] = dict(role="rotation", date=day, name=result, value=value)
        except Exception as exc:
            if isinstance(exc, Gap):
                issue = str(exc)
            checks.append(issue)
        ok = ref in data
        if emit:
            emit(dict(kind="tool",name=title,ms=round((perf_counter()-start)*1000),
                      refs=[ref] if ok else [],notes=[] if ok else [issue],
                      result=[result] if ok else []))
        if not ok or not following:
            return
        key = following
