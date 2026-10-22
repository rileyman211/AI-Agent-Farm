"""Local HTTP operator for the installed Price Marketing integration."""
import argparse
import json
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--port',type=int,default=8765)
    sub=ap.add_subparsers(dest='command',required=True)
    start=sub.add_parser('start');start.add_argument('--area',default='Pinellas Park and St. Petersburg, FL');start.add_argument('--quantity',type=int,default=30);start.add_argument('--assets',type=int,default=5)
    sub.add_parser('status');sub.add_parser('tick')
    queue=sub.add_parser('queue-assets');queue.add_argument('--prospect-id',required=True)
    args=ap.parse_args();base=f'http://127.0.0.1:{args.port}'
    try:
        with urlopen(base+'/api/bootstrap',timeout=5) as response:token=json.load(response)['token']
        if args.command=='start':path='/api/price-outreach/start';data={'area':args.area,'quantity':args.quantity,'asset_count':args.assets,'confirm':'START PRICE ASSET PIPELINE'}
        elif args.command=='tick':path='/api/price-outreach/tick';data={}
        elif args.command=='queue-assets':
            from urllib.parse import quote
            path='/api/revenue/prospects/'+quote(args.prospect_id,safe='')+'/enqueue';data={'priority':65}
        else:path='/api/price-outreach/pipeline';data=None
        req=Request(base+path,headers={'X-ULTRON-Token':token,'Content-Type':'application/json'},data=json.dumps(data).encode() if data is not None else None)
        with urlopen(req,timeout=60) as response:print(json.dumps(json.load(response),indent=2))
    except HTTPError as exc:raise SystemExit(exc.read().decode('utf-8','replace'))
    except URLError:raise SystemExit('Start your installed ULTRON runtime first. This operator does not start a second farm or send email.')
if __name__=='__main__':main()
