"""Local input admission for the declared Ollama context allocation.

This is an intentionally conservative byte-budget policy, not a tokenizer. It
counts exact UTF-8 request bytes at one budget unit per byte and reserves a
bounded minimum generation allowance plus explicit template/special-token headroom.
The requested generation count is a ceiling: its effective cap may decrease to
fit this allocation, and that decrease is recorded explicitly in the receipt.
It can refuse prompts a real tokenizer could fit. It does not prove that an
unknown model template/tokenizer or an older server retains the supplied input.
Never replace missing tokenizer evidence with a bytes/4 claim or silently grow
the configured context to make a request pass.
"""
from __future__ import annotations

import os
import re
import hashlib
import json

MAX_DECLARED_CONTEXT = 1_048_576


class ProviderContextError(RuntimeError):
    """A local admission refusal: no generation request was sent."""

    def __init__(self, message, admission=None):
        super().__init__(message)
        self.admission = admission or {}


def is_context_admission_failure(error):
    """Recognize the host's durable refusal marker, not generic context prose."""
    return 'context_admission_blocked:' in str(error or '').lower()


def model_metadata_facts(payload):
    """Sanitized advertised facts shared by admission and terminal diagnostics."""
    info = payload.get('model_info') if isinstance(payload, dict) else None
    architecture = info.get('general.architecture') if isinstance(info, dict) else None
    if not isinstance(architecture, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', architecture):
        raise ValueError('missing architecture')
    capacity = info.get(architecture + '.context_length')
    capabilities = payload.get('capabilities')
    if (type(capacity) is not int or not 1 <= capacity <= MAX_DECLARED_CONTEXT
            or not isinstance(capabilities, list)
            or not all(isinstance(value, str) for value in capabilities)):
        raise ValueError('unknown model capacity or capabilities')
    template = payload.get('template')
    return {'architecture': architecture, 'advertised_model_context': capacity,
            'completion_capability_advertised': 'completion' in capabilities,
            'template_sha256': hashlib.sha256(template.encode('utf-8')).hexdigest()
            if isinstance(template, str) else None}


def _bounded_integer(env, key, default, *, minimum=1):
    raw = env.get(key, str(default))
    if isinstance(raw, bool) or not re.fullmatch(r'[0-9]+', str(raw).strip()):
        raise ProviderContextError(f'CONTEXT_ADMISSION_BLOCKED: {key} must be a bounded integer >= {minimum}')
    if len(str(raw).strip()) > 10:
        raise ProviderContextError(f'CONTEXT_ADMISSION_BLOCKED: {key} exceeds the bounded allocation limit')
    value = int(str(raw).strip())
    if not minimum <= value <= MAX_DECLARED_CONTEXT:
        raise ProviderContextError(f'CONTEXT_ADMISSION_BLOCKED: {key} must be between {minimum} and {MAX_DECLARED_CONTEXT}')
    return value


def admit_ollama_prompt(prompt, model, *, env=None):
    """Check a prompt without network/model activity or modifying its contents."""
    env = os.environ if env is None else env
    num_ctx = _bounded_integer(env, 'OLLAMA_NUM_CTX', 8192)
    requested_predict = _bounded_integer(env, 'OLLAMA_NUM_PREDICT', 4096)
    overhead = _bounded_integer(env, 'OLLAMA_CONTEXT_OVERHEAD', 256, minimum=0)
    configured_minimum = _bounded_integer(env, 'OLLAMA_MIN_OUTPUT_RESERVE', 1024)
    minimum = min(requested_predict, configured_minimum)
    if not isinstance(prompt, str):
        raise ProviderContextError('CONTEXT_ADMISSION_BLOCKED: prompt must be text')
    try:
        prompt_bytes = len(prompt.encode('utf-8'))
    except UnicodeEncodeError as exc:
        raise ProviderContextError('CONTEXT_ADMISSION_BLOCKED: prompt is not valid UTF-8 text') from exc
    available = num_ctx - minimum - overhead
    effective_predict = min(requested_predict, max(0, num_ctx - overhead - prompt_bytes))
    admission = {
        'policy': 'conservative_utf8_byte_budget_v1', 'model': str(model),
        'prompt_utf8_bytes': prompt_bytes, 'num_ctx': num_ctx,
        'requested_num_predict': requested_predict, 'num_predict': effective_predict,
        'effective_num_predict': effective_predict,
        'configured_min_output_reserve': configured_minimum,
        'minimum_output_reserve': minimum, 'template_token_reserve': overhead,
        'output_cap_reduced': effective_predict < requested_predict,
        'max_prompt_utf8_bytes': max(0, available),
        'tokenizer_verified': False, 'provider_input_retention_verified': False,
    }
    if available <= 0:
        raise ProviderContextError(
            'CONTEXT_ADMISSION_BLOCKED: minimum output/template reserve leaves no input budget; '
            'review the configured allocation. No generation request was sent.', admission,
        )
    if prompt_bytes > available:
        raise ProviderContextError(
            f'CONTEXT_ADMISSION_BLOCKED: {model} prompt is {prompt_bytes} UTF-8 bytes; '
            f'conservative input allowance is {available} after reserving at least {minimum} output '
            f'and {overhead} template units within num_ctx={num_ctx}. '
            'Decompose the mission/context or explicitly review calibrated model capacity. '
            'Nothing was truncated, no limit was increased, and no generation request was sent. '
            'This byte policy is not an exact tokenizer measurement.', admission,
        )
    return admission


def bound_ollama_call_to_remaining_budget(admission, context):
    """Reserve this request's full conservative input before allowing output.

    The engine supplies observed remaining stage/mission token counts. This is a
    pre-call bound, not a claim about the model tokenizer or server compliance;
    actual returned usage is still charged and checked by the engine.
    """
    limits = []
    for key, label, finite_key in (('stage_tokens_remaining', 'stage token limit', 'stage_token_limit_finite'),
                                   ('mission_tokens_remaining', 'mission token budget', 'mission_token_budget_finite')):
        if key not in context:
            if finite_key in context and context[finite_key] is not False:
                raise ProviderContextError(
                    f'BUDGET_ADMISSION_BLOCKED: {label} is finite but remaining usage is unknown; '
                    'no generation request was sent.', admission)
            continue  # Direct local provider calls have no engine-owned budget.
        remaining = context[key]
        if remaining is None and context.get(finite_key) is False:
            continue  # The engine explicitly configured this limit as unlimited.
        if type(remaining) is not int or remaining < 0:
            raise ProviderContextError(
                f'BUDGET_ADMISSION_BLOCKED: {label} exceeded or remaining usage is unknown; '
                'no generation request was sent.', admission)
        limits.append((label, remaining))
    if not limits:
        return admission
    label, remaining = min(limits, key=lambda item: item[1])
    # Match context admission's conservative unit convention. Keep template
    # headroom in addition to the complete prompt and a minimum output reserve.
    available_output = (remaining - admission['prompt_utf8_bytes']
                        - admission['template_token_reserve'])
    if available_output < admission['minimum_output_reserve']:
        raise ProviderContextError(
            f'BUDGET_ADMISSION_BLOCKED: {label} exceeded before generation; '
            'insufficient room for complete input and minimum output. '
            'No generation request was sent.', admission)
    old_cap = admission['num_predict']
    admission['num_predict'] = min(old_cap, available_output)
    admission['effective_num_predict'] = admission['num_predict']
    admission['output_cap_reduced'] = admission['num_predict'] < admission['requested_num_predict']
    admission['budget_output_cap_reduced'] = admission['num_predict'] < old_cap
    return admission


def workflow_output_contract(workflow, agent_id):
    """Give planning/production the explicit final QA file contract, not authority.

    Current-stage instructions still select this stage's work. A final output
    list must not make an intermediate producer perform later stages early.
    """
    if agent_id not in {'vector', 'forge'}:
        return ''
    qa = next(stage for stage in workflow['stages'] if stage['id'] == 'qa')
    required = qa.get('required_text_outputs', [])
    if not required:
        return ''
    contract = {'required_text_outputs': required,
                'require_output_provenance': qa.get('require_output_provenance', False),
                'require_source_review': qa.get('require_source_review', False)}
    return ('HOST FINAL OUTPUT CONTRACT: ' + json.dumps(contract, separators=(',', ':'))
            + '\nThese are final workflow review requirements. Follow the current stage scope. '
              'Plan file dependencies and acceptance criteria; produce only assigned files, '
              'preserving other correct files. Presence alone is not QA, approval or delivery.')


def mission_prompt_context(title, brief):
    """Exact already-normalized customer text shared by preflight and execution."""
    return f'\n\nMISSION TITLE: {title}\nMISSION BRIEF: {brief}'


def workflow_context_floors(workflow, prepared_policies, agent_prompts):
    """Yield mandatory role/stage/policy text, never a complete request estimate.

    Readiness and mission creation share this necessary lower bound. Dynamic
    workspace, tool results, headers and per-role model eligibility still need
    the ordinary per-request checks. Final QA must receive every pinned policy.
    """
    # The model metadata inspector executes this pinned module outside an
    # importable package. Artifact contracts are needed only for stage floors.
    from .artifact_contracts import stage_hint as artifact_stage_hint
    if len(workflow['stages']) > 128:
        raise ProviderContextError('CONTEXT_ADMISSION_BLOCKED: workflow exceeds bounded context assessment')
    for stage in workflow['stages']:
        selected = []
        if prepared_policies is not None:
            selected = (list(prepared_policies.content) if stage['id'] == 'qa' else
                        prepared_policies.manifest['stage_paths'].get(stage['id'], []))
        parts = [agent_prompts[stage['agent_id']], str(stage.get('instructions') or '')]
        contract = workflow_output_contract(workflow, stage['agent_id'])
        if contract:
            parts.append(contract)
        hint = artifact_stage_hint(workflow, stage)
        if hint:
            parts.append(hint)
        parts.extend(prepared_policies.content[path].decode('utf-8') for path in selected)
        yield stage['id'], '\n'.join(parts)
