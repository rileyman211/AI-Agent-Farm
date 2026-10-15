"""Read-only, source-verified direct-employer ATS scout; no applications sent."""
import urllib.request,urllib.error,json,datetime,re,time
from pathlib import Path
BASE=Path(r'F:\Documents\Ultron\ULTRON_CURRENT\src')
OUT=BASE/'output'/'revenue_ops'/'verified_ats_candidates_20261015.json'
BOARDS={'caretalkhealth':'CareTalk Health','newsela':'Newsela','highwire':'Highwire','nutrafol':'Nutrafol'}
SKILLS=('marketing','content','operations','automation','social','coordinator','data analyst','research','quality assurance','workflow')
EXCLUDE=('senior','sr.','principal','director','vice president','vp,','chief ','head of','staff ','manager','lead ','licensed ','registered nurse','physician')
def qualifies(x):
 title=str(x.get('title') or '').lower().strip()
 location=str((x.get('location') or {}).get('name') or '').lower()
 # A label like 'Remote - Argentina' is NOT remote-US. Require explicit US geography.
 us_location=any(k in location for k in ('united states','usa','remote - us','remote, us','remote us','florida, us','us remote'))
 return bool(title and any(k in title for k in SKILLS) and not any(k in title for k in EXCLUDE) and us_location)
def get_json(url):
 req=urllib.request.Request(url,headers={'User-Agent':'ULTRON-Research/1.0 (public job openings; read-only)','Accept':'application/json'})
 with urllib.request.urlopen(req,timeout=11) as response:
  if response.status!=200:raise ValueError('HTTP '+str(response.status))
  data=response.read(1200000)
 return json.loads(data.decode('utf-8'))
def collect():
 result=[];checks=[]
 for slug,company in BOARDS.items():
  url='https://boards-api.greenhouse.io/v1/boards/'+slug+'/jobs'
  try:
   payload=get_json(url);jobs=payload.get('jobs')
   if not isinstance(jobs,list):raise ValueError('Missing jobs array')
   selected=[]
   for job in jobs:
    if not qualifies(job):continue
    direct=str(job.get('absolute_url') or '')
    if not (direct.startswith('https://job-boards.greenhouse.io/') or direct.startswith('https://boards.greenhouse.io/')):continue
    selected.append({'company':company,'role':job.get('title'),'location':(job.get('location') or {}).get('name'),'job_id':str(job.get('id')),'apply_url':direct,'source_url':url,'api_updated_at':job.get('updated_at'),'verification':'LIVE_200_OFFICIAL_GREENHOUSE_BOARD_API','apply_submitted':False})
   result.extend(selected)
   checks.append({'board':slug,'status':'LIVE_200','open_jobs':len(jobs),'candidate_matches':len(selected)})
  except Exception as e:
   checks.append({'board':slug,'status':'UNAVAILABLE','error':type(e).__name__+': '+str(e)[:180]})
 return result,checks
def main():
 candidates,checks=collect()
 OUT.parent.mkdir(parents=True,exist_ok=True)
 data={'verified_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'verification_scope':'Official Greenhouse public ATS currently listed jobs, not personal qualification or acceptance','sources':checks,'candidates':candidates,'status':'VERIFIED_OPEN_LISTINGS' if candidates else 'ZERO_VERIFIED_CANDIDATES','manual_application_required':True,'no_external_actions':True}
 OUT.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')
 print('ATS_QA_RESULT',json.dumps({'status':data['status'],'boards':checks,'candidate_count':len(candidates),'examples':candidates[:7],'physical_output':str(OUT)}))
if __name__=='__main__':main()
