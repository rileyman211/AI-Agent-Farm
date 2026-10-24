(function () {
  'use strict';

  const form = document.getElementById('inquiry-form');
  const status = document.getElementById('form-status');
  const preview = document.getElementById('request-preview');
  const previewText = document.getElementById('request-text');
  const interest = document.getElementById('interest');
  const fieldsBox = document.getElementById('enquiry-fields');
  const submit = document.getElementById('submit-enquiry');
  const another = document.getElementById('new-enquiry');
  const mode = document.getElementById('capture-mode');
  const recipient = 'pricemarketing727@gmail.com';
  const clean = value => String(value || '').trim();
  // Pending contact data stays in this tab's memory only. Replays use the exact
  // same ID and body. No automatic retries, model calls, or customer messages.
  let available = false, pending = null, busy = false, saved = false, attempts = 0;

  // Service-page links carry an allowlisted interest only, never contact data.
  const serviceChoices = new Map([
    ['website', 'Website build or improvement'], ['ai', 'AI workflow pilot'],
    ['combined', 'Website + AI workflow']
  ]);
  const serviceParams = new URLSearchParams(location.search);
  if (serviceParams.getAll('service').length === 1 && serviceChoices.has(serviceParams.get('service'))) {
    interest.value = serviceChoices.get(serviceParams.get('service'));
  }

  document.querySelectorAll('[data-interest]').forEach(link => {
    link.addEventListener('click', () => {
      if (!fieldsBox.disabled) interest.value = link.getAttribute('data-interest');
    });
  });

  async function request(url, options = {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 10000);
    try {
      const response = await fetch(url, {cache: 'no-store', credentials: 'omit', redirect: 'error', ...options, signal: controller.signal});
      const data = await response.json();
      return {response, data};
    } finally { clearTimeout(timeout); }
  }

  async function checkCapture() {
    try {
      if (!/^https?:$/.test(location.protocol)) throw new Error('Static preview');
      const {response, data} = await request('/api/capture-status');
      if (!response.ok || data.schema !== 1 || data.mode !== 'LOCAL_PREVIEW' || data.destination !== 'LOCAL_OWNER_REVIEW' || !crypto.randomUUID) throw new Error('Capture unavailable');
      available = true;
      mode.textContent = 'Local preview · enquiries save to the local owner-review queue. Use fictional details for testing.';
      submit.disabled = false;
    } catch (_) {
      mode.textContent = 'Capture unavailable here. No enquiry has been saved. Copy your request below, or email or call Riley directly.';
      submit.disabled = true;
    }
  }

  function currentFields() {
    if (pending) return pending;
    if (!form.reportValidity()) return null;
    const values = new FormData(form);
    return Object.fromEntries(['name','business','email','interest','website','challenge'].map(key => [key, clean(values.get(key))]).concat([['followup', values.has('followup')]]));
  }

  function requestDraft() {
    const values = currentFields();
    if (!values) return null;
    const copy = [
      'To: ' + recipient,
      'Subject: Price Marketing enquiry — ' + values.interest + ' — ' + values.business, '',
      pending ? 'Submission reference: ' + pending.event_id : 'Manual enquiry; not saved by this page.',
      pending ? (saved ? 'Local receipt confirmed. Please use the existing record.' : 'SAVE UNCONFIRMED: please check for this reference before creating a record.') : '', '',
      'Name: ' + values.name, 'Business: ' + values.business, 'Email: ' + values.email,
      'Service interest: ' + values.interest,
      'Website / public page: ' + (values.website || 'Not supplied'), '', values.challenge, '',
      'Permission to follow up by email about this enquiry: ' + (values.followup ? 'Yes' : 'Not selected')
    ].join('\n');
    previewText.value = copy;
    preview.hidden = false;
    return copy;
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!available || busy || saved || attempts >= 3) return;
    if (!pending) {
      const values = currentFields();
      if (!values) return;
      pending = {...values, event_id: crypto.randomUUID()};
    }
    fieldsBox.disabled = true;
    busy = true;
    attempts += 1;
    submit.disabled = true;
    submit.textContent = 'Saving enquiry…';
    status.textContent = 'Waiting for a confirmed local save. Please keep this page open.';
    try {
      const {response, data} = await request('/api/enquiries', {
        method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(pending)
      });
      if (response.status === 400) {
        status.textContent = 'Not saved. ' + (typeof data.error === 'string' ? data.error : 'Check your form details.') + ' You can edit and try again.';
        pending = null; attempts = 0; fieldsBox.disabled = false;
        submit.textContent = 'Save enquiry for review';
        return;
      }
      if (![200,201].includes(response.status) || data.saved !== true || data.mode !== 'LOCAL_PREVIEW' || data.event_id !== pending.event_id || !/^PM-[0-9]{6,}$/.test(data.receipt) || data.contact_permission !== pending.followup || typeof data.duplicate !== 'boolean') {
        if (response.status === 409) attempts = 3;
        throw new Error('Unconfirmed save');
      }
      saved = true;
      status.textContent = 'Saved to the local owner-review queue. Reference ' + data.receipt + '. ' + (data.duplicate ? 'Your original record was confirmed; no duplicate was created. ' : '') + (pending.followup ? 'Your permission to follow up about this enquiry is recorded. ' : 'Follow-up permission was not selected; this is flagged for owner review. ') + 'No email was sent and no appointment was booked.';
      submit.textContent = 'Enquiry saved';
      another.hidden = false;
    } catch (_) {
      status.textContent = 'Save not confirmed. Keep this page open. ' + (attempts < 3 ? 'Use “Retry same enquiry” to check/save the exact same submission without creating a duplicate. ' : 'Retry limit reached. Ask Riley to check the submission reference before creating another enquiry. ') + 'You can copy your details and submission reference below.';
      submit.textContent = attempts < 3 ? 'Retry same enquiry' : 'Owner check required';
      requestDraft();
    } finally {
      busy = false;
      submit.disabled = saved || attempts >= 3;
    }
  });

  another.addEventListener('click', () => {
    if (!saved) return;
    pending = null; saved = false; attempts = 0;
    form.reset(); fieldsBox.disabled = false; another.hidden = true;
    preview.hidden = true; previewText.value = ''; status.textContent = '';
    submit.textContent = 'Save enquiry for review'; submit.disabled = !available;
    form.elements.name.focus();
  });

  window.addEventListener('beforeunload', event => {
    if (pending && !saved) { event.preventDefault(); event.returnValue = ''; }
  });

  document.getElementById('copy-request').addEventListener('click', async () => {
    const draft = requestDraft();
    if (!draft) return;
    try {
      if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(draft);
      status.textContent = (pending && !saved ? 'Save still unconfirmed. ' : '') + 'Request copied. Send it yourself to ' + recipient + ' if needed. No email was sent by this page.';
    } catch (_) {
      previewText.focus(); previewText.select();
      status.textContent = (pending && !saved ? 'Save still unconfirmed. ' : '') + 'Select and copy the prepared request below. No email was sent by this page.';
    }
  });
  checkCapture();

  const demo = document.getElementById('demo-case');
  const run = document.getElementById('run-demo');
  const sample = document.getElementById('demo-request');
  const demoStatus = document.getElementById('demo-status');
  const steps = document.getElementById('demo-steps');
  const draftBox = document.getElementById('demo-draft');
  const draftText = document.getElementById('demo-draft-text');
  const scenarios = {
    complete: {
      request: '“Hi, I’m Alex Demo. Can you help promote our catering menu? The best way to reach me is alex@example.com.”',
      status: 'Ready for human review',
      steps: [ ['Details organized', 'Name, contact and request are available.'], ['Review task prepared', 'A person checks fit, timing and the next action.'], ['Response drafted', 'The draft is ready for review. No message is sent.'] ],
      draft: 'Hi Alex, thanks for getting in touch. What catering offer would you like to promote, and when do you need the materials? Once we have that, we can confirm the scope and next step.'
    },
    missing: {
      request: '“Hi, I’m Alex Demo. I need help with some marketing. Please get back to me at alex@example.com.”',
      status: 'More detail needed',
      steps: [ ['Contact identified', 'A reply address is present, but the request is broad.'], ['Missing detail flagged', 'The owner reviews which business need to clarify.'], ['Clarifying question drafted', 'A person can review and send the question.'] ],
      draft: 'Hi Alex, thanks for reaching out. What does your business offer, and what is the main thing you would like the marketing to help customers do? A link to your website or business page would also help.'
    },
    duplicate: {
      request: '“Hi, I’m Alex Demo. Can you help promote our catering menu?” — the same sample enquiry has already been recorded.',
      status: 'Duplicate held for review',
      steps: [ ['Repeated request detected', 'The sample identifier matches the earlier request.'], ['Existing handoff preserved', 'The example does not create another follow-up task.'], ['Human review available', 'A person checks whether the new message adds useful information.'] ],
      draft: ''
    }
  };

  demo.addEventListener('change', () => {
    sample.textContent = scenarios[demo.value].request;
    demoStatus.textContent = 'Ready to demonstrate';
    draftBox.hidden = true;
    Array.from(steps.children).forEach(item => item.classList.remove('is-done'));
  });

  run.addEventListener('click', () => {
    const scenario = scenarios[demo.value];
    demoStatus.textContent = scenario.status;
    scenario.steps.forEach((step, index) => {
      const item = steps.children[index];
      item.querySelector('strong').textContent = step[0];
      item.querySelector('p').textContent = step[1];
      item.classList.add('is-done');
    });
    draftText.textContent = scenario.draft;
    draftBox.hidden = !scenario.draft;
  });
})();
