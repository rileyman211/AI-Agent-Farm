from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Any, List


class WorkflowRegistry:
    def __init__(self, directory: Path):
        self.directory = directory
        self.workflows: Dict[str, Dict[str, Any]] = {}
        self.reload()

    def reload(self):
        self.workflows = {}
        self.directory.mkdir(parents=True, exist_ok=True)
        for path in sorted(self.directory.glob("*.json")):
            workflow = json.loads(path.read_text(encoding="utf-8"))
            self._validate(workflow, path.name)
            self.workflows[workflow["id"]] = workflow

    @staticmethod
    def _validate(workflow: Dict[str, Any], source: str):
        if not workflow.get("id") or not workflow.get("stages"):
            raise ValueError(f"invalid workflow in {source}")
        ids = [s.get("id") for s in workflow["stages"]]
        if len(ids) != len(set(ids)):
            raise ValueError(f"duplicate stage id in {source}")
        if "qa" not in ids:
            raise ValueError(f"workflow {source} requires a qa stage")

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