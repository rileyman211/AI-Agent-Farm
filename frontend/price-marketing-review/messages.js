(function () {
  'use strict';
  window.PriceMessages = function (config) {
    const $=id=>document.getElementById(id),node=(tag,text)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;};
    let bundle=null,editingBasis=null,editingId=null,needsReload=false,dirty=false,ticket=0;
    function message(text,error=false){$('messages-notice').textContent=text;$('messages-notice').hidden=!text;$('messages-notice').dataset.tone=error?'error':'ok';config.notice(text,error);}
    function changed(){return !editingBasis||editingBasis.binding_sha256!==bundle?.basis.binding_sha256;}
    function sync(){
      const c=config.getContext(),blocked=!c.opportunity||c.busy||c.requireReload||needsReload;
      $('messages-fields').disabled=blocked||changed()||!!bundle?.basis.holds.length;
      $('prepare-message').disabled=blocked||changed()||!!bundle?.basis.holds.length;
      $('reset-messages').disabled=blocked||!bundle||!!bundle.basis.holds.length;$('reload-messages').disabled=!c.opportunity||c.busy;
      const row=bundle?.latest,reviewBlocked=blocked||!row||row.review_status==='DISCARDED';
      $('message-review-fields').disabled=reviewBlocked;$('save-message-review').disabled=reviewBlocked||($('message-review-disposition').value==='REVIEWED_UNSENT'&&(row?.stale||row?.superseded));
      $('messages-snapshots').disabled=c.busy||!bundle?.history.length;$('view-message-snapshot').disabled=c.busy||!bundle?.history.length;
      $('messages-unsaved').textContent=dirty?'Unsaved choices. The subject and body below belong to the saved draft.':'';
    }
    function fill(options,basis){
      editingBasis={...basis};$('messages-kind').value=options?.kind||'ENQUIRY_REPLY';$('messages-proof').checked=options?.include_local_proof||false;
      const ids=options?.question_ids||['problem','owner','systems'];
      $('messages-questions').replaceChildren(...bundle.questions.map(question=>{const label=node('label'),el=node('input');label.className='checkbox';el.type='checkbox';el.id='message-question-'+question.id;el.dataset.question=question.id;el.checked=ids.includes(question.id);label.append(el,node('span',question.text));return label;}));
      $('messages-editing-basis').textContent='Editing discovery '+(basis.discovery_revision??'missing')+' · qualification '+(basis.qualification_revision??'missing')+'. Source, recipient and proof must still match. '+(changed()?'Earlier inputs are read only; start from current inputs after reviewing the changes.':'');dirty=false;sync();
    }
    function render(data,keepDraft=false){
      const c=config.getContext(),preserve=keepDraft&&editingId===c.opportunity?.id&&editingBasis;editingId=c.opportunity?.id||null;bundle=data.sales_messages||null;needsReload=false;$('messages-card').hidden=!c.opportunity||!bundle;
      if(!bundle){editingBasis=null;sync();return;}
      ticket+=1;const row=bundle.latest;
      $('messages-summary').textContent='Current saved scope: '+(bundle.basis.service_kind||'not recorded')+' · source recipient: '+bundle.basis.recipient+'. Intake permission is recorded information; it is not independently verified sending permission.';
      $('messages-holds').replaceChildren(...bundle.basis.holds.map(text=>node('li',text)));
      $('messages-result').textContent=row?'Saved draft '+row.revision+' · '+row.review_status.replaceAll('_',' ')+(row.stale?' · STALE':'')+' · DRAFT NOT SENT. No external use is authorized.':'No customer-message draft saved. Review current qualification and select the questions to ask.';
      $('messages-recipient').value=row?.recipient||'';$('messages-subject').value=row?.subject||'';$('messages-body').value=row?.body_text||'';
      $('message-review-history').replaceChildren(...(row?.reviews||[]).map(review=>{const item=node('li');item.append(node('strong',review.disposition.replaceAll('_',' ')+' · '+review.owner),node('p',review.note));return item;}));
      const selected=$('messages-snapshots').value;$('messages-snapshots').replaceChildren(...bundle.history.map(item=>{const el=node('option','Draft '+item.revision+' · '+item.owner);el.value=item.revision;return el;}));if(preserve&&selected)$('messages-snapshots').value=selected;
      if(!preserve){$('messages-owner').value=row?.owner||c.opportunity.owner||'';$('message-review-owner').value=c.opportunity.owner||'';$('message-review-note').value='';$('message-review-disposition').value='REVISE_REQUIRED';fill(row?.options,row?.basis||bundle.basis);$('messages-notice').hidden=true;$('messages-snapshot-text').value='';}else dirty=true;sync();
    }
    async function save(path,body,success){
      const id=config.getContext().opportunity.id;config.setSaving(true);message('Saving locally. No customer communication is requested.');
      try{const data=await config.request('/api/opportunities/'+id+'/'+path,body);if(data.saved!==true||data.message?.opportunity_id!==id||data.messages_sent!==0)throw new Error('Message save could not be confirmed.');await config.refresh();message(success);}
      catch(error){if(!error.status||error.status===409||error.status>=500){needsReload=true;message('Save could not be confirmed, or inputs changed. Reload saved messages before another save. Your choices and review note are preserved; no automatic retry occurs.',true);}else message(error.message,true);}
      finally{config.setSaving(false);sync();}
    }
    for(const type of ['input','change'])$('messages-form').addEventListener(type,()=>{dirty=true;sync();});
    $('message-review-disposition').addEventListener('change',sync);
    $('reset-messages').addEventListener('click',()=>{fill(null,bundle.basis);dirty=true;sync();message('Default questions now use current saved inputs. Check the purpose and questions before preparing another draft.');});
    $('reload-messages').addEventListener('click',async()=>{try{await config.reload();message('Saved messages reloaded. Inspect the saved draft and review history; unsaved choices remain.');}catch(error){needsReload=true;sync();message(error.message,true);}});
    $('messages-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('prepare-message').disabled||!$('messages-form').reportValidity())return;
      const ids=Array.from($('messages-questions').querySelectorAll('input:checked'),el=>el.dataset.question);
      if(ids.length<1||ids.length>5){message('Select one to five questions.',true);return;}
      await save('messages',{expected_revision:bundle.latest?.revision||0,expected_binding_sha256:editingBasis.binding_sha256,owner:$('messages-owner').value.trim(),options:{kind:$('messages-kind').value,question_ids:ids,include_local_proof:$('messages-proof').checked}},'Unsent draft saved locally. Review the exact recipient, subject and body. No AI or sending was run.');
    });
    $('message-review-form').addEventListener('submit',async event=>{
      event.preventDefault();if($('save-message-review').disabled||!$('message-review-form').reportValidity())return;const row=bundle.latest;
      await save('message-review',{expected_message_revision:row.revision,expected_review_revision:row.reviews[0]?.revision||0,expected_body_sha256:row.body_sha256,owner:$('message-review-owner').value.trim(),disposition:$('message-review-disposition').value,note:$('message-review-note').value.trim()},'Internal review saved. This draft is still unsent and external use remains unauthorized.');
    });
    $('view-message-snapshot').addEventListener('click',async()=>{const id=config.getContext().opportunity?.id,revision=$('messages-snapshots').value,current=++ticket;if(!id||!revision)return;try{const data=await config.request('/api/opportunities/'+id+'/messages/'+revision);if(current===ticket&&config.getContext().opportunity?.id===id)$('messages-snapshot-text').value=JSON.stringify(data.message,null,2);}catch(error){message(error.message,true);}});
    return {render,sync};
  };
})();
