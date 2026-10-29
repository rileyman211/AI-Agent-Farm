(() => {
  'use strict';
  window.PriceQualification=function(config){
    const $=id=>document.getElementById(id),node=(tag,text)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;};
    const signals=[['website_need','A website entry point or improvement is needed'],['repeatable_task','A recurring task is suitable for bounded assistance'],['source_access','Access to the named enquiry source is permitted'],['destination_access','Access to the named review destination is permitted'],['provider_permission','The proposed model/provider is permitted'],['data_permission','The proposed data use is permitted'],['scope_fits','The work fits the starting scope'],['commercial_interest','The buyer has expressed interest in discussing this work']];
    const details=[['decision_contact','Decision contact / role to confirm'],['source_system','Reported enquiry source'],['destination_system','Reported review destination'],['provider','Proposed provider / model, if AI is relevant'],['review_owner','Reported review owner'],['manual_fallback','Reported manual fallback'],['open_questions','Open questions and references · no credentials']];
    const restrictions=[['AUTONOMOUS_QUOTES_BOOKINGS','Independent quotes or booking promises'],['PAYMENT_HANDLING','Payment handling'],['BULK_OUTREACH','Bulk outreach'],['SENSITIVE_DECISIONS','Medical or financial decisions'],['UNBOUNDED_SCOPE','Unbounded work or support']];
    const modes=[['UNKNOWN','Unknown / unavailable'],['OPERATOR_RECORDED_UNVERIFIED','Operator-recorded · unverified'],['SIMULATED_FIXTURE','Simulated fixture · fictional data']];
    const routes={NEEDS_DISCOVERY:'Needs more discovery',WEBSITE_ONLY:'Website only',AI_CANDIDATE:'AI candidate · unverified',WEBSITE_AND_AI_CANDIDATE:'Website and AI candidate · unverified',NOT_A_FIT:'Not a fit · owner opinion',PAUSED:'Paused by owner'};
    let bundle=null,editingBasis=null,editingId=null,needsReload=false,dirty=false,ticket=0;
    function field(parent,key,label,type='text',choices=null){
      const group=node('div'),caption=node('label',label),el=node(choices?'select':type==='textarea'?'textarea':'input');caption.className='field-label';caption.htmlFor='qualification-'+key;el.id=caption.htmlFor;
      if(choices)choices.forEach(([value,text])=>{const option=node('option',text);option.value=value;el.append(option);});else if(type==='textarea'){el.rows=3;el.maxLength=1500;}else{el.type=type;el.maxLength=240;if(type==='number'){el.min='0';el.step='1';}}
      group.append(caption,el);parent.append(group);return el;
    }
    signals.forEach(([key,label])=>field($('qualification-signals'),'signal-'+key,label,'select',[['UNKNOWN','Unknown'],['REPORTED_YES','Yes · operator reported'],['REPORTED_NO','No · operator reported']]));
    details.forEach(([key,label])=>field($('qualification-details'),'detail-'+key,label,['manual_fallback','open_questions'].includes(key)?'textarea':'text'));
    field($('qualification-counts'),'page_count','Reported page count · blank if unknown','number');field($('qualification-counts'),'integration_count','Reported number of connected systems · blank if unknown','number');
    field($('qualification-baseline-mode'),'baseline_mode','Baseline evidence basis','select',modes);
    for(const [key,label,type] of [['start_date','Period start · New York','date'],['end_date','Period end · New York','date'],['enquiry_count','Reported enquiry count','number'],['median_human_response_minutes','Reported median human response · whole minutes','number'],['unowned_count','Reported enquiries without an owner','number'],['reference','Baseline reference and measurement limits','textarea']])field($('qualification-baseline-fields'),'baseline_'+key,label,type);
    restrictions.forEach(([key,title])=>{const label=node('label'),checkbox=node('input');label.className='checkbox';checkbox.type='checkbox';checkbox.id='qualification-restricted-'+key;label.append(checkbox,node('span',title));$('qualification-restrictions').append(label);});
    function blank(){return {decision:'NEEDS_DISCOVERY',signals:Object.fromEntries(signals.map(([key])=>[key,'UNKNOWN'])),details:Object.fromEntries(details.map(([key])=>[key,''])),integration_count:null,page_count:null,restricted_actions:[],baseline:{mode:'UNKNOWN',start_date:'',end_date:'',enquiry_count:null,median_human_response_minutes:null,unowned_count:null,reference:''},proof_ids:[]};}
    function message(text,error=false){$('qualification-notice').textContent=text;$('qualification-notice').hidden=!text;$('qualification-notice').dataset.tone=error?'error':'ok';config.notice(text,error);}
    function changedBasis(){return !editingBasis||!bundle?.basis||editingBasis.proof_sha256!==bundle.proof_sha256||['opportunity_version','enquiry_version','discovery_revision','discovery_sha256'].some(key=>editingBasis[key]!==bundle.basis[key]);}
    function sync(){
      const c=config.getContext(),blocked=!c.opportunity||c.busy||c.requireReload||needsReload,stale=changedBasis()||editingBasis?.stale||bundle?.basis?.stale;
      $('qualification-fields').disabled=blocked||stale;$('save-qualification').disabled=blocked||stale;
      $('reload-qualification').disabled=!c.opportunity||c.busy;$('reset-qualification').disabled=blocked||!bundle?.basis||bundle.basis.stale;$('use-saved-qualification').disabled=blocked||!bundle?.latest;
      $('qualification-snapshots').disabled=c.busy||!bundle?.history.length;$('view-qualification-snapshot').disabled=c.busy||!bundle?.history.length;
      $('qualification-unsaved').textContent=dirty?'Unsaved assessment fields. The outcome and brief below belong to the saved revision.':'';
    }
    function baselineMode(){const unknown=$('qualification-baseline_mode').value==='UNKNOWN';$('qualification-baseline-fields').querySelectorAll('input,textarea').forEach(el=>{el.disabled=unknown;});}
    function proofChoices(value,savedProofs=null){
      const current=new Map(bundle.proofs.map(proof=>[proof.id,proof])),choices=new Map(current);(savedProofs||[]).forEach(proof=>choices.set(proof.id,proof));
      $('qualification-proofs').replaceChildren(...Array.from(choices.values(),proof=>{
        const row=node('div'),label=node('label'),checkbox=node('input');row.className='qualification-proof';label.className='checkbox';checkbox.type='checkbox';checkbox.id='qualification-proof-'+proof.id;checkbox.dataset.proof=proof.id;checkbox.checked=value.proof_ids.includes(proof.id);checkbox.disabled=current.get(proof.id)?.status!=='AVAILABLE_LOCAL_RECORD';
        label.append(checkbox,node('span',proof.title+' · '+(proof.status==='AVAILABLE_LOCAL_RECORD'?'recorded local evidence':'unavailable')));row.append(label,node('p',proof.establishes),node('p',Array.isArray(proof.limits)?proof.limits.join(' '):proof.limits),node('small',(savedProofs?.some(item=>item.id===proof.id)?'Original saved reference: ':'Current local reference: ')+proof.path+' · '+(proof.sha256||'No readable source')));if(savedProofs?.some(item=>item.id===proof.id)&&(current.get(proof.id)?.status!==proof.status||current.get(proof.id)?.sha256!==proof.sha256))row.append(node('p','Current local record '+(current.get(proof.id)?.status==='AVAILABLE_LOCAL_RECORD'?'changed':'unavailable')+'. Original saved reference retained; review current evidence before a new qualification or draft.'));return row;
      }));
    }
    function fill(value,basis,savedProofs=null){
      editingBasis={...basis,proof_sha256:basis.proof_sha256||bundle.proof_sha256};$('qualification-decision').value=value.decision;
      signals.forEach(([key])=>{$('qualification-signal-'+key).value=value.signals[key];});details.forEach(([key])=>{$('qualification-detail-'+key).value=value.details[key];});
      for(const key of ['page_count','integration_count'])$('qualification-'+key).value=value[key]??'';
      $('qualification-baseline_mode').value=value.baseline.mode;
      for(const key of ['start_date','end_date','enquiry_count','median_human_response_minutes','unowned_count','reference'])$('qualification-baseline_'+key).value=value.baseline[key]??'';
      restrictions.forEach(([key])=>{$('qualification-restricted-'+key).checked=value.restricted_actions.includes(key);});
      const operator=$('qualification-baseline_mode').querySelector('[value=OPERATOR_RECORDED_UNVERIFIED]');operator.disabled=config.getContext().record?.enquiry.data_kind==='SYNTHETIC';
      proofChoices(value,savedProofs);baselineMode();$('qualification-editing-basis').textContent='Editing discovery revision '+basis.discovery_revision+' · '+(basis.service_kind||basis.discovery?.service_kind||'saved service')+'. Source and local proof must still match before saving.';dirty=false;sync();
    }
    function result(row){
      $('qualification-result').replaceChildren();$('qualification-brief').value=row?.brief_text||'';
      $('qualification-gaps').replaceChildren(...(row?.result.gaps||[]).map(text=>node('li',text)));$('qualification-warnings').replaceChildren(...(row?.result.warnings||[]).map(text=>node('li',text)));
      if(!row){$('qualification-result').append(node('p','No assessment saved. Unknown details can remain unknown.'));return;}
      $('qualification-result').append(node('strong','Saved revision '+row.revision+' · '+row.result.status.replaceAll('_',' ')+(row.stale?' · STALE':'')),node('p','Saved route: '+routes[row.assessment.decision]+' · discovery revision '+row.discovery_revision+'. No buyer, account permission, scope, price or live result is independently verified.'));
    }
    function render(data,keepDraft=false){
      const c=config.getContext(),preserve=keepDraft&&editingId===c.opportunity?.id&&editingBasis;editingId=c.opportunity?.id||null;bundle=data.service_qualification||null;needsReload=false;$('qualification-card').hidden=!c.opportunity||!bundle;
      if(!bundle){editingBasis=null;sync();return;}
      $('qualification-summary').textContent=bundle.basis?'Saved discovery revision '+bundle.basis.discovery_revision+' · '+(bundle.basis.stale?'Source changed; update discovery before a new assessment.':'Reported fit and evidence gaps require owner review.'):'Save a discovery revision before qualifying this opportunity.';
      $('qualification-next-action').textContent='Existing opportunity next action: '+c.opportunity.next_action+' · '+c.opportunity.owner+' · due '+c.opportunity.next_action_due_date+'. Update that action in the opportunity form; this assessment creates no separate task.';
      const selected=$('qualification-snapshots').value;$('qualification-snapshots').replaceChildren(...bundle.history.map(row=>{const option=node('option','Revision '+row.revision+' · '+row.owner);option.value=row.revision;return option;}));if(preserve&&selected)$('qualification-snapshots').value=selected;
      result(bundle.latest);
      if(!preserve){$('qualification-owner').value=bundle.latest?.owner||c.opportunity.owner||'';if(bundle.latest)fill(bundle.latest.assessment,{...bundle.latest,enquiry_version:bundle.latest.source_enquiry_version},bundle.latest.proof_snapshots);else if(bundle.basis)fill(blank(),bundle.basis);else editingBasis=null;$('qualification-notice').hidden=true;$('qualification-snapshot-text').value='';}else dirty=true;sync();
    }
    function integer(id,label){const raw=$(id).value.trim();if(!raw)return null;if(!/^\d{1,7}$/.test(raw))throw new Error(label+' needs a nonnegative whole number or a blank unknown value.');return Number(raw);}
    function payload(){
      const value=blank();value.decision=$('qualification-decision').value;signals.forEach(([key])=>{value.signals[key]=$('qualification-signal-'+key).value;});details.forEach(([key])=>{value.details[key]=$('qualification-detail-'+key).value.trim();});
      for(const key of ['page_count','integration_count'])value[key]=integer('qualification-'+key,key);
      value.restricted_actions=restrictions.filter(([key])=>$('qualification-restricted-'+key).checked).map(([key])=>key);
      value.proof_ids=Array.from($('qualification-proofs').querySelectorAll('input[data-proof]:checked'),el=>el.dataset.proof);
      const mode=$('qualification-baseline_mode').value;if(mode!=='UNKNOWN'){value.baseline.mode=mode;for(const key of ['start_date','end_date','reference'])value.baseline[key]=$('qualification-baseline_'+key).value.trim();for(const key of ['enquiry_count','median_human_response_minutes','unowned_count'])value.baseline[key]=integer('qualification-baseline_'+key,key);}
      return value;
    }
    for(const type of ['input','change'])$('qualification-form').addEventListener(type,()=>{dirty=true;sync();});
    $('qualification-baseline_mode').addEventListener('change',baselineMode);
    $('reset-qualification').addEventListener('click',()=>{fill(blank(),{...bundle.basis,proof_sha256:bundle.proof_sha256});dirty=true;sync();message('A blank assessment is now bound to current scope and proof. Recheck the reported facts; earlier saved assessments remain in history.');});
    $('use-saved-qualification').addEventListener('click',()=>{const row=bundle.latest;fill(row.assessment,{...row,enquiry_version:row.source_enquiry_version},row.proof_snapshots);message('Original saved fields and proof references loaded. A stale assessment stays read only.');});
    $('reload-qualification').addEventListener('click',async()=>{try{await config.reload();message('Saved assessment loaded. Unsaved fields are preserved; inspect the saved outcome before another save.');}catch(error){message(error.message,true);}});
    $('qualification-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('save-qualification').disabled||!$('qualification-form').reportValidity())return;let assessment;try{assessment=payload();}catch(error){message(error.message,true);return;}
      const id=config.getContext().opportunity.id,body={expected_revision:bundle.latest?.revision||0,expected_opportunity_version:editingBasis.opportunity_version,expected_enquiry_version:editingBasis.enquiry_version,expected_discovery_revision:editingBasis.discovery_revision,expected_proof_sha256:editingBasis.proof_sha256,owner:$('qualification-owner').value.trim(),assessment};
      config.setSaving(true);message('Saving owner-recorded assessment and an internal brief. No message or commercial action is requested.');
      try{const saved=await config.request('/api/opportunities/'+id+'/qualification',body);if(saved.saved!==true||saved.qualification?.opportunity_id!==id)throw new Error('Assessment save could not be confirmed.');await config.refresh();message('Assessment saved locally. Buyer validation, permissions and any external use remain unverified.');}
      catch(error){if(!error.status||error.status===409||error.status>=500){needsReload=true;message('Assessment save could not be confirmed, or scope/proof changed. Reload saved assessment before another save. Your fields are preserved; no automatic retry occurs.',true);}else message(error.message,true);}finally{config.setSaving(false);sync();}
    });
    $('view-qualification-snapshot').addEventListener('click',async()=>{const id=config.getContext().opportunity?.id,revision=$('qualification-snapshots').value,current=++ticket;if(!id||!revision)return;try{const data=await config.request('/api/opportunities/'+id+'/qualification/'+revision);if(current!==ticket||config.getContext().opportunity?.id!==id)return;$('qualification-snapshot-text').value=JSON.stringify(data.qualification,null,2);}catch(error){message(error.message,true);}});
    return {render,sync};
  };
})();
