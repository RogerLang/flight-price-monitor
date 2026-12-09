"""Persist non-secret route settings and prepare one cloud monitoring round."""
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

SETTINGS = Path("monitor-settings.json")
inputs = json.loads(os.environ.get("EVENT_INPUTS") or "null") or {}
settings = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
route_fields = ("from_code", "from_name", "to_code", "to_name", "depart_dates", "return_dates")
if any((inputs.get(k) or "").strip() for k in route_fields):
    def code(k):
        value = (inputs.get(k) or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise ValueError(f"{k} must be a three-letter code")
        return value

    def dates(k):
        values = [x.strip() for x in (inputs.get(k) or "").split(",") if x.strip()]
        return sorted({date.fromisoformat(x).isoformat() for x in values})

    fc, tc = code("from_code"), code("to_code")
    if fc == tc:
        raise ValueError("Departure and destination must differ")
    outbound, inbound = dates("depart_dates"), dates("return_dates")
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    if not outbound or any(d < today for d in outbound + inbound):
        raise ValueError("Supply at least one departure date and no past dates")
    platforms = [p.strip() for p in (inputs.get("platforms") or "fliggy,tuniu,qunar,tongcheng").split(",") if p.strip()]
    if not platforms or set(platforms) - {"fliggy", "tuniu", "qunar", "tongcheng", "ctrip"}:
        raise ValueError("Invalid platform list")
    threshold = int(inputs.get("threshold") or 0)
    if threshold < 0:
        raise ValueError("Threshold must be nonnegative")
    settings = {
        "flight_filter": settings.get("flight_filter", {}),
        "routes": [{"from": fc, "from_name": (inputs.get("from_name") or "").strip() or fc,
                    "to": tc, "to_name": (inputs.get("to_name") or "").strip() or tc,
                    "dates": outbound, "alert_threshold": threshold}],
        "platforms": list(dict.fromkeys(platforms)),
    }
    if inbound:
        settings["routes"].append({"from": tc, "from_name": settings["routes"][0]["to_name"],
            "to": fc, "to_name": settings["routes"][0]["from_name"], "dates": inbound,
            "alert_threshold": threshold})
    SETTINGS.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
routes = []
for route in settings.get("routes", []):
    future_dates = [d for d in route["dates"] if d >= today]
    if future_dates:
        routes.append({**route, "dates": future_dates})
if routes:
    cfg = yaml.safe_load(Path("config.example.yaml").read_text(encoding="utf-8"))
    cfg["routes"] = routes
    cfg["platforms"] = settings["platforms"]
    cfg["crawler"].update(headless=True, debug=False, flight_filter=settings.get("flight_filter"))
    key = os.environ.get("SERVERCHAN_KEY", "")
    cfg["notifier"]["serverchan"].update(enabled=bool(key), send_key=key)
    Path("config.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
else:
    print("No future dates configured; only deploy the website.")
with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
    f.write("active=" + str(bool(routes)).lower() + "\n")
