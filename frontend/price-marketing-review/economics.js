(() => {
  'use strict';
  window.PriceEconomics = function(config) {
    const $=id=>document.getElementById(id), node=(tag,text)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;};
    const money=cents=>new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(cents/100), hours=minutes=>Number((minutes/60).toFixed(2)).toString();
    let bundle=null,catalog=null,editingBasis=null,editingId=null,dirty=false,needsReload=false,snapshotTicket=0;
    const costs=[['hourly_cost_cents','Internal labor cost per hour · USD'],['direct_tools_cents','Tool / provider allowance · USD'],['contractor_cents','Direct contractor allowance · USD'],['fixed_fees_cents','Fixed processing fee assumption · USD']];
    const prices=[['processing_fee_bp','Processing fee assumption · %'],['target_margin_bp','Target contribution margin · %'],['review_price_cents','Optional internal price scenario · USD (blank uses target)']];
    function input(parent,key,label,value='',step='0.01'){
      const group=node('div'),caption=node('label',label),el=node('input');caption.className='field-label';caption.htmlFor='economics-'+key;el.id=caption.htmlFor;el.type='number';el.min='0';el.step=step;el.value=value;el.required=key!=='review_price_cents';group.append(caption,el);parent.append(group);return el;
    }
    function message(text,error=false){$('economics-notice').textContent=text;$('economics-notice').hidden=!text;$('economics-notice').dataset.tone=error?'error':'ok';config.notice(text,error);}
    function basisChanged(){return !editingBasis||!bundle?.basis||editingBasis.catalog_sha256!==bundle.catalog_sha256||['opportunity_version','enquiry_version','discovery_revision','discovery_sha256'].some(key=>editingBasis[key]!==bundle.basis[key]);}
    function sync(){
      const c=config.getContext(),blocked=!c.opportunity||c.busy||c.requireReload||needsReload;
      $('economics-fields').disabled=blocked||!editingBasis||basisChanged()||editingBasis?.stale||bundle?.basis?.stale;$('save-economics').disabled=blocked||basisChanged()||editingBasis?.stale||bundle?.basis?.stale;
      $('reset-economics').disabled=blocked||!bundle?.basis||bundle.basis.stale;$('reload-economics').disabled=!c.opportunity||c.busy;$('use-saved-economics').disabled=blocked||!bundle?.latest;
      $('economics-snapshots').disabled=c.busy||!bundle?.history.length;$('view-economics-snapshot').disabled=c.busy||!bundle?.history.length;
      $('economics-unsaved').textContent=dirty?'Unsaved inputs. Results below belong to the saved revision, not these edits.':'';
    }
    function defaults(id){const offer=catalog.offers[id],d=catalog.defaults;return {offer_id:id,task_minutes:Object.fromEntries(offer.tasks.map(task=>[task.id,task.minutes])),hourly_cost_cents:d.hourly_cost_cents,direct_tools_cents:offer.direct_tools_cents,client_pays_tools:false,contractor_cents:0,fixed_fees_cents:0,processing_fee_bp:0,target_margin_bp:d.target_margin_bp,review_price_cents:null,monthly_capacity_minutes:d.monthly_capacity_minutes,reserve_bp:d.reserve_bp,planned_mix:Object.fromEntries(Object.keys(catalog.offers).map(key=>[key,key===id?1:0]))};}
    function scope(offer){
      const container=$('economics-offer-scope');container.replaceChildren(node('strong',offer.name+' · '+(offer.billing==='PER_MONTH'?'optional monthly care':'one-time scope')));
      const details=node('details');details.append(node('summary','Proposed scope, inputs and limits'));
      for(const [label,key] of [['Included for review','inclusions'],['Excluded','exclusions'],['Client inputs','client_inputs'],['Acceptance to agree','acceptance'],['Support limits to agree','support_boundaries']]){details.append(node('strong',label));const list=node('ul');(offer[key]||[]).forEach(text=>list.append(node('li',text)));details.append(list);}
      details.append(node('p','Fit with the saved client scope requires owner review. Selecting an option approves no additional deliverables.'));container.append(details);
    }
    function fill(assumptions,basis,originalCatalog=bundle.catalog){
      catalog=originalCatalog;editingBasis={...basis,catalog_sha256:basis.catalog_sha256||bundle.catalog_sha256};
      const kind=basis.service_kind||basis.discovery?.service_kind||bundle.basis?.service_kind,choices=new Map(Object.entries(catalog.offers).filter(([,offer])=>!kind||kind==='WEBSITE_AND_AI'||kind===offer.service_kind));
      if(catalog.offers[assumptions.offer_id])choices.set(assumptions.offer_id,catalog.offers[assumptions.offer_id]);
      $('economics-offer').replaceChildren(...Array.from(choices,([key,offer])=>{const el=node('option',offer.name);el.value=key;return el;}));
      if(!catalog.offers[assumptions.offer_id]){editingBasis.stale=true;$('economics-offer-scope').replaceChildren(node('p','Historical option no longer exists. View its immutable snapshot.'));sync();return;}
      $('economics-offer').value=assumptions.offer_id;const offer=catalog.offers[assumptions.offer_id];scope(offer);
      for(const id of ['economics-tasks','economics-cost-inputs','economics-price-inputs','economics-capacity-inputs','economics-mix-inputs'])$(id).replaceChildren();
      offer.tasks.forEach(task=>input($('economics-tasks'),'task-'+task.id,task.label+' · estimated hours',hours(assumptions.task_minutes[task.id]),'0.25'));
      costs.forEach(([key,label])=>input($('economics-cost-inputs'),key,label,(assumptions[key]/100).toFixed(2)));prices.forEach(([key,label])=>input($('economics-price-inputs'),key,label,assumptions[key]===null?'':(assumptions[key]/100).toFixed(2)));
      input($('economics-capacity-inputs'),'monthly_capacity_minutes','Available delivery hours in the selected month',hours(assumptions.monthly_capacity_minutes),'0.25');input($('economics-capacity-inputs'),'reserve_bp','Reserve for delivery uncertainty · %',(assumptions.reserve_bp/100).toFixed(2));
      Object.entries(catalog.offers).forEach(([key,item])=>input($('economics-mix-inputs'),'mix-'+key,item.name+' · hypothetical '+(item.billing==='PER_MONTH'?'care clients':'new projects'),assumptions.planned_mix[key]??0,'1'));
      $('economics-client-tools').checked=assumptions.client_pays_tools;$('economics-editing-basis').textContent='Editing discovery revision '+basis.discovery_revision+' · scope '+basis.discovery_sha256+'. Estimates do not change saved deliverables or quoted amounts.';dirty=false;sync();
    }
    function result(row){
      const container=$('economics-result');container.replaceChildren();
      if(!row){container.append(node('p','No estimate saved. Review effort, tools and capacity before calculating.'));$('economics-warnings').replaceChildren();return;}
      const value=row.result,savedOffer=row.catalog.offers[row.assumptions.offer_id];container.append(node('strong','Saved revision '+row.revision+' · INTERNAL ESTIMATE / NOT QUOTED'+(row.stale?' · STALE':'')),node('p','Saved result: '+savedOffer.name+' · '+(savedOffer.billing==='PER_MONTH'?'per month':'one-time scope')+' · discovery revision '+row.discovery_revision+'. This label belongs to the saved calculation.'));const grid=node('dl');grid.className='economics-metrics';
      for(const [label,text] of [['Estimated delivery effort',hours(value.delivery_minutes)+' hours'],['Estimated direct cost',money(value.direct_cost_cents)],['Modeled price at target',money(value.modeled_target_price_cents)],['Price used for this scenario',money(value.calculation_price_cents)],['Estimated processing fees',money(value.processing_fees_cents)],['Estimated contribution',money(value.contribution_cents)],['Estimated contribution margin',(value.margin_bp/100).toFixed(2)+'%'],['Hypothetical monthly headroom',hours(value.capacity.remaining_minutes)+' hours'+(value.capacity.over_capacity?' · OVER CAPACITY':'')]]){const group=node('div');group.append(node('dt',label),node('dd',text));grid.append(group);}
      container.append(grid,node('p','Hours, costs, prices and volumes are assumptions. General overhead and taxes are excluded. No customer rate, demand, profit or available capacity is verified.'));$('economics-warnings').replaceChildren(...(value.warnings||[]).map(text=>node('li',text)));
    }
    function firstOffer(){const kind=bundle.basis.service_kind;return Object.keys(catalog.offers).find(id=>kind==='WEBSITE_AND_AI'||catalog.offers[id].service_kind===kind);}
    function render(data,keepDraft=false){
      const c=config.getContext(),preserve=keepDraft&&editingId===c.opportunity?.id&&editingBasis;editingId=c.opportunity?.id||null;bundle=data.offer_economics||null;needsReload=false;$('economics-card').hidden=!c.opportunity||!bundle;
      if(!bundle){editingBasis=null;sync();return;}
      $('economics-summary').textContent=bundle.basis?'Bound to saved discovery revision '+bundle.basis.discovery_revision+'. '+(bundle.basis.stale?'Source changed. Save a current discovery revision before estimating.':'Scope fit and every price require owner review.'):'Save a discovery revision before preparing a scope-bound estimate.';
      const chosen=$('economics-snapshots').value;$('economics-snapshots').replaceChildren(...bundle.history.map(row=>{const el=node('option','Revision '+row.revision+' · '+row.owner);el.value=row.revision;return el;}));if(preserve&&chosen)$('economics-snapshots').value=chosen;result(bundle.latest);
      if(!preserve){catalog=bundle.catalog;$('economics-owner').value=bundle.latest?.owner||c.opportunity.owner||'';if(bundle.latest)fill(bundle.latest.assumptions,{...bundle.latest,enquiry_version:bundle.latest.source_enquiry_version},bundle.latest.catalog);else if(bundle.basis)fill(defaults(firstOffer()),bundle.basis);else editingBasis=null;$('economics-notice').hidden=true;$('economics-snapshot-text').value='';}else dirty=true;sync();
    }
    function decimal(key,label){const raw=$('economics-'+key).value.trim();if(!/^\d{1,7}(?:\.\d{1,2})?$/.test(raw))throw new Error(label+' needs a nonnegative amount with at most two decimal places.');const [whole,fraction='']=raw.split('.');return Number(whole)*100+Number(fraction.padEnd(2,'0'));}
    function minuteInput(key,label){const hundredths=decimal(key,label);if(hundredths*60%100)throw new Error(label+' must resolve to whole minutes.');return hundredths*60/100;}
    function payload(){
      const id=$('economics-offer').value,offer=catalog.offers[id],value={offer_id:id,task_minutes:Object.fromEntries(offer.tasks.map(task=>[task.id,minuteInput('task-'+task.id,task.label)])),client_pays_tools:$('economics-client-tools').checked,monthly_capacity_minutes:minuteInput('monthly_capacity_minutes','Delivery hours'),reserve_bp:decimal('reserve_bp','Reserve'),planned_mix:{}};
      costs.forEach(([key,label])=>{value[key]=decimal(key,label);});prices.forEach(([key,label])=>{value[key]=key==='review_price_cents'&&!$('economics-'+key).value.trim()?null:decimal(key,label);});for(const key of Object.keys(catalog.offers)){const raw=$('economics-mix-'+key).value;if(!/^\d{1,3}$/.test(raw))throw new Error('Hypothetical counts need nonnegative whole numbers.');value.planned_mix[key]=Number(raw);}return value;
    }
    for(const type of ['input','change'])$('economics-form').addEventListener(type,event=>{if(event.target.id==='economics-offer'&&type==='change')return;dirty=true;sync();});
    $('economics-offer').addEventListener('change',()=>{fill(defaults($('economics-offer').value),{...bundle.basis,catalog_sha256:bundle.catalog_sha256});dirty=true;sync();});
    $('reset-economics').addEventListener('click',()=>{const selectedId=$('economics-offer').value;catalog=bundle.catalog;const selectedOffer=catalog.offers[selectedId],kind=bundle.basis.service_kind;const id=selectedOffer&&(kind==='WEBSITE_AND_AI'||kind===selectedOffer.service_kind)?selectedId:firstOffer();fill(defaults(id),{...bundle.basis,catalog_sha256:bundle.catalog_sha256});dirty=true;sync();message('Current option defaults loaded. Earlier estimates remain in history; nothing was quoted.');});
    $('use-saved-economics').addEventListener('click',()=>{const row=bundle.latest;fill(row.assumptions,{...row,enquiry_version:row.source_enquiry_version},row.catalog);message('Original saved inputs and option definitions loaded. Stale estimates stay read only until current defaults are explicitly loaded.');});
    $('reload-economics').addEventListener('click',async()=>{try{await config.reload();message('Saved estimate history reloaded. Unsaved inputs are preserved; compare the saved result before another save.');}catch(error){message(error.message,true);}});
    $('economics-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('save-economics').disabled||!$('economics-form').reportValidity())return;let assumptions;try{assumptions=payload();}catch(error){message(error.message,true);return;}
      const c=config.getContext(),id=c.opportunity.id,body={expected_revision:bundle.latest?.revision||0,expected_opportunity_version:editingBasis.opportunity_version,expected_enquiry_version:editingBasis.enquiry_version,expected_discovery_revision:editingBasis.discovery_revision,expected_catalog_sha256:editingBasis.catalog_sha256,owner:$('economics-owner').value.trim(),assumptions};config.setSaving(true);message('Calculating and saving internal assumptions. No quote or billing setting changes.');
      try{const saved=await config.request('/api/opportunities/'+id+'/economics',body);if(saved.saved!==true||saved.estimate?.opportunity_id!==id)throw new Error('Estimate save could not be confirmed.');await config.refresh();message('Internal estimate saved. Prices, scope fit and capacity remain unapproved.');}
      catch(error){if(!error.status||error.status===409||error.status>=500){needsReload=true;message('Estimate save could not be confirmed, or its scope changed. Reload saved estimates before another save. Your inputs are preserved; no automatic retry occurs.',true);}else message(error.message,true);}finally{config.setSaving(false);sync();}
    });
    $('view-economics-snapshot').addEventListener('click',async()=>{const c=config.getContext(),id=c.opportunity?.id,revision=$('economics-snapshots').value,ticket=++snapshotTicket;if(!id||!revision)return;try{const saved=await config.request('/api/opportunities/'+id+'/economics/'+revision);if(ticket!==snapshotTicket||config.getContext().opportunity?.id!==id)return;$('economics-snapshot-text').value=JSON.stringify(saved.estimate,null,2);}catch(error){message(error.message,true);}});
    return {render,sync};
  };
})();
