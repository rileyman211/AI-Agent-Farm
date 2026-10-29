(function () {
  'use strict';
  // Private owner UI component. Requests use the existing session-authenticated
  // client; this asset contains no provider credentials or live release action.
  window.PriceReadiness = function (config) {
    const $ = id => document.getElementById(id);
    const commercial = [['legal_name','Client legal/business name'],['client_approver','Client approver — authority to verify'],['pricing_review_ref','Scope/pricing review reference — unverified'],['terms_ref','Commercial terms reference — unverified'],['agreement_ref','Agreement source/reference — unverified'],['payment_ref','Payment source/reference — unverified'],['payment_terms','Proposed payment schedule and terms']];
    const money = [['setup_fee_cents','Proposed setup fee'],['monthly_support_cents','Proposed monthly support fee'],['amount_due_cents','Proposed amount required before work']];
    const intake = [['client_owner','Client delivery owner'],['agency_owner','Agency delivery owner'],['objective','Project objective'],['baseline','Baseline, period and limits — or explicitly not measured'],['business_facts_ref','Approved business facts reference — unverified'],['material_rights_ref','Material rights reference — unverified'],['data_scope_ref','Permitted data/actions reference — unverified'],['access_ref','Account invitation/access evidence reference — unverified'],['retention','Retention and deletion arrangement to confirm'],['manual_fallback','Manual fallback and escalation route'],['support_ref','Support/handover scope reference — unverified'],['intake_ref','Intake record/source reference — unverified']];
    const categories = [['allowed_data_categories','Data categories proposed for use — one per line'],['excluded_data_categories','Excluded data categories — one per line']];
    const labels = Object.fromEntries([...commercial,...money,...intake,...categories,['unresolved_items','Unresolved issues / decisions']]);
    let bundle = null, opportunityId = null, dirty = false, needsReload = false, proposalOptions = [];

    function field(parent,key,label,type='textarea') {
      const caption = document.createElement('label'); caption.className='field-label';caption.htmlFor='ready-'+key;caption.textContent=label;
      const input=document.createElement(type==='textarea'?'textarea':'input');input.id='ready-'+key;
      if (type==='textarea') { input.rows=2;input.maxLength=1000; } else { input.type='text';input.maxLength=type==='currency'?3:20;if(type==='money')input.inputMode='decimal'; }
      $(parent).append(caption,input);
    }
    commercial.forEach(([key,label])=>field('readiness-commercial',key,label));
    money.forEach(([key,label])=>field('readiness-commercial',key,label+' (decimal amount; not approved)','money'));
    field('readiness-commercial','currency','Currency code for review','currency');
    intake.forEach(([key,label])=>field('readiness-intake',key,label));
    categories.forEach(([key,label])=>field('readiness-intake',key,label));

    function message(text,error=false) { $('readiness-notice').textContent=text;$('readiness-notice').hidden=!text;$('readiness-notice').dataset.tone=error?'error':'ok';config.notice(text,error); }
    function amount(value) {
      const text=value.trim();if(!text)return null;
      if(!/^\d+(\.\d{1,2})?$/.test(text))throw new Error('Enter proposed amounts with at most two decimal places, or leave them blank.');
      const [whole,fraction='']=text.split('.');const cents=Number(whole)*100+Number(fraction.padEnd(2,'0'));
      if(!Number.isSafeInteger(cents)||cents>100000000)throw new Error('That proposed amount is outside the supported range.');
      return cents;
    }
    function payload() {
      const value={commercial:{},intake:{},unresolved_items:$('readiness-unresolved').value.trim()};
      commercial.forEach(([key])=>{value.commercial[key]=$('ready-'+key).value.trim();});
      money.forEach(([key])=>{value.commercial[key]=amount($('ready-'+key).value);});
      value.commercial.currency=$('ready-currency').value.trim();
      intake.forEach(([key])=>{value.intake[key]=$('ready-'+key).value.trim();});
      categories.forEach(([key])=>{value.intake[key]=$('ready-'+key).value.split('\n').map(text=>text.trim()).filter(Boolean);});
      return value;
    }
    function sync() {
      const context=config.getContext();const blocked=!context.opportunity||context.busy||context.requireReload||needsReload;
      $('readiness-fields').disabled=blocked;$('save-readiness').disabled=blocked||!proposalOptions.length;
      $('reload-readiness').disabled=!context.opportunity||context.busy;
      $('use-saved-readiness').disabled=blocked||!bundle?.latest;
      $('check-readiness').disabled=blocked||dirty||!bundle?.latest;
    }
    function render(data,keepDraft=false) {
      const context=config.getContext();const preserve=keepDraft&&opportunityId===context.opportunity?.id;
      opportunityId=context.opportunity?.id||null;bundle=data.sales_readiness||null;needsReload=false;
      $('readiness-card').hidden=!context.opportunity||!data.sales_discovery?.draft_history.length;
      proposalOptions=data.sales_discovery?.draft_history||[];
      const latest=bundle?.latest,oldSelection=$('readiness-proposal').value;
      const selectedId=preserve?oldSelection:latest?.proposal_id||proposalOptions[0]?.id;
      $('readiness-proposal').replaceChildren(...proposalOptions.map(row=>{const option=document.createElement('option');option.value=row.id;option.textContent='Draft '+row.id+' · discovery '+row.discovery_revision;return option;}));
      if(selectedId&&!Array.from($('readiness-proposal').options).some(option=>option.value===String(selectedId))) {
        const option=document.createElement('option');option.value=selectedId;option.textContent='Draft '+selectedId+' · saved/editing reference';$('readiness-proposal').append(option);
      }
      if(selectedId)$('readiness-proposal').value=selectedId;
      $('readiness-summary').textContent=latest?'Readiness revision '+latest.revision+' · draft '+latest.proposal_id+' · '+(latest.stale?'STALE — review changed inputs. ':'')+'Proposal hash '+latest.proposal_sha256+'. References remain unverified.':'No readiness record. Save proposed terms and intake references against a specific draft. Missing details can remain empty.';
      if(!preserve) {
        $('readiness-owner').value=latest?.owner||context.opportunity?.owner||'';
        commercial.forEach(([key])=>{$('ready-'+key).value=latest?.readiness.commercial[key]||'';});
        money.forEach(([key])=>{const value=latest?.readiness.commercial[key];$('ready-'+key).value=value==null?'':(value/100).toFixed(2);});
        $('ready-currency').value=latest?.readiness.commercial.currency||'USD';
        intake.forEach(([key])=>{$('ready-'+key).value=latest?.readiness.intake[key]||'';});
        categories.forEach(([key])=>{$('ready-'+key).value=(latest?.readiness.intake[key]||[]).join('\n');});
        $('readiness-unresolved').value=latest?.readiness.unresolved_items||'';dirty=false;$('readiness-notice').hidden=true;
      } else dirty=true;
      const check=bundle?.latest_check;
      $('readiness-check-state').textContent=!check?'No evidence check recorded. Live sources are not connected.':check.status==='RUNNING'?'A previous check is running or unconfirmed. It is never automatically retried. Inspect history before an explicit new check.':check.stale?'Earlier check is stale. Review the latest proposal, source and readiness revision.':check.simulation_complete?'SIMULATED conditions matched. This is not live agreement, payment or permission to start delivery.':'Evidence check completed. Live agreement, payment and intake gates remain blocked.';
      const blockers=(latest?.missing_fields||[]).map(path=>labels[path.split('.').pop()]||path);
      if(latest?.stale)blockers.unshift('Readiness is tied to older proposal/source inputs.');
      blockers.push(...(check?.result.live_blockers||['Independent agreement, payment and completed-intake sources are not connected.']));
      $('readiness-blockers').replaceChildren(...blockers.map(text=>{const item=document.createElement('li');item.textContent=text;return item;}));
      const history=[...(bundle?.history||[]).map(row=>'Readiness revision '+row.revision+' · draft '+row.proposal_id+' · '+row.owner),...(bundle?.check_history||[]).map(row=>'Evidence check '+row.id+' · '+row.status+' · '+row.owner)];
      $('readiness-history').replaceChildren(...history.map(text=>{const item=document.createElement('li');item.textContent=text;return item;}));sync();
    }
    for(const name of ['input','change'])$('readiness-form').addEventListener(name,()=>{dirty=true;sync();});
    $('use-saved-readiness').addEventListener('click',()=>{render({sales_readiness:bundle,sales_discovery:{draft_history:proposalOptions}},false);message('The readiness form now shows the latest loaded saved fields. No gate was verified.');});
    $('reload-readiness').addEventListener('click',async()=>{
      try {await config.reload();message('Latest readiness loaded. Your editing fields are preserved; compare them, then use saved fields or save a reviewed revision.');}
      catch(error){message(error.message,true);}
    });
    $('readiness-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('save-readiness').disabled||!$('readiness-form').reportValidity())return;
      const context=config.getContext();let value;try{value=payload();}catch(error){message(error.message,true);return;}
      const body={expected_revision:bundle?.latest?.revision||0,expected_opportunity_version:context.opportunity.version,expected_enquiry_version:context.record.version,
        proposal_id:Number($('readiness-proposal').value),owner:$('readiness-owner').value.trim(),readiness:value};
      config.setSaving(true);message('Saving proposal-bound readiness. No signature, payment or delivery action is requested.');
      try {
        const draft=await config.request('/api/proposal-drafts/'+body.proposal_id);
        if(draft.draft?.opportunity_id!==context.opportunity.id)throw new Error('Draft identity could not be checked.');
        body.proposal_sha256=draft.draft.body_sha256;
        const result=await config.request('/api/opportunities/'+context.opportunity.id+'/readiness',body);
        if(result.saved!==true||result.readiness?.opportunity_id!==context.opportunity.id)throw new Error('Readiness save could not be confirmed.');
        await config.refresh();message('Readiness revision saved locally. Agreement, payment and intake remain unverified.');
      } catch(error) {
        if(!error.status||error.status===409||error.status>=500){needsReload=true;message('Readiness save could not be confirmed, or inputs changed. Reload saved readiness before another save. Your fields are preserved.',true);}else message(error.message,true);
      } finally {config.setSaving(false);sync();}
    });
    $('check-readiness').addEventListener('click',async()=>{
      if($('check-readiness').disabled)return;const context=config.getContext();
      const body={expected_revision:bundle.latest.revision,owner:$('readiness-owner').value.trim(),check_key:crypto.randomUUID()};
      config.setSaving(true);message('Checking the saved readiness record. No live evidence source is connected.');
      try {
        const result=await config.request('/api/opportunities/'+context.opportunity.id+'/readiness-check',body);
        if(result.saved!==true||!result.check)throw new Error('Readiness check could not be confirmed.');
        await config.refresh();message('Evidence check recorded. Live delivery remains blocked; no payment or agreement was verified.');
      } catch(error){needsReload=true;message('Check outcome could not be confirmed. Reload saved readiness before explicitly checking again. No automatic retry occurs.',true);}
      finally {config.setSaving(false);sync();}
    });
    return {render,sync};
  };
})();
