"""Explicit, policy-first choices of ULTRON task execution route.

This only selects a tested contract. It does not invoke OpenClaw, run a model,
write production files or approve external publication.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from typing import Literal


class TaskType(str, Enum):
    CSV_CLEAN = 'csv_clean'
    DOCUMENT_FORMAT = 'document_format'
    ETSY_KIT_REVIEW = 'etsy_kit_review'
    PUBLIC_LEAD_RESEARCH = 'public_lead_research'


@dataclass(frozen=True)
class Route:
    task_type: TaskType
    model: Literal['none', 'qwen3:14b']
    executor: str
    qa: tuple[str, ...]
    requires_owner_approval: bool
    why: str


ROUTES: dict[TaskType, Route] = {
    TaskType.CSV_CLEAN: Route(TaskType.CSV_CLEAN, 'none', 'python.csv + workbook renderer',
                              ('preserve string IDs', 'dedupe reconciliation', 'reopen XLSX', 'reproducible hashes'),
                              False, 'Deterministic data transformations are auditable; no inference needed'),
    TaskType.DOCUMENT_FORMAT: Route(TaskType.DOCUMENT_FORMAT, 'none', 'document renderer + PDF converter',
                                    ('DOCX opens', 'PDF pages render', 'no clipped content', 'verify totals'),
                                    False, 'Layout and conversion must be reproducible and visually inspected'),
    TaskType.ETSY_KIT_REVIEW: Route(TaskType.ETSY_KIT_REVIEW, 'none', 'asset inventory + human design review',
                                   ('source asset rights', 'media dimensions', 'ZIP extract', 'owner visual approval'),
                                   True, 'Existing creative assets must be inspected; neither generated art nor live edits are automatic'),
    TaskType.PUBLIC_LEAD_RESEARCH: Route(TaskType.PUBLIC_LEAD_RESEARCH, 'qwen3:14b', 'web source inspection + structured draft',
                                        ('each public claim sourced', 'no fabricated contact', 'no outreach'),
                                        True, 'Interpret observed public needs; verify current facts externally'),
}


def select_route(task_type: TaskType | str, *, ambiguity: bool = False, source_verified: bool = False) -> Route:
    try:
        kind = TaskType(task_type)
    except ValueError as exc:
        raise ValueError('Unknown task type: do not select a generic LLM fallback') from exc
    base = ROUTES[kind]
    if kind == TaskType.PUBLIC_LEAD_RESEARCH and not source_verified:
        raise ValueError('Live source-backed research is required before buyer claim drafting')
    if ambiguity and kind in (TaskType.CSV_CLEAN, TaskType.DOCUMENT_FORMAT):
        return Route(base.task_type, 'qwen3:14b', base.executor, base.qa, True,
                     'Language-model interpretation requires an explicit review before deterministic execution')
    return base
