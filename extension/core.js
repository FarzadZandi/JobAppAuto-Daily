// Shared by the panel and the background worker: reads a page, fills it, attaches the PDFs.
// Never ticks a consent box, never clicks a button, never submits.
(function (root) {
  const inPage = (target, func, args = []) => chrome.scripting.executeScript({ target, func, args });

  // fetch, not XMLHttpRequest: the background worker is a service worker, which has no XMLHttpRequest, so every fill
  // it started (on page load, after "Ich bewerbe mich", when the letter was ready) failed silently until 2026-12-02.
  // no-store: the app rewrites data/data.json and the PDFs while a form is open; an older copy must never be used.
  const readResource = async (path, responseType) => {
    let response;
    try { response = await fetch(chrome.runtime.getURL(path), { cache: 'no-store' }); }
    catch (error) { throw new Error(`Extension resource cannot be read: ${path}`); }
    if (!response.ok) throw new Error(`Extension resource is missing: ${path}`);
    return responseType === 'arraybuffer' ? response.arrayBuffer() : response.text();
  };

  // Page scripts in load order: filler.js first, the extended form filling (entries.js) and the form agent
  // (agent.js, setting form_agent) use its internals.
  const PAGE_SCRIPTS = ['filler.js', 'controls.js', 'entries.js', 'portals.js', 'agent.js'];

  async function inject(tabId) {
    await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, files: PAGE_SCRIPTS });
  }

  function flatten(results, pick) {
    const fields = [];
    for (const frame of results) {
      const list = pick(frame.result) || [];
      for (const field of list) fields.push({ ...field, frameId: frame.frameId, uid: `f${frame.frameId}-${field.id}` });
    }
    return fields;
  }

  async function loadData() {
    try { return JSON.parse(await readResource('data/data.json', 'text')); }
    catch (error) { throw new Error('data/data.json is missing. Run "jobfilter export-autofill" first.'); }
  }

  async function fileAsBase64(file) {
    const bytes = new Uint8Array(await readResource(file.path, 'arraybuffer'));
    let binary = '';
    for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return { name: file.name, type: 'application/pdf', base64: btoa(binary) };
  }

  // What is on the page: fillable fields, a login, a CAPTCHA, links that lead to the application form.
  async function inspect(tabId) {
    await inject(tabId);
    const results = await inPage({ tabId, allFrames: true }, () => {
      const fields = window.__jfFiller.describe();
      const shown = (node) => { const box = node.getBoundingClientRect(); return box.width > 0 && box.height > 0; };
      const words = /bewerben|bewerbung starten|zur bewerbung|apply/i;
      const here = location.href.split('#')[0];
      const links = window.top !== window ? [] : Array.from(document.querySelectorAll('a[href]'))
        .filter((a) => /^https?:/.test(a.href) && a.href.split('#')[0] !== here && shown(a))
        .filter((a) => { const text = (a.innerText || a.getAttribute('aria-label') || '').trim(); return text.length < 40 && words.test(text); })
        .map((a) => a.href);
      // A button that opens the form on the same page ("Bewerben", "Jetzt bewerben"; Forms fix, HQ 2026-12-12): the
      // person clicks it, the extension never does; its words are named in the panel.
      const APPLY_BUTTON = /^(?:jetzt |direkt |online |hier |schnell )?bewerben(?: sie sich)?(?: jetzt)?!?$|^bewerbung (?:starten|beginnen)$|^zur bewerbung$|^(?:apply|apply now|easy apply|quick apply)$/i;
      // A button that sends a form ("Bewerben" under the fields) is never named: clicking it would submit.
      const sends = (el) => (el.type || '').toLowerCase() === 'submit' || Boolean(el.closest('form')
        && el.closest('form').querySelector('input:not([type="hidden"]):not([type="button"]):not([type="submit"]), textarea, select'));
      const button = window.top !== window ? '' : (Array.from(document.querySelectorAll(
        'button, [role="button"], input[type="button"], a:not([href]), a[href="#"], a[href^="javascript:"]'))
        .filter((el) => shown(el) && !sends(el)).map((el) => (el.tagName === 'INPUT' ? el.value : (el.innerText || el.getAttribute('aria-label') || '')).trim())
        .find((text) => text.length < 40 && APPLY_BUTTON.test(text.replace(/\s+/g, ' '))) || '');
      return {
        button,
        known: fields.filter((f) => f.key && f.kind !== 'checkbox' && f.kind !== 'file').length,
        files: fields.filter((f) => f.kind === 'file').length,
        password: !!document.querySelector('input[type=password]'),
        captcha: !!document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, [class*="captcha" i], [id*="captcha" i]'),
        links,
      };
    });
    const look = { known: 0, files: 0, password: false, captcha: false, links: [], button: '' };
    for (const frame of results) {
      const part = frame.result;
      if (!part) continue;
      look.known += part.known; look.files += part.files;
      look.password = look.password || part.password; look.captcha = look.captcha || part.captcha;
      look.links.push(...part.links);
      look.button = look.button || part.button || '';
    }
    return look;
  }

  async function scan(tabId) {
    await inject(tabId);
    const results = await inPage({ tabId, allFrames: true }, () => window.__jfFiller.scan());
    return flatten(results, (r) => r && r.fields);
  }

  // Fills the form in the tab from one application package and returns every field with its status. map (form
  // agent, setting form_agent): identity -> { key, by } of the fields the rules do not know, from the app.
  // options.uploadsOnly (extension_mode: uploads, Track B 2026-12-13): the page is only read, no text field is
  // written; only the file fields get their files. Claude in Chrome fills the rest.
  async function fillTab(tab, pkg, data, map = null, options = {}) {
    await inject(tab.id);
    // data.form exists only with the setting extended_form_filling (CV entries, controls, portal adapters).
    const form = data.form ? { ...data.form, agent: data.form.agent ? { map: map || {} } : null } : null;
    const extra = { letter_text: pkg.letter_text, letter_hold: Boolean(pkg.letter_hold), letter_marked: Number(pkg.letter_marked || 0),
      source: pkg.source || '', form };
    const results = options.uploadsOnly
      ? await inPage({ tabId: tab.id, allFrames: true }, () => window.__jfFiller.scan())
      : await inPage({ tabId: tab.id, allFrames: true }, (p, e) => window.__jfFiller.fill(p, e), [data.profile, extra]);
    const fields = options.uploadsOnly ? flatten(results, (r) => r && r.fields) : flatten(results, (r) => r);
    const plan = root.JF.assignFiles(fields, options.uploadsOnly ? { ...pkg, uploads_only: true } : pkg);
    const uploadWarnings = [];
    for (const field of fields.filter((f) => f.kind === 'file')) {
      const { files: wanted, left, manual = [], held = false, note = '' } = plan[field.uid] || { files: [], left: [], manual: [] };
      const letterFiles = [pkg.letter, pkg.combined, pkg.letter_cv_combined, pkg.cv_letter_combined].filter(Boolean);
      const wantsLetter = wanted.some((file) => letterFiles.includes(file));
      const letterNames = new Set(letterFiles.map((file) => String(file.name || '')));
      const autoHasLetter = (field.autoFiles || []).some((name) => letterNames.has(String(name))
        || /anschreiben|cover.?letter/i.test(String(name)));
      // The CV is never replaced (Output quality, 2026-12-10): a field that holds the CV keeps it unless the new file
      // holds the CV too (the CV first, then the letter).
      const cvFiles = [pkg.cv, pkg.cv_letter_combined, pkg.letter_cv_combined, pkg.combined].filter(Boolean);
      const holdsCv = pkg.cv && (field.autoFiles || []).includes(String(pkg.cv.name || ''));
      if (field.filled && holdsCv && wanted.length && !wanted.some((file) => cvFiles.includes(file))) {
        field.status = 'kept';
        if (wantsLetter) uploadWarnings.push(`Cover letter was not attached to ${field.label}: the field holds your CV, `
          + 'which is never replaced. Attach the letter yourself if the form takes it elsewhere');
        continue;
      }
      if (field.filled && !(field.autoFilled && wantsLetter && !autoHasLetter)) {
        field.status = 'kept';
        if (wantsLetter && !autoHasLetter) uploadWarnings.push(`Cover letter was not attached to ${field.label}: the field already contains a file added by you`);
        continue;
      }
      if (held) {
        field.status = 'waiting_letter';
        field.value = pkg.keywords_pending ? 'Waiting for your keywords'
          : pkg.cv_pending ? 'Waiting for the new CV and letter'
          : pkg.letter_hold && pkg.writer_open ? 'Letter has open marks: decide them in the jobfilter letter window'
          : pkg.letter_hold ? 'Letter needs you: choose in the jobfilter window' : 'Waiting for the cover letter';
        continue;
      }
      if (field.manualOnly) {
        field.status = 'manual';
        field.value = wanted.map((f) => f.name).join(', ') + (left.length ? `\nAlso needed: ${left.map((f) => f.name).join(', ')}` : '');
        continue;
      }
      if (!wanted.length) { field.status = 'manual'; if (note) field.value = note; continue; }
      let answer;
      try {
        const payload = [];
        for (const file of wanted) payload.push(await fileAsBase64(file));
        // Extended mode verifies drop zones as well as native fields.
        [answer] = await inPage({ tabId: tab.id, frameIds: [field.frameId] }, (id, files, checked) => (checked && window.__jfControls
          ? window.__jfControls.attach(id, files) : window.__jfFiller.setFiles(id, files)), [field.id, payload, Boolean(data.form && data.form.extended)]);
        if (!answer) throw new Error('upload field changed');
      } catch (error) {
        if (!options.uploadsOnly) throw error;
        field.status = 'upload_error';
        field.value = String(error.message || error).slice(0, 160);
        continue;
      }
      field.status = answer.result === 'filled' ? (manual.length ? 'manual' : 'attached') : answer.result;
      if (wantsLetter && !['attached', 'unconfirmed', 'manual'].includes(field.status)) {
        uploadWarnings.push(`Cover letter could not be attached to ${String(field.label || 'the upload field').replace(/[\s*]+$/, '')}: `
          + `attach ${wanted.filter((file) => letterFiles.includes(file)).map((file) => file.name).join(', ')} yourself`);
      }
      field.value = wanted.map((f) => f.name).join(', ')
        + (left.length ? `\nNot attached (limit of the form): ${left.map((f) => f.name).join(', ')}` : '')
        + (manual.length ? `\nAttach manually: ${manual.map((f) => f.name).join(', ')}` : '');
    }
    if (plan.warning) uploadWarnings.push(plan.warning);
    for (const warning of uploadWarnings) fields.push({
      id:`upload-warning-${fields.length}`, uid:`upload-warning-${fields.length}`, frameId:0,
      label:'Cover letter', kind:'file', key:'letter', status:'manual', value:warning, uploadWarning:true,
    });
    // Attachment index: a category no field on the page took (setting attachment_index).
    for (const note of plan.notes || []) fields.push({
      id:`upload-warning-${fields.length}`, uid:`upload-warning-${fields.length}`, frameId:0,
      label:'Attachments', kind:'file', key:'attachments', status:'manual', value:note, uploadWarning:true,
    });
    // Entry checkboxes ("I currently work here") keep the status entries.js gave them; every other box is yours.
    // A consent, data-retention or marketing box stays "yours" (Real Use Fixes 2).
    for (const field of fields) if (field.kind === 'checkbox' && !field.filled && field.source !== 'cv' && !field.sensitive) field.status = 'consent';
    if (!options.uploadsOnly) await observeFields(tab, pkg, fields);
    const host = new URL(tab.url).hostname.replace(/^www\./, '');
    if (!root.JF.isJobBoard(host)) {
      const stored = await chrome.storage.local.get('remembered');
      const remembered = stored.remembered || {};
      remembered[host] = { id: pkg.id, page: tab.url.split(/[?#]/)[0].replace(/\/$/, '') };
      await chrome.storage.local.set({ remembered });
    }
    return fields;
  }

  // Watch the fields the answer bank can learn from, frame by frame. Never fatal for the fill.
  async function observeFields(tab, pkg, fields) {
    const byFrame = new Map();
    for (const field of fields) {
      if (!root.JF.observable(field)) continue;
      const list = byFrame.get(field.frameId) || [];
      // Who filled the first value: the profile rules (a value the person leaves as it is is in the profile already).
      const source = ['filled', 'pick'].includes(field.status) ? 'profile' : '';
      list.push({ id: field.id, label: field.label, kind: field.kind, key: field.key || '', options: field.options || [], source });
      byFrame.set(field.frameId, list);
    }
    const page = root.JF.pageKey(tab.url || '');
    for (const [frameId, list] of byFrame) {
      try {
        await inPage({ tabId: tab.id, frameIds: [frameId] }, (items, id, key) => window.__jfFiller.observe(items, id, key), [list, pkg.id, page]);
      } catch (error) { /* a frame that went away */ }
    }
  }

  // Form agent (setting form_agent): the digest of the fields the rules do not recognise, frame by frame. Only the
  // page's own text (label, type, options, section); the same field once across frames.
  async function digest(tabId, fields) {
    const byFrame = new Map();
    for (const field of fields) {
      if (field.kind === 'note' || field.uploadWarning) continue;
      const list = byFrame.get(field.frameId) || [];
      list.push({ id: field.id, label: field.label, kind: field.kind, key: field.key || null, status: field.status,
        filled: Boolean(field.filled), required: Boolean(field.required), options: field.options || [],
        manualOnly: Boolean(field.manualOnly), custom: Boolean(field.custom) });
      byFrame.set(field.frameId, list);
    }
    const out = { fields: [], skipped: { never: 0, same: 0, knockout: 0 }, more: 0 };
    for (const [frameId, list] of byFrame) {
      try {
        const [answer] = await inPage({ tabId, frameIds: [frameId] }, (items) => (window.__jfAgent ? window.__jfAgent.digest(items) : null), [list]);
        const part = answer && answer.result;
        if (!part) continue;
        for (const record of part.fields) {
          const uids = (record.ids || []).map((id) => `f${frameId}-${id}`);
          const same = out.fields.find((item) => item.identity === record.identity);
          if (same) { same.uids.push(...uids); out.skipped.same += 1; continue; }
          const { ids, ...rest } = record;
          out.fields.push({ ...rest, uids });
        }
        for (const name of Object.keys(out.skipped)) out.skipped[name] += part.skipped[name] || 0;
        out.more += part.more;
      } catch (error) { /* a frame that went away */ }
    }
    return out;
  }

  // The digest records the mapping does not know yet: what the app is asked about (stored mapping or one request).
  async function unmapped(tabId, fields, map = {}) {
    const found = await digest(tabId, fields);
    return found.fields.filter((record) => !map[record.identity]);
  }

  // The portal adapter that filled the page (portals.js marks every field), 'generic' for any other page.
  const portalOf = (fields) => ((fields || []).find((field) => field.portal) || {}).portal || 'generic';

  function fillMessages(tab, pkg, fields, look = {}, seenLabels = []) {
    const sum = root.JF.summary(fields);
    // Form agent (setting form_agent): knock-out questions that wait for the person.
    const knockouts = fields.filter((field) => field.status === 'knockout');
    const yours = [knockouts.length ? `${knockouts.length} knock-out question(s) (see the panel)` : '', sum.open ? `${sum.open} open question(s)` : '', sum.manualUploads ? `${sum.manualUploads} manual upload(s)` : '', sum.consent ? 'consent box(es)' : '', look.captcha ? 'CAPTCHA' : '', look.password ? 'password' : ''].filter(Boolean);
    const result = {
      action: 'fill-result', id: pkg.id, state: yours.length ? 'needs' : 'ready', reason: yours.join(', '),
      filled: sum.filled, attached: sum.attached, open: sum.open, consent: sum.consent, knockout: knockouts.length,
      knockout_labels: knockouts.map((field) => field.label),
      manual_uploads: sum.manualUploads,
      upload_warning: fields.filter((field) => field.uploadWarning).map((field) => field.value).join('; '),
      // Documents of the package no upload field on this page took (step 2 of the Real Use Fixes chat).
      no_field: root.JF.documentReport(fields, pkg).missing,
      uploads: fields.filter((field) => field.kind === 'file').map((field) => ({
        label: field.label, status: field.status, files: String(field.value || '').split(/, |\n/).filter(Boolean),
      })),
      upload_lines: root.JF.uploadReport(fields, pkg),
      open_labels: fields.filter((field) => ['unknown', 'no_match', 'no_value', 'manual'].includes(field.status)
        && ['text', 'textarea', 'select', 'radio'].includes(field.kind)).map((field) => field.label),
    };
    const labelKey = (field) => String(field.label || '').toLowerCase().replace(/\s+/g, ' ').trim();
    const seen = new Set(seenLabels || []);
    // CV entries (source "cv") are facts from the CV data: never questions for Claude.
    const open = fields.filter((field) => ['unknown', 'no_match', 'no_value', 'manual'].includes(field.status)
      && ['text', 'textarea', 'select', 'radio'].includes(field.kind) && field.source !== 'cv');
    const newOpen = open.filter((field) => !seen.has(labelKey(field)));
    newOpen.forEach((field) => seen.add(labelKey(field)));
    let host = ''; let path = '';
    try { const url = new URL(tab.url); host = url.hostname.replace(/^www\./, ''); path = url.pathname; } catch (error) { /* invalid URL */ }
    const messages = [result, {
      action: 'log', host, path, id: pkg.id, uploads: result.upload_lines,
      fields: fields.map((field) => ({
        label: field.label, kind: field.kind, key: field.key || null, status: field.status,
        required: Boolean(field.required),
        files: field.kind === 'file' ? String(field.value || '').split(/, |\n/).filter(Boolean) : undefined,
      })),
    }];
    if (newOpen.length) messages.push({
      action: 'questions', id: pkg.id, tabId: tab.id, pageKey: root.JF.pageKey(tab.url),
      fields: newOpen.slice(0, 30).map((field) => ({
        uid: field.uid, frameId: field.frameId, label: field.label, kind: field.kind,
        options: field.options || [], maxLength: field.maxLength || null, required: Boolean(field.required),
      })),
    });
    return { messages, seen: [...seen], summary: sum, yours };
  }

  root.JFCore = { PAGE_SCRIPTS, inPage, inject, flatten, loadData, inspect, scan, fillTab, fillMessages, digest, unmapped, portalOf };
})(typeof window !== 'undefined' ? window : globalThis);
