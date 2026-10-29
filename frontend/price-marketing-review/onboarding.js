(function () {
  'use strict';
  window.PriceOnboarding = function (config) {
    const $=id=>document.getElementById(id);
    const fields=[['project_title','Internal project title'],['client_owner','Client owner to confirm'],['agency_owner','Agency owner'],['acceptance_reviewer','Client acceptance reviewer to confirm'],['training_plan','Training: recipient, topics, format and required evidence'],['support_plan','Support scope, exclusions, route and hours — proposed until agreed'],['maintenance_plan','Maintenance, backups, retention and review responsibilities'],['offboarding_plan','Ownership, export, cancellation and access removal'],['change_control','Revision allowance and change-request approval process'],['release_rollback_plan','Release approval, rollback, pause and manual fallback'],['open_items','Open dependencies / questions'],['client_acceptance_ref','Client acceptance reference — unverified'],['training_record_ref','Training record reference — unverified'],['support_agreement_ref','Support agreement reference — unverified'],['release_authorization_ref','Release authorization reference — unverified']];
    let bundle=null,editingBasis=null,editingScope=null,editingCatalog=null,editingId=null,needsReload=false,dirty=false;
    const fieldLabels=Object.fromEntries(fields);
    function missingLabel(key){const match=/^deliverable-(\d+)\.(.+)$/.exec(key);return match?'Deliverable '+match[1]+': '+({owner:'responsible owner',proposed_due_date:'proposed due date',client_dependency:'client input / dependency'}[match[2]]||match[2]):fieldLabels[key]||key;}
    function node(tag,text){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;}
    function input(parent,id,label,value='',type='textarea',choices=null){
      const caption=node('label',label);caption.className='field-label';caption.htmlFor=id;
      const el=node(choices?'select':type==='textarea'?'textarea':'input');el.id=id;
      if(choices)for(const [key,title] of choices){const option=node('option',title);option.value=key;el.append(option);}
      else if(type==='textarea'){el.rows=2;el.maxLength=1000;}else {el.type=type;el.maxLength=240;}
      el.value=value;parent.append(caption,el);return el;
    }
    fields.forEach(([key,label])=>input($('project-planning-fields'),'project-'+key,label));
    $('project-open_items').maxLength=1500;
    function notice(text,error=false){$('project-notice').textContent=text;$('project-notice').hidden=!text;$('project-notice').dataset.tone=error?'error':'ok';config.notice(text,error);}
    function sync(){
      const c=config.getContext(),blocked=!c.opportunity||c.busy||c.requireReload||needsReload;
      $('project-fields').disabled=blocked||!editingBasis;
      const changedBasis=editingBasis&&bundle?.basis&&['readiness_id','readiness_sha256','proposal_id','proposal_sha256'].some(key=>editingBasis[key]!==bundle.basis[key]);
      $('save-project').disabled=blocked||!editingBasis||editingBasis.stale||bundle?.basis?.stale||changedBasis;
      $('load-project-template').disabled=blocked||!bundle?.basis||bundle.basis.stale;
      $('use-saved-project').disabled=blocked||!bundle?.latest;
      $('reload-project').disabled=!c.opportunity||c.busy;
      $('project-snapshots').disabled=c.busy||!bundle?.history.length;
      $('project-unsaved').textContent=dirty?'Unsaved editing fields. Reload preserves them.':'';
    }
    function fill(plan,scope,basis,catalog){
      editingBasis={...basis};editingScope=scope;editingCatalog=catalog;
      fields.forEach(([key])=>{$('project-'+key).value=plan[key];});
      $('project-scope').replaceChildren();
      for(const [label,key] of [['Deliverables','deliverables'],['Acceptance','acceptance'],['Exclusions','exclusions'],['Client inputs','client_inputs']]){
        $('project-scope').append(node('strong',label));const list=node('ol');(scope[key]||[]).forEach(value=>list.append(node('li',value)));$('project-scope').append(list);
      }
      $('project-responsibilities').replaceChildren(...plan.deliverables.map((row,i)=>{
        const group=node('div');group.className='project-row';group.append(node('strong','Deliverable '+row.scope_index+': '+scope.deliverables[i]));
        input(group,'project-deliverable-'+i+'-owner','Responsible owner',row.owner,'text');
        input(group,'project-deliverable-'+i+'-date','Proposed due date · America/New_York (not a client commitment)',row.proposed_due_date,'date');
        input(group,'project-deliverable-'+i+'-dependency','Client input / dependency and proposed due date',row.client_dependency);
        return group;
      }));
      $('project-checks').replaceChildren(...plan.checks.map((row,i)=>{
        const group=node('div');group.className='project-row';group.dataset.case=row.case_id;
        group.append(node('strong',catalog[row.case_id]));
        input(group,'project-check-'+i+'-owner','Test owner',row.owner,'text');
        input(group,'project-check-'+i+'-mode','Evidence basis',row.evidence_mode,'select',[['UNTESTED','Not tested'],['SIMULATED_FIXTURE','Simulated fixture'],['OPERATOR_RECORDED_UNVERIFIED','Operator report · unverified']]);
        input(group,'project-check-'+i+'-result','Reported result',row.result,'select',[['NOT_RUN','Not run'],['PASS_REPORTED','Pass reported · not client acceptance'],['FAIL_REPORTED','Fail reported'],['BLOCKED','Blocked']]);
        input(group,'project-check-'+i+'-actual','Actual result and limits (required when reported)',row.actual_result);
        input(group,'project-check-'+i+'-reference','Evidence reference · no credentials',row.evidence_reference);
        return group;
      }));
      $('project-editing-basis').textContent='Editing draft '+basis.proposal_id+' / readiness '+(basis.readiness_revision||basis.readiness_id)+' · proposal hash '+basis.proposal_sha256+'. Saved scope is read only. Change scope in sales preparation first.';
      dirty=false;sync();
    }
    function savedBasis(row){return {...row};}
    function render(data,keepDraft=false){
      const c=config.getContext(),preserve=keepDraft&&editingId===c.opportunity?.id&&editingBasis;
      editingId=c.opportunity?.id||null;bundle=data.delivery_project||null;needsReload=false;
      $('project-card').hidden=!c.opportunity||!bundle?.basis;
      const row=bundle?.latest;
      const qa=bundle?.latest_website_qa;
      $('project-website-qa-summary').textContent=qa?'Run '+qa.report.run_key+' · SIMULATED_FIXTURE · '+qa.report.checks.filter(check=>check.result==='PASS_REPORTED').length+' of '+qa.report.checks.length+' local checks reported pass'+(qa.stale?' · STALE — project or artifact changed/unavailable.':' · Artifact bytes match at this read. Scope fit and client acceptance remain unverified.'):'No generated-site QA saved. Inspect/run an explicitly selected fictional artifact with tools/price_marketing_website_qa.py.';
      $('project-website-qa-report').value=qa?JSON.stringify(qa,null,2):'';
      const ai=bundle?.latest_ai_delivery;
      $('project-ai-delivery-summary').textContent=ai?'Run '+ai.report.run_key+' · SIMULATED_FIXTURE · '+ai.report.checks.filter(check=>check.result==='PASS_REPORTED').length+' of '+ai.report.checks.length+' fictional exercises reported pass'+(ai.stale?' · STALE — project or configuration evidence changed.':' · Exact configuration saved; scope association remains operator-selected and unverified.')+' Training and client acceptance remain unverified.':'No AI rehearsal saved. Inspect/run an existing draft AI deliverable with tools/price_marketing_ai_delivery.py. Opening this panel runs nothing.';
      $('project-ai-handover').replaceChildren(...(ai?.report.handover.steps||[]).map(text=>node('li',text)));
      $('project-ai-delivery-report').value=ai?JSON.stringify(ai,null,2):'';
      $('project-summary').textContent=row?'Project '+row.project_id+' · revision '+row.revision+' · DRAFT / DELIVERY BLOCKED'+(row.stale?' · STALE — source, scope or readiness changed.':''):'No delivery project saved. Prepare a draft from the saved scope; missing live start gates remain blocked.';
      const blockers=[...(row?.live_blockers||['Agreement, payment, intake, rights/access and delivery authorization remain unverified.']),...(row?.missing_plan_fields||[]).map(key=>'Planning detail to complete: '+missingLabel(key))];
      if(row?.pending_checks.length)blockers.push(row.pending_checks.length+' test cases need a current reported pass. Reported passes still require source review and actual client acceptance.');
      $('project-blockers').replaceChildren(...blockers.map(text=>node('li',text)));
      const selection=$('project-snapshots').value;
      $('project-snapshots').replaceChildren(...(bundle?.history||[]).map(record=>{const option=node('option','Revision '+record.revision+' · readiness '+record.readiness_id+' · '+record.owner);option.value=record.id;return option;}));
      if(preserve&&selection)$('project-snapshots').value=selection;
      if(!preserve){
        $('project-owner').value=row?.owner||c.opportunity?.owner||'';
        if(row)fill(row.plan,row.scope,savedBasis(row),row.case_catalog);
        else if(bundle?.basis)fill(bundle.template,bundle.scope,bundle.basis,bundle.case_catalog);
        else editingBasis=null;
        $('project-notice').hidden=true;$('project-snapshot-text').value='';
      }
      sync();
    }
    function payload(){
      const plan=Object.fromEntries(fields.map(([key])=>[key,$('project-'+key).value.trim()]));
      plan.deliverables=editingScope.deliverables.map((_,i)=>({scope_index:i+1,owner:$('project-deliverable-'+i+'-owner').value.trim(),proposed_due_date:$('project-deliverable-'+i+'-date').value,client_dependency:$('project-deliverable-'+i+'-dependency').value.trim()}));
      plan.checks=Object.keys(editingCatalog).map((key,i)=>({case_id:key,owner:$('project-check-'+i+'-owner').value.trim(),evidence_mode:$('project-check-'+i+'-mode').value,result:$('project-check-'+i+'-result').value,actual_result:$('project-check-'+i+'-actual').value.trim(),evidence_reference:$('project-check-'+i+'-reference').value.trim()}));
      return plan;
    }
    for(const name of ['input','change'])$('project-form').addEventListener(name,()=>{dirty=true;sync();});
    $('load-project-template').addEventListener('click',()=>{
      fill(bundle.template,bundle.scope,bundle.basis,bundle.case_catalog);
      dirty=true;sync();notice('Current scope template loaded for editing. Previous saved project revisions remain in history. No work was started.');
    });
    $('use-saved-project').addEventListener('click',()=>{const row=bundle.latest;fill(row.plan,row.scope,savedBasis(row),row.case_catalog);notice('Latest saved project fields loaded. References remain unverified.');});
    $('reload-project').addEventListener('click',async()=>{try{await config.reload();notice('Saved project and current basis reloaded. Editing fields are preserved; compare them before replacing or saving.');}catch(error){notice(error.message,true);}});
    $('project-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('save-project').disabled||!$('project-form').reportValidity())return;
      const c=config.getContext(),body={expected_revision:bundle?.latest?.revision||0,expected_opportunity_version:c.opportunity.version,expected_enquiry_version:c.record.version,
        readiness_id:editingBasis.readiness_id,readiness_sha256:editingBasis.readiness_sha256,proposal_id:editingBasis.proposal_id,proposal_sha256:editingBasis.proposal_sha256,
        owner:$('project-owner').value.trim(),plan:payload()};
      config.setSaving(true);notice('Saving draft delivery preparation only.');
      try{
        const result=await config.request('/api/opportunities/'+c.opportunity.id+'/project',body);
        if(result.saved!==true||result.project?.opportunity_id!==c.opportunity.id)throw new Error('Project save could not be confirmed.');
        await config.refresh();notice('Draft project revision saved. Delivery and publication remain blocked.');
      }catch(error){
        if(!error.status||error.status===409||error.status>=500){needsReload=true;notice('Project save could not be confirmed, or the source changed. Reload saved project before another save. Editing fields are preserved; no automatic retry.',true);}else notice(error.message,true);
      }finally{config.setSaving(false);sync();}
    });
    $('view-project-snapshot').addEventListener('click',async()=>{
      if(!$('project-snapshots').value||config.getContext().busy)return;
      config.setSaving(true);
      try{
        const response=await config.request('/api/project-revisions/'+$('project-snapshots').value),row=response.revision;
        if(row?.opportunity_id!==config.getContext().opportunity?.id)throw new Error('Project snapshot identity mismatch.');
        $('project-snapshot-text').value=JSON.stringify(row,null,2);notice('Read-only historical snapshot loaded. No editing fields changed.');
      }catch(error){notice(error.message,true);}finally{config.setSaving(false);}
    });
    return {render,sync};
  };
})();
