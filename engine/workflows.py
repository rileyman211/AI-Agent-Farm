from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Dict, Any, List


class WorkflowRegistry:
    def __init__(self, directory: Path):
        self.directory = directory
        self.workflows: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def reload(self):
        workflows = {}
        self.directory.mkdir(parents=True, exist_ok=True)
        for path in sorted(self.directory.glob("*.json")):
            workflow = json.loads(path.read_text(encoding="utf-8"))
            self._validate(workflow, path.name)
            if workflow["id"] in workflows:
                raise ValueError(f"duplicate workflow id {workflow['id']} in {path.name}")
            workflows[workflow["id"]] = workflow
        # Failed validation must not replace the live registry with a partial reload.
        self.workflows = workflows

    @staticmethod
    def _validate(workflow: Dict[str, Any], source: str):
        if (
            not isinstance(workflow, dict)
            or not isinstance(workflow.get("id"), str)
            or not workflow["id"].strip()
            or not isinstance(workflow.get("stages"), list)
            or not workflow["stages"]
        ):
            raise ValueError(f"invalid workflow in {source}")
        stages = workflow["stages"]
        for stage in stages:
            if not isinstance(stage, dict) or any(
                not isinstance(stage.get(key), str) or not stage[key].strip()
                for key in ("id", "agent_id", "label")
            ):
                raise ValueError(f"workflow {source} requires stage id, agent_id and label")
            if 'require_source_review' in stage and (
                stage['agent_id'] != 'watchdog' or type(stage['require_source_review']) is not bool
            ):
                raise ValueError(f"workflow {source} source review requires watchdog and a boolean")
            if 'required_text_outputs' in stage or 'require_output_provenance' in stage:
                if stage['agent_id'] != 'watchdog':
                    raise ValueError(f"workflow {source} output review contract requires watchdog")
                required = stage.get('required_text_outputs', [])
                if 'required_text_outputs' in stage and (
                    not isinstance(required, list) or not 1 <= len(required) <= 24
                ):
                    raise ValueError(f"workflow {source} required text outputs must be a bounded nonempty list")
                if not isinstance(required, list) or any(
                    not isinstance(path, str) or not path.startswith('output/')
                    or len(path) > 240 or str(PurePosixPath(path)) != path
                    or '..' in PurePosixPath(path).parts
                    or any(ord(char) < 32 or char in '\\:<>\"|?*' for char in path)
                    or not PurePosixPath(path).suffix
                    for path in required
                ) or len(set(required)) != len(required):
                    raise ValueError(f"workflow {source} required text outputs contain unsafe or duplicate paths")
                provenance = stage.get('require_output_provenance', False)
                if type(provenance) is not bool or (provenance and not required):
                    raise ValueError(f"workflow {source} output provenance requires a boolean and declared text outputs")
        ids = [s["id"] for s in stages]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate stage id in {source}")
        if "qa" not in ids:
            raise ValueError(f"workflow {source} requires a qa stage")
        if {"approval", "complete"} & set(ids):
            raise ValueError(f"workflow {source} uses a reserved stage id")
        for stage in stages:
            stage_id = stage["id"]
            if stage_id == "qa" and stage["agent_id"] != "watchdog":
                raise ValueError(f"workflow {source} qa stage requires watchdog")
            for key in ("on_pass", "on_revise"):
                target = stage.get(key)
                if target is None:
                    continue
                if stage["agent_id"] != "watchdog":
                    raise ValueError(f"workflow {source} {stage_id} routes require watchdog")
                if key == "on_pass" and target == "approval" and stage_id == "qa":
                    continue
                if not isinstance(target, str) or target not in ids:
                    raise ValueError(f"workflow {source} {stage_id} has invalid {key} target: {target}")

    def validate_for_execution(self, workflow_id: str, permissions) -> Dict[str, Any]:
        """Resolve the current graph and role contracts before a mission acquires work."""
        workflow = self.get(workflow_id)
        self._validate(workflow, workflow_id)
        for stage in workflow["stages"]:
            permissions.require(stage["agent_id"], "model")
            permissions.require(stage["agent_id"], "write_run")
        return workflow

    def get(self, workflow_id: str) -> Dict[str, Any]:
        if workflow_id not in self.workflows:
            raise KeyError(f"unknown workflow: {workflow_id}")
        return self.workflows[workflow_id]

    def list(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": w["id"],
                "name": w.get("name", w["id"]),
                "description": w.get("description", ""),
                "max_revisions": int(w.get("max_revisions", 2)),
                "stages": w.get("stages", []),
            }
            for w in self.workflows.values()
        ]
