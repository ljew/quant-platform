"""Opt-in local research collection. No updates to the existing research DB."""
import gzip
import hashlib
import json
import os
import time
from contextlib import closing
from datetime import date, timedelta
from app import factor33 as f, sw_guard as g
from app.score32 import local_days, score
from app import forward34 as forward


def status(folder):
    try:
        state = folder/'.status33'
        result = json.loads(state.read_text()) if state.exists() else dict(message='尚未执行，运行 Monthly-Update.command 设置')
        result['auto'] = (folder/'.auto33').exists() and os.getenv('QUANT_SCHEDULERS','1')!='0'
        return result
    except (OSError, ValueError, TypeError):
        return dict(message='检查采集目录权限和状态文件',auto=False)


def write(path, obj, new=False):
    tmp = path.with_suffix('.tmp33')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False))
    if new:
        try:
            os.link(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)
    else:
        tmp.replace(path)


def pages(fetch, api, fields, **params):
    seen = set()
    count = 0
    for _ in range(100):
        rows = fetch(api,fields,limit=1000,offset=count,**params)
        if not rows:
            return
        digest = hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).digest()
        if digest in seen:
            raise g.Stop(api+' 分页重复，已停止')
        seen.add(digest)
        count += len(rows)
        yield from rows
        if len(rows)<1000:
            return
    raise g.Stop(api+' 分页超限')


def collect(days, fetch, note):
    signal = days[-1]
    day = date.fromisoformat(signal)
    ends = list({d[:6]:d for d in days}.values())[-13:]
    if len(ends)!=13 or len(days)<241:
        raise g.Stop('交易日历不足')
    note('核验申万成分和量价')
    mapping = {r['index_code']:r['industry_name'] for r in fetch(
        'index_classify','index_code,industry_name',level='L1',src='SW2021')}
    if len(mapping)!=31 or set(mapping.values())!=g.NAMES:
        raise g.Stop('申万行业名称或数量不符')
    def holdings():
        for code in mapping:
            for flag in ('Y','N'):
                rows = list(pages(fetch,'index_member_all','l1_code,ts_code,in_date,out_date',
                                  l1_code=code,is_new=flag))
                if (not rows and flag=='Y') or any(r['l1_code']!=code for r in rows):
                    raise g.Stop(code+' 行业归属待核实')
                yield from rows
    stocks = f.members(holdings(),signal)
    groups, inputs = {}, {}
    for code,name in mapping.items():
        if name=='综合':
            continue
        groups[name] = [s for s,c in stocks.items() if c==code]
        if len(groups[name])<5:
            raise g.Stop(name+' 成分不足')
        data = {}
        for r in fetch('sw_daily','ts_code,trade_date,close,vol,pe,pb',ts_code=code,
                       start_date=days[-241],end_date=signal):
            d = r['trade_date']
            if r['ts_code']!=code or d in data:
                raise g.Stop(name+' 行情重复或错配')
            data[d] = [f.number(r[k]) for k in ('close','vol','pe','pb')]
        if sorted(data)!=days[-241:]:
            raise g.Stop(name+' 日线与交易日历不符')
        inputs[name] = f.market([data[d] for d in days[-241:]])
    note('清洗财报与首次公告')
    periods = [str(y)+q for y in range(day.year-3,day.year+1)
               for q in ('0331','0630','0930','1231') if str(y)+q<signal][-10:]
    def reports():
        for p in periods:
            rows = list(pages(fetch,'fina_indicator_vip','ts_code,ann_date,end_date,q_roe,or_yoy,q_profit_yoy',period=p))
            if (not rows and p!=periods[-1]) or any(r['end_date']!=p for r in rows):
                raise g.Stop(p+' 财报缺失或错期')
            yield from rows
    fin = dict(f.financial(reports(),day))
    note('配对分析师预测')
    def research():
        for i in range(2,272,10):
            yield from pages(fetch,'report_rc','ts_code,report_date,org_name,quarter,np',
                             start_date=g.key(day-timedelta(days=i+9)),end_date=g.key(day-timedelta(days=i)))
    changes = f.revisions(research(),day)
    note('核验 13 个月末后复权价')
    prices = []
    for d in ends:
        closes = {}
        for r in pages(fetch,'stk_factor','ts_code,trade_date,close_hfq',trade_date=d):
            if r['trade_date']!=d or r['ts_code'] in closes:
                raise g.Stop(d+' 复权价错期或重复')
            closes[r['ts_code']] = f.number(r['close_hfq'])
        if not closes:
            raise g.Stop(d+' 复权价缺失')
        prices.append(closes)
    for name,group in groups.items():
        inputs[name].extend(f.aggregate(group,fin,changes,prices))
    for label,col in zip(['盈利代理','ROE','收入','利润','预测方向','预测幅度','新高比例'],list(zip(*inputs.values()))[4:]):
        if sum(v is not None for v in col)<2:
            raise g.Stop(label+' 有效行业不足，检查接口权限或数据覆盖')
    values, flags = f.matrix(list(inputs.values()))
    return dict(date=day.isoformat(),source='Tushare / V33 月末重建',columns=list('LPNAH'),
                values=dict(zip(inputs,values)),miss=dict(zip(inputs,flags)),raw=inputs,
                members={n:len(v) for n,v in groups.items()})


