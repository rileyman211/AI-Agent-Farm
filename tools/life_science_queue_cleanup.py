import json, urllib.request

BASE="http://127.0.0.1:8765"

def req(path, method="GET", payload=None, token=""):
    headers={"Accept":"application/json"}
    if token:
        headers["X-ULTRON-Token"]=token
    data=None
    if payload is not None:
        data=json.dumps(payload).encode()
        headers["Content-Type"]="application/json"
    request=urllib.request.Request(BASE+path,data=data,headers=headers,method=method)
    with urllib.request.urlopen(request,timeout=20) as resp:
        return json.loads(resp.read().decode() or "{}")

token=req("/api/bootstrap").get("token","")
snap=req("/api/automation",token=token)
allowed={
    "active_cash_buyer_scout",
    "active_cash_microservice",
    "passive_income_factory",
    "passive_distribution_prep",
    "content_affiliate_pilot",
}
open_states={"QUEUED","STARTING","RUNNING","WAITING_HUMAN","PAUSED"}
cancelled=[]
paused=[]

for row in snap.get("jobs") or []:
    if str(row.get("state") or "").upper() in open_states and str(row.get("pack_id") or "") not in allowed:
        jid=str(row.get("id") or "")
        if jid:
            try:
                req(f"/api/automation/{jid}/cancel",method="POST",payload={},token=token)
                cancelled.append((jid,row.get("pack_id")))
            except Exception as exc:
                cancelled.append((jid,"ERROR:"+str(exc)))

for row in snap.get("schedules") or []:
    if row.get("enabled") and str(row.get("pack_id") or "") not in allowed:
        sid=str(row.get("id") or "")
        if sid:
            try:
                req(f"/api/automation/{sid}/pause",method="POST",payload={},token=token)
                paused.append((sid,row.get("pack_id"),row.get("name")))
            except Exception as exc:
                paused.append((sid,"ERROR:"+str(exc),row.get("name")))

print(json.dumps({"cancelled":cancelled,"paused":paused},indent=2))
