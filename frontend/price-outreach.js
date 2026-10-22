let token='',prospects=[],pipeline={sends:[]};
async function request(path,data){
  if(!token){const r=await fetch('/api/bootstrap',{cache:'no-store'});token=(await r.json()).token;}
  const r=await fetch(path,{method:data?'POST':'GET',headers:{'X-ULTRON-Token':token,'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined,cache:'no-store'});
  if(!r.ok){if(r.status===403)token='';throw Error((await r.json()).error||'Request failed');}return r;
}
function node(tag,text){const n=document.createElement(tag);n.textContent=text;return n;}
function action(label,fn){const b=node('button',label);b.type='button';b.onclick=async()=>{b.disabled=true;try{await fn();}catch(e){document.getElementById('status').textContent=e.message;}finally{b.disabled=false;}};return b;}
function addPipeline(){
  const section=document.createElement('section');section.append(node('h2','Find businesses and create assets'),node('p','Runs on your ULTRON PC while it is awake. Finds up to 30 prospects, creates up to five asset sets, and prepares emails for review. Sending requires a configured sender and your approval.'));
  const area=document.createElement('input');area.value='Pinellas Park and St. Petersburg, FL';area.maxLength=160;area.setAttribute('aria-label','Prospecting area');section.append(area);
  section.append(action('Find 30 businesses and build 5 asset sets',async()=>{
    const r=await (await request('/api/price-outreach/start',{area:area.value,quantity:30,asset_count:5,confirm:'START PRICE ASSET PIPELINE'})).json();
    document.getElementById('status').textContent=r.truth;await load();
  }),action('Refresh completed assets into email queue',async()=>{
    const r=await (await request('/api/price-outreach/tick',{})).json();await load();document.getElementById('status').textContent=r.truth+' '+r.prepared_email_ids.length+' ready. '+r.blocked.length+' blocked.';
  }));
  const state=node('p','');state.id='pipeline-state';section.append(state);document.getElementById('prepare').closest('section').before(section);
}
async function load(){try{
  const responses=await Promise.all([request('/api/price-outreach'),request('/api/price-outreach/pipeline')]);
  const result=await responses[0].json();pipeline=await responses[1].json();prospects=result.prospects;
  document.getElementById('pipeline-state').textContent='Sender: '+pipeline.sender+' · Preparation worker: '+(pipeline.worker_running?'running':'idle')+(pipeline.last_error?' · '+pipeline.last_error:'');
  const select=document.getElementById('prospect'),old=select.value;select.replaceChildren();
  for(const p of prospects){const o=node('option',p.business_name);o.value=p.id;select.append(o);}if(prospects.some(p=>p.id===old))select.value=old;
  document.getElementById('recipient').value=prospects.find(p=>p.id===select.value)?.recipient||'';
  const host=document.getElementById('items');host.replaceChildren();
  for(const e of result.items){
    const box=document.createElement('section'),send=pipeline.sends.find(s=>s.email_id===e.id);
    box.append(node('h2',e.business_name),node('p',e.status+' · '+(send?.status||'NOT_SENT')),node('p','To: '+e.to),node('h3',e.subject),node('pre',e.body),node('pre',e.attachments.map(a=>a.filename+' · '+a.bytes+' bytes · '+a.sha256).join('\n')),node('p','Review note: '+e.review_note));
    if(e.status==='PENDING_REVIEW')box.append(action('Approve reviewed email and PDFs',async()=>{
      if(!confirm('I verified this recipient and visually reviewed both PDFs for this business. Approve the exact email and assets? This does not send.'))return;
      await request('/api/price-outreach/approve',{id:e.id,expected_sha256:e.sha256,confirm:'APPROVE OUTREACH HANDOFF'});await load();
    }));else{
      box.append(action('Download approved email (.eml)',async()=>{const blob=await (await request('/api/price-outreach/export?id='+e.id)).blob(),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='price-outreach-'+e.id+'.eml';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);}));
      if(!send||send.status==='PLANNED')box.append(action('Plan send from Price Marketing',async()=>{
        const connector=prompt('Configured SMTP connector ID (credentials must be on your PC):','price_marketing_email');if(!connector)return;
        const alias=prompt('Configured recipient alias for '+e.to+':');if(!alias)return;
        await request('/api/price-outreach/plan-send',{id:e.id,connector_id:connector,recipient_alias:alias});await load();
      }));
      if(send?.status==='PLANNED')box.append(action('Send this email now',async()=>{
        if(!confirm('Send this exact email and both reviewed PDFs to '+e.to+' from '+pipeline.sender+' now?'))return;
        const r=await (await request('/api/price-outreach/send',{id:e.id,expected_plan_hash:send.plan_hash,confirm:'SEND THIS PRICE EMAIL NOW'})).json();await load();document.getElementById('status').textContent=r.status+' · '+r.truth;
      }));
    }host.append(box);
  }document.getElementById('status').textContent=result.items.length+' prepared emails. Check each send status; SMTP acceptance is not delivery confirmation.';
}catch(e){document.getElementById('status').textContent=e.message;}}
document.getElementById('prospect').onchange=()=>{document.getElementById('recipient').value=prospects.find(p=>p.id===document.getElementById('prospect').value)?.recipient||'';};
document.getElementById('prepare').onsubmit=async event=>{event.preventDefault();const button=event.target.querySelector('button');button.disabled=true;try{await request('/api/price-outreach/prepare',{prospect_id:document.getElementById('prospect').value,recipient:document.getElementById('recipient').value,review_note:document.getElementById('note').value,confirm:'PREPARE REVIEWED OUTREACH'});await load();}catch(e){document.getElementById('status').textContent=e.message;}finally{button.disabled=false;}};
document.getElementById('reload').onclick=load;addPipeline();load();
