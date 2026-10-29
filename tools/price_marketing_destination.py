"""Explicit synthetic handoff commands. No real CRM, network or customer send."""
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

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = '_price_marketing_destination_engine'
if PACKAGE not in sys.modules:
    namespace = ModuleType(PACKAGE); namespace.__package__ = PACKAGE; namespace.__path__ = [str(ROOT/'engine')]
    namespace.__spec__ = ModuleSpec(PACKAGE,loader=None,is_package=True); sys.modules[PACKAGE] = namespace


def module(name):
    return importlib.import_module(PACKAGE+'.price_marketing_'+name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command',required=True)
    create = commands.add_parser('fake-create',help='Create a new private fake database; never an existing file.')
    create.add_argument('--fake-db',type=Path,required=True)
    for name in ('inspect','prepare','dispatch','reconcile','resolve'):
        command = commands.add_parser(name)
        command.add_argument('--db',type=Path,required=True)
        if name in {'inspect','prepare'}:
            command.add_argument('--enquiry',type=int,required=True)
        else:
            command.add_argument('--intent',type=int,required=True)
            command.add_argument('--revision',type=int,required=True)
            command.add_argument('--action-sha256',required=True)
        if name in {'prepare','dispatch','reconcile'}:
            command.add_argument('--fake-db',type=Path,required=True)
        if name!='inspect':
            command.add_argument('--owner',required=True); command.add_argument('--note',required=True)
        if name=='prepare':
            command.add_argument('--version',type=int,required=True); command.add_argument('--run-key',required=True)
        if name=='dispatch':
            command.add_argument('--scenario',choices=['normal','outage','lost-ack','crash-after-write'],default='normal',help='Explicit local fault simulation only.')
        if name=='resolve':
            command.add_argument('--disposition',choices=['AUTHORIZE_RETRY','CONTINUE_MANUALLY'],required=True)
            command.add_argument('--evidence',required=True); command.add_argument('--prior-worker-stopped',action='store_true')
    args = parser.parse_args(argv)
    contract = module('destination')
    try:
        if args.command=='fake-create':
            fake = contract.LocalFakeDestination.create(args.fake_db)
            result = dict(destination_id=fake.identity,kind='LOCAL_FAKE',path=str(fake.path),truth_boundary=contract.TRUTH)
        else:
            recovery = module('workspace_recovery'); path = recovery._database_path(args.db)
            # Never initialize or modify an unrelated/old farm database.
            with closing(recovery._readonly(path)) as db:
                recovery._inventory(db)
            store = module('enquiries').EnquiryStore(path); service = contract.DestinationHandoff(store)
            if args.command=='inspect':
                result = dict(record=store.get(args.enquiry),handoffs=service.list(args.enquiry),actions_run=False)
            else:
                values = dict(owner=args.owner,note=args.note)
                if args.command in {'prepare','dispatch','reconcile'}:
                    fake = contract.LocalFakeDestination(args.fake_db)
                    if fake.path==path:
                        raise ValueError('The fake destination must be separate from the owner workspace.')
                    values['destination'] = fake
                if args.command=='prepare':
                    result = service.prepare(args.enquiry,expected_version=args.version,run_key=args.run_key,**values)
                else:
                    values.update(expected_revision=args.revision,action_sha256=args.action_sha256)
                    if args.command=='dispatch':
                        values['scenario'] = args.scenario
                    if args.command=='resolve':
                        values.update(disposition=args.disposition,evidence_reference=args.evidence,prior_worker_stopped=args.prior_worker_stopped)
                    result = getattr(service,args.command)(args.intent,**values)
        print(json.dumps(result,indent=2)); return 0
    except contract.SimulatedCrash:
        print(json.dumps(dict(error='Simulated post-write interruption. Workspace claim remains RUNNING; inspect, wait for its lease and explicitly reconcile. Never blindly retry.',real_external_actions=0)),file=sys.stderr)
        return 3
    except (ValueError,OSError,RuntimeError,sqlite3.Error) as error:
        print(json.dumps(dict(error=str(error),instruction='Inspect exact saved intent/history before another command. No automatic retry or real connector is enabled.')),file=sys.stderr)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
