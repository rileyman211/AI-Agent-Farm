"""Inspect/run finite fictional-site QA and save it to an existing draft project."""
from __future__ import annotations
import argparse
from contextlib import closing
import importlib
from importlib.machinery import ModuleSpec
import json
from pathlib import Path
import sqlite3
import sys
from types import ModuleType
import zoneinfo

ROOT=Path(__file__).resolve().parents[1]
PACKAGE='_price_marketing_website_qa_engine'
if PACKAGE not in sys.modules:
    namespace=ModuleType(PACKAGE);namespace.__package__=PACKAGE;namespace.__path__=[str(ROOT/'engine')]
    namespace.__spec__=ModuleSpec(PACKAGE,loader=None,is_package=True);sys.modules[PACKAGE]=namespace
def module(name):return importlib.import_module(PACKAGE+'.price_marketing_'+name)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['inspect','run'])
    parser.add_argument('--db',type=Path,required=True);parser.add_argument('--opportunity',type=int,required=True)
    parser.add_argument('--site',type=Path,required=True);parser.add_argument('--deliverable-index',type=int,required=True)
    parser.add_argument('--project-revision-id',type=int);parser.add_argument('--project-sha256')
    parser.add_argument('--manifest-sha256');parser.add_argument('--page',action='append',dest='pages')
    parser.add_argument('--owner');parser.add_argument('--run-key')
    args=parser.parse_args(argv)
    try:
        if (ROOT/'timezone/America/New_York').is_file():
            zoneinfo.reset_tzpath([str(ROOT/'timezone')]);zoneinfo.ZoneInfo.clear_cache()
        zoneinfo.ZoneInfo('America/New_York')
        recovery=module('workspace_recovery');path=recovery._database_path(args.db)
        with closing(recovery._readonly(path)) as db:recovery._inventory(db)
        store=module('enquiries').EnquiryStore(path)
        opportunities=module('opportunities').OpportunityStore(store)
        discovery=module('discovery').DiscoveryStore(opportunities)
        ready=module('readiness').ReadinessStore(discovery)
        projects=module('onboarding').OnboardingStore(ready);qa=module('website_qa')
        if args.command=='inspect':
            row=projects.bundle(args.opportunity)['latest']
            if not row:raise ValueError('Save a draft project before artifact QA.')
            identity,_=qa.artifact(args.site)
            if row['scope']['service_kind'] not in {'WEBSITE','WEBSITE_AND_AI'} or not 1<=args.deliverable_index<=len(row['scope']['deliverables']):
                raise ValueError('Choose an existing website deliverable index.')
            result=dict(project_revision_id=row['id'],project_sha256=qa.project_hash(row),project_stale=row['stale'],
                        deliverable_index=args.deliverable_index,deliverable=row['scope']['deliverables'][args.deliverable_index-1],
                        artifact=identity,scope_mapping='OPERATOR_SELECTED_UNVERIFIED',limits=qa.LIMITS,saved=False,tests_run=False)
        else:
            result=qa.attach(projects,args.opportunity,project_revision_id=args.project_revision_id,project_sha256=args.project_sha256,
                site=args.site,manifest_sha256=args.manifest_sha256,pages=args.pages,deliverable_index=args.deliverable_index,
                owner=args.owner,run_key=args.run_key)
            result.update(saved=True,delivery_started=False,client_acceptance_verified=False)
        print(json.dumps(result,indent=2));return 0
    except (ValueError,OSError,RuntimeError,sqlite3.Error,zoneinfo.ZoneInfoNotFoundError) as error:
        print(json.dumps({'saved':False,'error':str(error),'instruction':'Inspect the saved project/history before another explicit run; no automatic retry.'}),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