def execute(folder, dbpath, stamp, provider=g.provider, scheduled=False):
    import fcntl
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/'.lock33').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return '已有采集任务'
        last_run = status(folder).get('stamp','')
        if scheduled and (not (folder/'.auto33').exists() or
                          (last_run[:10]==stamp.date().isoformat() and last_run[11:13]>='21')):
            return '本日无需再运行'
        phase = ''
        def note(msg, error=False):
            nonlocal phase
            phase = msg
            write(folder/'.status33',dict(message=msg,stamp=stamp.isoformat(' ',timespec='minutes'),error=error))
            return msg
        try:
            end = g.cutoff(stamp)
            last = forward.target(end,provider,g.key,g.Stop)
            if last<=date(2026,11,30):
                return note('等待 2026 年 12 月最后交易日收盘')
            if any(folder.glob(last.strftime('%Y-%m-??.json'))):
                return note(last.strftime('%Y-%m')+' 已有文件，不覆盖，请在评分页核验')
            note('检查交易日历')
            start = last-timedelta(days=450)
            rows = provider('trade_cal','cal_date,is_open',exchange='SSE',start_date=g.key(start),end_date=g.key(end))
            cal = {r['cal_date']:int(r['is_open']) for r in rows}
            dates = [g.key(start+timedelta(days=i)) for i in range((end-start).days+1)]
            if len(rows)!=len(dates) or sorted(cal)!=dates or any(cal[d] not in (0,1) or
                (cal[d] and date.fromisoformat(d).weekday()>4) for d in dates):
                raise g.Stop('交易日历不完整或冲突')
            opened = [d for d in dates if cal[d]]
            days = [d for d in opened if d<=g.key(last)]
            if len(days)<241 or days[-1][:6]!=g.key(last)[:6]:
                raise g.Stop('上月交易日不足')
            if last>end and days[-1][:6]!=g.key(end)[:6]:
                raise g.Stop('月末日历冲突')
            signal = date.fromisoformat(days[-1]).isoformat()
            with closing(g.connect(dbpath)) as db:
                expected = [signal]+[date.fromisoformat(d).isoformat() for d in opened[len(days):len(days)+1]]
                if local_days(db,signal,end)[:2]!=expected:
                    raise g.Stop('请先在日线轮动核验交易日历，再运行采集')
            cache = folder.parent/'.raw33'/signal
            cache.mkdir(parents=True,exist_ok=True,mode=0o700)
            def fetch(api,fields,**params):
                request = [api,fields,params]
                path = cache/(api+'-'+hashlib.sha256(json.dumps(request).encode()).hexdigest()+'.gz')
                if path.exists():
                    return json.loads(gzip.decompress(path.read_bytes()))['rows']
                if provider is g.provider:
                    time.sleep(.45)
                data = provider(api,fields,**params)
                if data:
                    tmp = path.with_suffix('.tmp')
                    tmp.write_bytes(gzip.compress(json.dumps(dict(request=request,rows=data,
                        stamp=g.today().isoformat()),ensure_ascii=False).encode()))
                    tmp.replace(path)
                return data
            x = collect(days,fetch,note)
            names = sorted(x['values'])
            scores = score([x['values'][n] for n in names])
            ranking = sorted(zip(names,scores),key=lambda item:-item[1])
            path = folder/(signal+'.json')
            proof = forward.receipt_path(path)
            if proof.exists():
                raise g.Stop('已有生成记录，缺少对应文件，请从备份恢复')
            x.update(version=34,source='Tushare / V34',ranking=ranking,
                     started=stamp.replace(tzinfo=g.CN).isoformat(),closeThrough=last.isoformat(),
                     collected=g.today().isoformat())
            write(path,x,new=True)
            done = g.today()
            write(proof,forward.receipt(path,done),new=True)
            if done < stamp:
                raise g.Stop('本机时间回退，请核对时钟和生成记录')
            if done.date().isoformat()==signal:
                try:
                    from app.lab40 import freeze
                    freeze(folder.parent/'lab40',x,proof)
                except Exception as exc:
                    return note(f'{signal} 已冻结，实验未留档 · '+type(exc).__name__)
                return note(f'{signal} 已冻结，等待下一交易日核验')
            missing = sum('1' in v for v in x['miss'].values())
            return note(f'{signal} 已重建，{missing} 个行业有缺项，仅作事后核对')
        except g.Stop as exc:
            return note(str(exc),True)
        except Exception as exc:
            return note(phase+' 未完成，请检查字段、缓存及挂载权限 '+type(exc).__name__,True)


def nightly():
    import logging
    from app.routers.rotation import score_folder,research_db
    folder = score_folder()/'factors32'
    while True:
        try:
            stamp = g.today()
            if stamp.hour>=21 and (folder/'.auto33').exists():
                execute(folder,research_db(),stamp,scheduled=True)
        except Exception as exc:
            logging.getLogger(__name__).warning('monthly33 %s',type(exc).__name__)
        time.sleep(600)


if __name__=='__main__':
    import argparse
    from app.routers.rotation import score_folder,research_db
    parser = argparse.ArgumentParser()
    parser.add_argument('mode',choices=['status','run','enable','disable'],default='status',nargs='?')
    mode = parser.parse_args().mode
    folder = score_folder()/'factors32'
    folder.mkdir(parents=True,exist_ok=True)
    flag = folder/'.auto33'
    if mode=='enable':
        flag.touch()
        if os.getenv('QUANT_SCHEDULERS','1')=='0':
            print('容器调度已关闭，需启用 QUANT_SCHEDULERS 后重启')
    elif mode=='disable':
        flag.unlink(missing_ok=True)
    elif mode=='run':
        print(execute(folder,research_db(),g.today()))
    print(json.dumps(status(folder),ensure_ascii=False))
    if mode=='run' and status(folder).get('error'):
        raise SystemExit(1)
