"""Build or preview a scoped fictional client website. No farm or publication."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import webbrowser
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from engine.price_marketing_client_site import build_site,create_client_server


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='command',required=True)
    build=commands.add_parser('build');build.add_argument('--config',type=Path,required=True);build.add_argument('--output',type=Path,required=True)
    preview=commands.add_parser('preview');preview.add_argument('--site',type=Path,required=True);preview.add_argument('--db',type=Path,required=True);preview.add_argument('--port',type=int,default=8880);preview.add_argument('--no-browser',action='store_true')
    args=parser.parse_args(argv)
    try:
        if args.command=='build':print(json.dumps(build_site(args.config,args.output),indent=2));return 0
        server=create_client_server(args.site,args.db,args.port)
    except (OSError,ValueError,sqlite3.Error) as exc:
        print('Client website preparation could not open: '+str(exc),file=sys.stderr);return 2
    print('Fictional client website preview: '+server.local_url,flush=True)
    print('Local data is unverified; no model, message, payment or publication. Keep the private owner queue on the same database. Ctrl+C stops this preview.',flush=True)
    if not args.no_browser:
        try:webbrowser.open(server.local_url)
        except webbrowser.Error:pass
    try:server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:pass
    finally:server.server_close()
    return 0


if __name__=='__main__':raise SystemExit(main())
