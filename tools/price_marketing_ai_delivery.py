"""Inspect/run a closed fictional AI rehearsal against an existing draft project."""
from __future__ import annotations

import argparse
from contextlib import closing
import importlib
from importlib.machinery import ModuleSpec
import json
from pathlib import Path
import sys
import sqlite3
from types import ModuleType
import zoneinfo

ROOT=Path(__file__).resolve().parents[1]
PACKAGE='_price_marketing_ai_delivery_engine'
if PACKAGE not in sys.modules:
    namespace=ModuleType(PACKAGE);namespace.__package__=PACKAGE;namespace.__path__=[str(ROOT/'engine')]
    namespace.__spec__=ModuleSpec(PACKAGE,loader=None,is_package=True);sys.modules[PACKAGE]=namespace


def module(name):
    return importlib.import_module(PACKAGE+'.price_marketing_'+name)


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Repeated configuration fields are not accepted.')
        result[key]=value
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['inspect','run'])
    parser.add_argument('--db',type=Path,required=True);parser.add_argument('--opportunity',type=int,required=True)
    parser.add_argument('--deliverable-index',type=int,required=True);parser.add_argument('--configuration',type=Path)
    parser.add_argument('--project-revision-id',type=int);parser.add_argument('--project-sha256');parser.add_argument('--configuration-sha256')
    parser.add_argument('--owner');parser.add_argument('--run-key')
    args=parser.parse_args(argv)
    try:
        if (ROOT/'timezone/America/New_York').is_file():
            zoneinfo.reset_tzpath([str(ROOT/'timezone')]);zoneinfo.ZoneInfo.clear_cache()
        zoneinfo.ZoneInfo('America/New_York')
        recovery=module('workspace_recovery');path=recovery._database_path(args.db)
        with closing(recovery._readonly(path)) as db:recovery._inventory(db)
        store=module('enquiries').EnquiryStore(path);opps=module('opportunities').OpportunityStore(store)
        discovery=module('discovery').DiscoveryStore(opps);readiness=module('readiness').ReadinessStore(discovery)
        projects=module('onboarding').OnboardingStore(readiness);delivery=module('ai_delivery')
        configuration=None
        if args.configuration:
            config_path=recovery._path(args.configuration,workspace_data=False);recovery._ordinary(config_path,maximum=8192)
            with config_path.open('rb') as handle:raw=handle.read(8193)
            if len(raw)>8192:raise ValueError('Configuration is too large.')
            configuration=delivery.validate_configuration(json.loads(raw,object_pairs_hook=_pairs))
        if args.command=='inspect':
            parent=projects.bundle(args.opportunity)['latest']
            if (not parent or parent['scope']['service_kind'] not in {'AI_WORKFLOW','WEBSITE_AND_AI'} or
                    type(args.deliverable_index) is not int or not 1<=args.deliverable_index<=len(parent['scope']['deliverables'])):
                raise ValueError('Save a draft AI/combined project and select an existing AI deliverable first.')
            if configuration is None:configuration=delivery.template(parent)
            result=dict(project_revision_id=parent['id'],project_sha256=delivery.project_hash(parent),project_stale=parent['stale'],
                deliverable_index=args.deliverable_index,deliverable=parent['scope']['deliverables'][args.deliverable_index-1],
                scope_mapping='OPERATOR_SELECTED_UNVERIFIED',configuration=configuration,configuration_sha256=delivery._hash(configuration),
                limits=delivery.LIMITS,saved=False,tests_run=False)
        else:
            result=delivery.attach(projects,args.opportunity,project_revision_id=args.project_revision_id,project_sha256=args.project_sha256,
                configuration=configuration,configuration_sha256=args.configuration_sha256,deliverable_index=args.deliverable_index,
                owner=args.owner,run_key=args.run_key)
            result.update(saved=True,client_acceptance_verified=False,delivery_started=False)
        print(json.dumps(result,indent=2));return 0
    except (ValueError,OSError,RuntimeError,sqlite3.Error,zoneinfo.ZoneInfoNotFoundError) as error:
        print(json.dumps(dict(saved=False,error=str(error),instruction='Inspect saved project history before another explicit run; no automatic retry or real provider/destination.')),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
