"""Extract flight-level prices without using route-level or calendar minima."""
import json
import re
import math
from collections import Counter
from .models import FlightPrice

MARKER = "flight_verified_v1"
NO = ("flightNo","flightNumber","flightName","flightNum","flight_no","flightNos","fn","fno","fltNo")
DEP = ("departureAirportCode","departAirportCode","depAirportCode","depAirport","departureAirport","departAirport","dAirportCode","dac","dpt","dAirport","departureAirportName","depAirportName","dAirportName")
ARR = ("arrivalAirportCode","arriveAirportCode","arrAirportCode","arrAirport","arrivalAirport","arriveAirport","aAirportCode","aac","apt","aAirport","arrivalAirportName","arrAirportName","aAirportName")
DT = ("departureTime","departTime","depTime","depTimeShow","depart_time","dTime","dt","dptTime","takeoffTime")
AT = ("arrivalTime","arriveTime","arrTime","arrTimeShow","arrive_time","aTime","at","aptTime","landingTime")
SEG = ("segments","flightSegments","segmentList","legs","flightLegs","flightSegmentList")
META = ("flight","flightInfo","flightDetail","flightBaseInfo","baseInfo","segment","flightSegment","f","fi")

def get(obj, keys):
    if not isinstance(obj, dict):
        return None
    low = {str(k).lower():v for k,v in obj.items()}
    for key in keys:
        v = low.get(key.lower())
        if v is not None and v != "":
            return v
    return None

def airport(v):
    if isinstance(v, dict):
        v = get(v, ("airportCode","iata","code","airportName","name"))
    if not isinstance(v, str):
        return ""
    v = v.strip().upper()
    for code, name in (("PKX","大兴"),("KMG","长水")):
        if v == code or name in v or re.search(r"\b"+code+r"\b",v):
            return code
    return v if re.fullmatch(r"[A-Z]{3}",v) else ""

def clock(v):
    if not isinstance(v,str):
        return ""
    m = re.search(r"(?<!\d)([01]\d|2[0-3]):[0-5]\d(?!\d)",v)
    if m:
        return m.group()
    if re.fullmatch(r"(?:[01]\d|2[0-3])[0-5]\d",v):
        return v[:2]+":"+v[2:]
    return ""

def number(v):
    if not isinstance(v,str):
        return ""
    v = re.sub(r"\s+","",v.upper())
    return v if re.fullmatch(r"[A-Z0-9]{2}\d{3,4}",v) else ""

def amount(v):
    try:
        x = float(v)
        return x if math.isfinite(x) and 100 <= x <= 50000 else None
    except (TypeError,ValueError):
        return None

def yes(v):
    return v is True or str(v).lower() in ("true","yes","1")

def metadata(node, direct_list=False):
    if not isinstance(node,dict):
        return None
    merged = dict(node)
    single = False
    for k in SEG:
        s = get(node,(k,))
        if isinstance(s,list):
            if len(s)!=1 or not isinstance(s[0],dict):
                return None
            merged.update(s[0])
            single = True
    for k in META:
        c = get(node,(k,))
        if isinstance(c,dict):
            merged.update(c)
    for obj in (node,merged):
        if any(yes(get(obj,(k,))) for k in ("isTransfer","hasTransfer","isConnecting","isCodeshare","isCodeShare","codeShare","hasStop","isStop")):
            return None
        if any(get(obj,(k,)) not in (None,"",0,"0",[],False) for k in ("stopCount","transferCount","connectionCount","stops")):
            return None
        direct = get(obj,("isDirect","nonstop","isNonStop"))
        if direct is not None and not yes(direct):
            return None
    if not (single or direct_list or yes(get(merged,("isDirect","nonstop","isNonStop")))):
        return None
    no = number(get(merged,NO))
    op = get(merged,("operatingFlightNo","actualFlightNo","operateFlightNo","operatingCarrierCode","actualAirlineCode","operatingAirlineCode"))
    if op:
        op_no = number(op)
        if op_no and op_no != no:
            return None
        if isinstance(op,str) and re.fullmatch(r"[A-Z0-9]{2}",op.upper()) and op.upper()!=no[:2]:
            return None
    return dict(flight_no=no, departure_airport=airport(get(merged,DEP)),
                arrival_airport=airport(get(merged,ARR)), depart_time=clock(get(merged,DT)),
                arrive_time=clock(get(merged,AT)), operating_confirmed=bool(op))

