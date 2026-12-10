"""Render filtered flight-level quotes and historical data; retain old database."""
import argparse
import json
import sqlite3
import html
from pathlib import Path
from datetime import datetime,timezone

NAMES={"fliggy":"飞猪","tuniu":"途牛","qunar":"去哪儿","tongcheng":"同程","ctrip":"携程"}
def e(x): return html.escape(str(x))

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--since",required=True)
    args=ap.parse_args()
    cfg=json.loads(Path("monitor-settings.json").read_text(encoding="utf-8"))
    rules=cfg["flight_filter"]
    routes={(r["from"],r["to"],d) for r in cfg["routes"] for d in r["dates"]}
    platforms=cfg["platforms"]
    con=sqlite3.connect("data/prices.db")
    con.row_factory=sqlite3.Row
    history=[]
    for row in con.execute("SELECT * FROM flight_prices ORDER BY fetched_at"):
        r=dict(row)
        try: extra=json.loads(r.get("extra") or "{}")
        except (TypeError,ValueError): continue
        if extra.get("kind")!="flight_verified_v1" or (r["from_city"],r["to_city"],r["depart_date"]) not in routes: continue
        if r["platform"] not in platforms or r["flight_no"][:2] not in rules["airlines"] or not rules["depart_after"]<=r["depart_time"]<=rules["depart_before"]: continue
        if r["flight_no"] in rules.get("exclude_flight_nos", []): continue
        history.append({k:r[k] for k in ("platform","from_city","to_city","depart_date","price","airline","flight_no","depart_time","arrive_time","fetched_at")}|{"operating_confirmed":extra.get("operating_confirmed",False)})
    con.close()
    latest=[r for r in history if r["fetched_at"]>=args.since]
    def key(r): return (r["from_city"],r["to_city"],r["depart_date"],r["flight_no"],r["depart_time"])
    groups={}
    for r in latest:
        group=groups.setdefault(key(r),{})
        p=r["platform"]
        if p not in group or r["price"]<group[p]["price"]: group[p]=r
    rows=[]
    for route in cfg["routes"]:
        for d in route["dates"]:
            matches=[(k,v) for k,v in groups.items() if k[:3]==(route["from"],route["to"],d)]
            prefix=e(d)+" "+e(route["from_name"])+" → "+e(route["to_name"])
            if not matches:
                rows.append("<tr><td>"+prefix+"</td><td colspan='"+str(len(platforms)+4)+"' class='muted'>本轮暂无可核对的航班报价</td></tr>")
            for k,quotes in sorted(matches,key=lambda x:x[0][4]):
                best=min(quotes.values(),key=lambda r:r["price"])
                cells="".join("<td>"+("¥"+str(round(quotes[p]["price"])) if p in quotes else "—")+"</td>" for p in platforms)
                op="已识别" if best["operating_confirmed"] else "执飞未独立确认"
                rows.append("<tr><td>"+prefix+"</td><td>"+e(best["airline"])+" "+e(best["flight_no"])+"</td><td>"+e(best["depart_time"])+" → "+e(best["arrive_time"] or "未知")+"</td>"+cells+"<td class='best'>¥"+str(round(best["price"]))+"</td><td>"+op+"</td></tr>")
    now=datetime.now(timezone.utc).isoformat()
    out=Path("docs/data");out.mkdir(parents=True,exist_ok=True)
    (out/"latest.json").write_text(json.dumps({"generated_at":now,"round_start_utc":args.since,"filters":rules,"routes":cfg["routes"],"results":latest},ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"flight-history.json").write_text(json.dumps(history,ensure_ascii=False,indent=2),encoding="utf-8")
    heads="".join("<th>"+e(NAMES.get(p,p))+"</th>" for p in platforms)
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>东航南航 · 航班价格监控</title><style>
body{font:15px system-ui,sans-serif;background:#f1f4f8;color:#172337;margin:0}main{max-width:1200px;margin:auto;padding:24px}section{background:#fff;padding:20px;margin:18px 0;border-radius:12px}h1{font-size:25px}p{line-height:1.7}.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;min-width:800px}td,th{padding:12px 8px;text-align:left;border-bottom:1px solid #e6eaf0}th{background:#eef2f7}.best{color:#b42318;font-weight:700}.muted{color:#68758a}select{max-width:100%;padding:8px;margin:6px}canvas{width:100%;height:290px}a{color:#1759aa}</style><main>
<h1>东航 / 南航 · 航班价格监控</h1><p>北京大兴 ↔ 昆明长水 · 12:30—18:00 · 直飞 · 每日北京时间09:00</p>
<p class="muted">本轮起始 UTC："""+e(args.since)+"""。空白不代表无票；仅展示能关联航班号、机场和时间的报价，实际执飞与税费以购票页面为准。旧的航线最低价不混入本报告。</p>
<section><h2>本轮航班报价</h2><div class="wrap"><table><thead><tr><th>日期 / 航线</th><th>航班</th><th>起降时间</th>"""+heads+"""<th>最低报价</th><th>执飞信息</th></tr></thead><tbody>"""+ "".join(rows)+"""</tbody></table></div></section>
<section><h2>单航班历史价格</h2><select id="flight"></select><select id="platform"></select><canvas id="chart" height="290"></canvas><p id="status"></p><p><a href="flight-history.json">下载历史 JSON</a> · <a href="latest.json">本轮数据 JSON</a></p></section></main>
<script>
const s=document.getElementById('flight'),p=document.getElementById('platform'),c=document.getElementById('chart'),status=document.getElementById('status');
const k=r=>[r.depart_date,r.from_city+'→'+r.to_city,r.flight_no,r.depart_time].join(' ');
const names={fliggy:'飞猪',tuniu:'途牛',qunar:'去哪儿',tongcheng:'同程',ctrip:'携程'};
let all=[];
function draw(){let rows=all.filter(r=>k(r)===s.value&&r.platform===p.value);let daily={};rows.forEach(r=>{let d=new Date(r.fetched_at.replace(' ','T')+'Z');if(isNaN(d))return;let day=new Date(d.getTime()+8*3600000).toISOString().slice(0,10);daily[day]=daily[day]===undefined?r.price:Math.min(daily[day],r.price)});let data=Object.entries(daily).sort();let w=c.clientWidth||700;c.width=w;c.height=290;let ctx=c.getContext('2d');ctx.clearRect(0,0,w,290);if(!data.length){status.textContent='暂无该航班的历史报价';return;}let lo=Math.min(...data.map(x=>x[1])),hi=Math.max(...data.map(x=>x[1]));let max=hi===lo?hi+1:hi;let first=Date.parse(data[0][0]),last=Date.parse(data.at(-1)[0]);let xy=(d,v)=>[55+(w-80)*(Date.parse(d)-first)/(last-first||1),245-200*(v-lo)/(max-lo)];ctx.strokeStyle='#2563eb';ctx.lineWidth=2;ctx.beginPath();data.forEach(([d,v],i)=>{let[x,y]=xy(d,v);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke();ctx.fillStyle='#172337';ctx.font='12px sans-serif';data.forEach(([d,v],i)=>{let[x,y]=xy(d,v);ctx.beginPath();ctx.arc(x,y,3,0,7);ctx.fill();if(data.length<9||i===0||i===data.length-1){ctx.fillText('¥'+v,x-10,y-9);ctx.fillText(d.slice(5),x-13,265)}});status.textContent='记录天数 '+data.length+' · 最低 ¥'+lo+' · 最近 ¥'+data.at(-1)[1]+'（北京时间每日最低记录）';}
fetch('flight-history.json',{cache:'no-store'}).then(r=>r.json()).then(data=>{all=data;[...new Set(all.map(k))].sort().forEach(x=>s.add(new Option(x,x)));Object.keys(names).forEach(x=>p.add(new Option(names[x],x)));if(all.length)p.value=all[0].platform;draw()}).catch(()=>status.textContent='历史数据加载失败');s.onchange=draw;p.onchange=draw;window.onresize=draw;
</script></html>"""
    (out/"report.html").write_text(page,encoding="utf-8")
    print("Flight-level report:",len(latest),"current quotes;",len(history),"historical quotes")

if __name__=="__main__": main()