def as_prices(offers, platform, fc, tc, date, rules, logger):
    best, rejected = {}, Counter()
    for o in offers:
        no, dep = o.get("flight_no",""), o.get("depart_time","")
        price = amount(o.get("price"))
        if not number(no) or no[:2] not in rules["airlines"]:
            rejected["airline_or_no"]+=1
            continue
        if no in rules.get("exclude_flight_nos", []):
            rejected["excluded_flight"]+=1
            continue
        if o.get("departure_airport")!=fc or o.get("arrival_airport")!=tc:
            rejected["airport"]+=1
            continue
        if not dep or not rules["depart_after"]<=dep<=rules["depart_before"]:
            rejected["time"]+=1
            continue
        if price is None:
            rejected["price"]+=1
            continue
        key = (no,dep)
        p = FlightPrice(platform=platform,from_city=fc,to_city=tc,depart_date=date,price=price,
            airline={"MU":"东方航空","CZ":"南方航空"}.get(no[:2],no[:2]),flight_no=no,depart_time=dep,
            arrive_time=o.get("arrive_time") or "",
            extra=json.dumps({"kind":MARKER,"departure_airport":fc,"arrival_airport":tc,
                              "operating_confirmed":o.get("operating_confirmed",False)}))
        if key not in best or p.price<best[key].price:
            best[key]=p
    logger.info("[%s] %s %s-%s matched flight quotes=%d rejected=%s",platform,date,fc,tc,len(best),dict(rejected))
    return list(best.values())

def qunar_offers(text,logger):
    try:
        data = json.loads(text).get("data")
        if isinstance(data,str):
            data = json.loads(data)
    except (ValueError,TypeError,AttributeError):
        return []
    offers, keys = [], Counter()
    def scan(node):
        if isinstance(node,dict):
            if get(node,NO) is not None or any(isinstance(get(node,(k,)),dict) for k in META):
                keys.update(str(k) for k in node)
                meta = metadata(node)
                price = amount(get(node,("minPrice",)))
                if meta and price is not None:
                    offers.append({**meta,"price":price})
            for child in node.values():
                if isinstance(child,(dict,list)):
                    scan(child)
        elif isinstance(node,list):
            for child in node:
                scan(child)
    scan(data)
    logger.info("[qunar] flight candidates=%d; schema keys=%s",len(offers),sorted(keys)[:100])
    return offers

def tongcheng_offers(captured,has_ticket,logger):
    offers, keys = [], Counter()
    for item in captured:
        try:
            flights = json.loads(item.get("text","")).get("data",{}).get("fl") or []
        except (ValueError,TypeError,AttributeError):
            continue
        for flt in flights:
            if not isinstance(flt,dict):
                continue
            keys.update(str(k) for k in flt)
            for k in META+SEG:
                child=get(flt,(k,))
                if isinstance(child,dict):
                    keys.update(str(x) for x in child)
                elif isinstance(child,list):
                    for v in child:
                        if isinstance(v,dict):
                            keys.update(str(x) for x in v)
            meta=metadata(flt,direct_list=True)
            if not meta:
                continue
            prices=[amount(p.get("atp")) for p in (flt.get("lps") or [])
                    if isinstance(p,dict) and has_ticket(p.get("brs"))]
            prices=[p for p in prices if p is not None]
            if prices:
                offers.append({**meta,"price":min(prices)})
    logger.info("[tongcheng] flight candidates=%d; schema keys=%s",len(offers),sorted(keys)[:100])
    return offers
