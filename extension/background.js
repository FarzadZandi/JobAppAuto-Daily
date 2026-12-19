// Background worker: opens the panel, and fills the forms of the user's own applications on its own.
// It acts only on pages that belong to an application package. It never ticks a consent box and never
// clicks a button on its own; it only follows plain links to the application form. The one exception is
// "send" (daily run, Track B 2026-12-12): after the person's yes for this package, it presses the form's
// own send button once, only when nothing is left for her (no unticked box, no CAPTCHA, no login, no empty
// required field), and then reads the page's confirmation.
importScripts('rules.js', 'core.js', 'send.js');

if (chrome.sidePanel && chrome.sidePanel.setPanelBehavior) {
  chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
} else {
  chrome.action.onClicked.addListener(() => {
    chrome.windows.create({ url: 'panel.html', type: 'popup', width: 440, height: 860 });
  });
}

const busy = new Set();
const RETRY_MS = [3000, 8000, 20000];
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const strip = (url) => (url || '').split(/[?#]/)[0].replace(/\/$/, '');
const hostOf = (url) => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch (error) { return ''; } };
const isAfa = (host) => /(^|\.)arbeitsagentur\.de$/.test(host);
// Track B (extension_mode: uploads, HQ 2026-12-13): Claude in Chrome opens each form through the app's page
// /go/<id>; that tab then belongs to the package, whatever pages the form leads to.
const GO = /^http:\/\/(?:127\.0\.0\.1|localhost):\d+\/go\/([0-9a-f]{6,40})(?:[?#]|$)/;

async function session(key, fallback) { return (await chrome.storage.session.get({ [key]: fallback }))[key]; }
async function tabsState() { return session('tabs', {}); }
// One save after the other: two at the same moment read the same state and the later one lost the earlier one's tab.
let saving = Promise.resolve();
function saveEntry(tabId, entry) {
  const next = saving.then(async () => {
    const tabs = await tabsState();
    if (entry) tabs[tabId] = entry; else delete tabs[tabId];
    await chrome.storage.session.set({ tabs });
  });
  saving = next.catch(() => {});
  return next;
}

// Hosts of the open applications, cached for two minutes: any other page is left alone at once.
async function knownHosts() {
  const cache = await session('hosts', null);
  if (cache && Date.now() - cache.at < 120000) return cache.list;
  try {
    const data = await JFCore.loadData();
    const list = [...new Set(data.packages.flatMap((p) => p.hosts.concat(p.urls.map(hostOf))).filter(Boolean))];
    await chrome.storage.session.set({ hosts: { at: Date.now(), list } });
    return list;
  } catch (error) {
    return [];
  }
}

// The jobfilter window registers itself through relay.js; results are handed to it there.
const grownAt = new Map();
const sendingNow = new Set();
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message) return;
  if (message.type === 'jf-panel-chat') {
    const payload = message.payload || {};
    toApp({
      action: 'chat', requestId: String(payload.requestId || ''), id: String(payload.id || ''),
      message: String(payload.message || '').slice(0, 4000),
      history: (Array.isArray(payload.history) ? payload.history : []).slice(-6).map((item) => ({
        role: item.role === 'user' ? 'user' : 'claude', text: String(item.text || '').slice(0, 1500),
      })),
    }).then((connected) => sendResponse({ accepted: true, connected })).catch((error) => sendResponse({ accepted: false, error: error.message }));
    return true;
  }
  if (message.type === 'jf-panel-write-again') {
    toApp({action:'write-again', id:String(message.payload.id)});
    return;
  }
  if (message.type === 'jf-panel-confirm') {
    const payload = message.payload || {};
    toApp({
      action:'confirm', id:String(payload.id || ''), requestId:String(payload.requestId || ''), source:'panel',
    }).then((connected) => sendResponse({ accepted:connected, connected, error:connected ? '' : 'The jobfilter app is not connected. Refresh the jobfilter window.' }))
      .catch((error) => sendResponse({ accepted:false, error:error.message }));
    return true;
  }
  if (message.type === 'jf-panel-questions') {
    const payload = message.payload || {};
    const fields = Array.isArray(payload.fields) ? payload.fields.slice(0, 30).map((field) => ({
      uid: String(field.uid || ''), frameId: Number(field.frameId || 0), label: String(field.label || '').slice(0, 300),
      kind: String(field.kind || ''), options: Array.isArray(field.options) ? field.options.slice(0, 60) : [],
      maxLength: field.maxLength || null, required: Boolean(field.required),
    })) : [];
    toApp({
      action: 'questions', id: String(payload.id || ''), tabId: Number(payload.tabId), fields,
      pageKey: String(payload.pageKey || ''),
      instruction: String(payload.instruction || '').slice(0, 1200), force: Boolean(payload.force),
      mode: ['suggest', 'resolve'].includes(payload.mode) ? payload.mode : 'answer',
      source: 'panel', requestId: String(payload.requestId || ''),
    }).then((connected) => sendResponse({ accepted: true, connected })).catch((error) => sendResponse({ accepted: false, error: error.message }));
    return true;
  }
  if (message.type === 'jf-panel-save-answer') {
    const payload = message.payload || {};
    toApp({
      action:'save-answer-bank', requestId:String(payload.requestId || ''), kind:String(payload.kind || 'saved'),
      label:String(payload.label || '').slice(0, 300), value:String(payload.value || '').slice(0, 600),
      language:String(payload.language || ''), scope:String(payload.scope || 'any employer'),
      employer:String(payload.employer || '').slice(0, 200), pattern:String(payload.pattern || '').slice(0, 500),
    }).then((connected) => sendResponse({ accepted:connected })).catch((error) => sendResponse({ accepted:false, error:error.message }));
    return true;
  }
  if (message.type === 'jf-panel-map' || message.type === 'jf-panel-map-correct') {
    // Form agent (setting form_agent): the panel asks the app for a mapping, or stores the person's correction.
    const payload = message.payload || {};
    const common = { requestId: String(payload.requestId || ''), id: String(payload.id || ''), portal: String(payload.portal || ''),
      host: String(payload.host || '').slice(0, 253), origin: 'panel' };
    const body = message.type === 'jf-panel-map'
      ? { ...common, action: 'map-fields', tabId: Number(payload.tabId), pageKey: String(payload.pageKey || ''),
        fields: Array.isArray(payload.fields) ? payload.fields.slice(0, 40) : [] }
      : { ...common, action: 'map-correct', identity: String(payload.identity || '').slice(0, 300), key: String(payload.key || '').slice(0, 40),
        type: String(payload.type || ''), label: String(payload.label || '').slice(0, 120) };
    toApp(body).then((connected) => sendResponse({ accepted: connected, connected,
      error: connected ? '' : 'The jobfilter app is not connected. Refresh the jobfilter window.' }))
      .catch((error) => sendResponse({ accepted: false, error: error.message }));
    return true;
  }
  if (message.type === 'jf-panel-fill-result') {
    const messages = Array.isArray(message.payload) ? message.payload.slice(0, 3) : [];
    Promise.all(messages.map((payload) => toApp(payload)))
      .then((sent) => sendResponse({ accepted: true, connected: sent.every(Boolean) }))
      .catch((error) => sendResponse({ accepted: false, error: error.message }));
    return true;
  }
  if (message.type === 'jf-panel-claude-check') {
    const requestId = String(message.requestId || '');
    toApp({ action: 'claude-check', requestId }).then((connected) => sendResponse({ accepted: connected, connected }));
    return true;
  }
  if (message.type === 'jf-panel-use-suggestion') {
    const payload = message.payload || {};
    const match = /^f(\d+)-(.+)$/.exec(String(payload.uid || ''));
    (async () => {
      if (!match) return { status: 'page changed' };
      const tab = await chrome.tabs.get(Number(payload.tabId));
      if (JF.pageKey(tab.url || '') !== String(payload.pageKey || '')) return { status: 'page changed' };
      const [result] = await JFCore.inPage({ tabId: tab.id, frameIds: [Number(match[1])] },
        (id, label, value) => window.__jfFiller.setAnswer(id, label, value),
        [match[2], String(payload.label || ''), String(payload.value || '')]);
      return { status: result && result.result && result.result.status === 'filled' ? 'inserted' : 'page changed' };
    })().then(sendResponse).catch(() => sendResponse({ status: 'page changed' }));
    return true;
  }
  if (!sender.tab) return;
  if (message.type === 'jf-app-ready') registerApp(sender.tab.id);
  if (message.type === 'jf-contact') onContact(sender.tab.id, message);
  if (message.type === 'jf-fields-grown') handle(sender.tab.id, 0, true);
  if (message.type === 'jf-send-press' && sender.tab) {
    tabsState().then(async (tabs) => {
      const entry = tabs[sender.tab.id];
      if (entry && entry.uploaded) { entry.pressedAt = Date.now(); await saveEntry(sender.tab.id, entry); }
    });
  }
  if (message.type === 'jf-files-grown') {
    // At most three refills per tab in two minutes (the upload loop of 2026-12-18).
    const tabId = sender.tab.id;
    const now = Date.now();
    const recent = (grownAt.get(tabId) || []).filter((at) => now - at < 120000);
    if (recent.length < 3) { recent.push(now); grownAt.set(tabId, recent); handle(tabId, 0, true, true); }
  }
  if (message.type === 'jf-observe' && message.id && message.field) {
    toApp({ action: 'observe', id: String(message.id), page: String(message.page || ''), fields: [message.field] });
  }
  if (message.type === 'jf-from-app') onAppMessage(message.payload || {});
});
// After the extension is reloaded, connect again to a jobfilter window that is already open.
chrome.runtime.onInstalled.addListener(async () => {
  for (const tab of await chrome.tabs.query({ url: ['http://127.0.0.1/*', 'http://localhost/*'] })) {
    chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['relay.js'] }).catch(() => {});
  }
});

async function toApp(payload) {
  const appTab = await session('appTab', null);
  try {
    if (appTab === null) throw new Error('no jobfilter window');
    await chrome.tabs.sendMessage(appTab, { type: 'jf-to-app', payload });
    return true;
  } catch (error) {
    if (payload.action === 'observe') {
      // Only the latest value per field matters; kept apart so it never pushes out other messages.
      const pending = await session('observeQueue', {});
      for (const field of payload.fields || []) pending[`${payload.id}\u0000${payload.page}\u0000${field.label}`] = { ...payload, fields: [field] };
      const keys = Object.keys(pending);
      for (const key of keys.slice(0, Math.max(0, keys.length - 300))) delete pending[key];
      await chrome.storage.session.set({ observeQueue: pending });
      return false;
    }
    const queued = await session('appQueue', []);
    queued.push(payload);
    await chrome.storage.session.set({ appQueue: queued.slice(-50) });
    return false;
  }
}

async function registerApp(tabId) {
  await chrome.storage.session.set({ appTab: tabId });
  const queued = await session('appQueue', []);
  const left = [];
  for (const payload of queued) {
    try { await chrome.tabs.sendMessage(tabId, { type: 'jf-to-app', payload }); }
    catch (error) { left.push(payload); }
  }
  await chrome.storage.session.set({ appQueue: left.slice(-50) });
  const observed = await session('observeQueue', {});
  const remaining = {};
  for (const [key, payload] of Object.entries(observed)) {
    try { await chrome.tabs.sendMessage(tabId, { type: 'jf-to-app', payload }); }
    catch (error) { remaining[key] = payload; }
  }
  await chrome.storage.session.set({ observeQueue: remaining });
}

async function onAppMessage(payload) {
  if (payload.action === 'chat-answer') {
    chrome.runtime.sendMessage({ type: 'jf-panel-chat-answer', payload }).catch(() => {});
    return;
  }
  if (payload.action === 'claude-status') {
    chrome.runtime.sendMessage({ type: 'jf-panel-claude-status', payload }).catch(() => {});
    return;
  }
  if (payload.action === 'ping') {
    toApp({ action: 'pong', version: chrome.runtime.getManifest().version });
    return;
  }
  if (payload.action === 'current') {
    const current = String(payload.id || '');
    const previous = await session('current', '');
    await chrome.storage.session.set({ current, currentConfirmed:Boolean(payload.confirmed), currentConfirmedAt:String(payload.confirmed_at || '') });
    chrome.runtime.sendMessage({ type:'jf-panel-current', payload:{ id:current, confirmed:Boolean(payload.confirmed), confirmed_at:String(payload.confirmed_at || '') } }).catch(() => {});
    if (current && current !== previous) {
      try {
        const focused = await chrome.windows.getLastFocused();
        const [active] = await chrome.tabs.query({ active: true, windowId: focused.id });
        if (active) handle(active.id);
      } catch (error) { /* tabs.onUpdated handles the page when no active tab is available */ }
    }
    return;
  }
  if (payload.action === 'confirmed') {
    const pkgId = String(payload.id || '');
    const tabs = await tabsState();
    for (const [tabId, entry] of Object.entries(tabs)) {
      if (!entry || entry.id !== pkgId) continue;
      entry.confirmed = true;
      entry.done = {};
      entry.questions = {};
      entry.fieldSets = {};
      await saveEntry(Number(tabId), entry);
      handle(Number(tabId), 0, true);
    }
    chrome.runtime.sendMessage({ type:'jf-panel-confirmed', payload }).catch(() => {});
    return;
  }
  if (payload.action === 'mapping' || payload.action === 'mapping-corrected') {
    if (payload.origin === 'panel') {
      chrome.runtime.sendMessage({ type: payload.action === 'mapping' ? 'jf-panel-mapping' : 'jf-panel-map-corrected', payload }).catch(() => {});
    } else if (payload.action === 'mapping') applyMapping(payload);
    return;
  }
  if (payload.action === 'answer-bank-saved') {
    chrome.runtime.sendMessage({ type:'jf-panel-bank-saved', payload }).catch(() => {});
    return;
  }
  if (payload.action === 'send-unlock' && payload.id) {
    const locks = (await chrome.storage.local.get('sendLocks')).sendLocks || {};
    delete locks[String(payload.id)];
    await chrome.storage.local.set({ sendLocks: locks });
    sendingNow.delete(`job:${String(payload.id)}`);
    return;
  }
  if (payload.action === 'send') {
    const pkgId = String(payload.id || '');
    const requestId = String(payload.requestId || '');
    // HQ, release 10: checked and marked before any await, so two copies of one request (or two requests for one
    // job) arriving together can never both reach the Send button.
    if (!pkgId || !requestId || sendingNow.has(requestId) || sendingNow.has(`job:${pkgId}`)) return;
    sendingNow.add(requestId); sendingNow.add(`job:${pkgId}`);
    // Release 11 (Codex review of release 10): the job's lock is kept on disk (chrome.storage.local), so a restart
    // of this worker, a later hour or a new request id never leads to a second press. Only the app clears it, when
    // the person says the job was not sent (action "send-unlock").
    const locks = (await chrome.storage.local.get('sendLocks')).sendLocks || {};
    if (locks[pkgId]) {
      toApp({ action: 'send-result', id: pkgId, requestId, ok: false,
        reason: 'a send was already started for this job; look at the employer page and set it by hand' });
      return;
    }
    const done = await session('sendDone', {});
    if (done[requestId]) return;   // one press per request, never twice
    done[requestId] = Date.now();
    await chrome.storage.session.set({ sendDone: done });
    let tabId = 0;
    for (let i = 0; i < 20 && !tabId; i += 1) {      // a fill that is still running saves its tab when it ends
      const tabs = await tabsState();
      tabId = Number(Object.keys(tabs).find((key) => tabs[key] && tabs[key].id === pkgId) || 0);
      if (!tabId) await sleep(500);
    }
    if (tabId) {   // locked before the press; a job whose form is not open was never pressed and stays free
      locks[pkgId] = { requestId, at: Date.now() };
      await chrome.storage.local.set({ sendLocks: locks });
    }
    const result = tabId ? await sendForm(tabId) : { ok: false, reason: 'the form of this job is not open in the browser' };
    toApp({ action: 'send-result', id: pkgId, requestId, ...result });
    return;
  }
  if (payload.action === 'reattach' || payload.action === 'letter-ready') {
    const pkgId = String(payload.id || '');
    // Remembered, so a fill that is running right now (its tab not saved yet, or busy) runs once more when it ends.
    const ready = await session('letterReady', {});
    ready[pkgId] = Date.now();
    await chrome.storage.session.set({ letterReady: ready });
    const tabs = await tabsState();
    for (const [tabId, entry] of Object.entries(tabs)) {
      if (entry && entry.id === pkgId) letterRefill(Number(tabId), payload.action);
    }
    return;
  }
  if (payload.action !== 'answers') return;
  let filled = 0;
  const pageChanged = [];
  const expectedPage = String(payload.pageKey || '');
  const labels = new Map((payload.fields || []).map((field) => [String(field.uid || ''), String(field.label || '')]));
  let currentPage = '';
  try { currentPage = JF.pageKey((await chrome.tabs.get(Number(payload.tabId))).url || ''); }
  catch (error) { /* a closed tab is a changed page */ }
  for (const answer of payload.answers || []) {
    const uid = String(answer.uid || '');
    const match = /^f(\d+)-(.+)$/.exec(uid);
    const expectedLabel = labels.get(uid) || String(answer.label || '');
    if (!match || !answer.value) continue;
    if (!expectedPage || currentPage !== expectedPage) {
      pageChanged.push(expectedLabel);
      continue;
    }
    try {
      const [result] = await JFCore.inPage(
        { tabId: Number(payload.tabId), frameIds: [Number(match[1])] },
        (id, label, value) => window.__jfFiller.setAnswer(id, label, value),
        [match[2], expectedLabel, answer.value],
      );
      if (result && result.result && result.result.status === 'filled') filled += 1;
      else if (!result || !result.result || result.result.status === 'page_changed') pageChanged.push(expectedLabel);
    } catch (error) { pageChanged.push(expectedLabel); }
  }
  if (filled) {
    const bySource = {};
    for (const answer of payload.answers || []) {
      if (!answer.value || pageChanged.includes(labels.get(String(answer.uid || '')) || String(answer.label || ''))) continue;
      const name = String(answer.source || 'Claude');
      bySource[name] = (bySource[name] || 0) + 1;
    }
    const parts = Object.entries(bySource).map(([name, count]) => `${count} from ${name}`).join(', ');
    notice(Number(payload.tabId), `Filled ${filled} open question(s)`, `${parts}. Check every answer before you submit.`);
  }
  if (pageChanged.length) notice(Number(payload.tabId), 'Claude answers skipped: page changed', pageChanged.join(', ').slice(0, 300));
  toApp({ action: 'answers-inserted', id: String(payload.id || ''), inserted: filled, page_changed: pageChanged });
  if (payload.source === 'panel' && payload.requestId) {
    chrome.runtime.sendMessage({ type: 'jf-panel-result', payload: {
      requestId: payload.requestId, answers: payload.answers || [], rejected: payload.rejected || {},
      suggestions: payload.suggestions || [],
      needs_bank: payload.needs_bank || [], yours: payload.yours || [], reason: payload.reason || '', kind: payload.kind || '', model: payload.model || 'haiku', inserted: filled,
      pageChanged,
    } }).catch(() => {});
  } else {
    chrome.runtime.sendMessage({ type:'jf-panel-auto-result', payload: {
      id:String(payload.id || ''), answers:payload.answers || [], rejected:payload.rejected || {},
      suggestions:payload.suggestions || [], needs_bank:payload.needs_bank || [], yours:payload.yours || [],
      reason:payload.reason || '', kind:payload.kind || '', model:payload.model || 'haiku', inserted:filled,
      pageChanged, fields:payload.fields || [],
    } }).catch(() => {});
  }
}

// Form agent (setting form_agent): the app's mapping for a page that was filled on its own. The fields it names are
// filled (an entry already on the page stays as it is), then the open questions go to the app as without the agent.
async function applyMapping(payload, attempt = 0) {
  const tabId = Number(payload.tabId);
  if (busy.has(tabId)) {
    if (attempt < 5) setTimeout(() => applyMapping(payload, attempt + 1), 1500);
    return;
  }
  busy.add(tabId);
  try {
    const tab = await chrome.tabs.get(tabId);
    if (JF.pageKey(tab.url || '') !== String(payload.pageKey || '')) return; // another page by now: nothing is written
    const entry = (await tabsState())[tabId];
    if (!entry || entry.id !== String(payload.id || '')) return;
    const data = await JFCore.loadData();
    const pkg = data.packages.find((item) => item.id === entry.id);
    if (!pkg) return;
    const page = strip(tab.url);
    entry.maps = entry.maps || {};
    entry.questions = entry.questions || {};
    const map = { ...(entry.maps[page] || {}) };
    for (const [identity, key] of Object.entries(payload.mapping || {})) map[identity] = { key: String(key), by: String((payload.by || {})[identity] || 'store') };
    entry.maps[page] = map;
    const fields = await JFCore.fillTab(tab, pkg, data, map);
    const look = await JFCore.inspect(tabId).catch(() => ({})); // a login or CAPTCHA still needs the person
    const bundle = JFCore.fillMessages(tab, pkg, fields, look, entry.questions[page] || []);
    bundle.messages.forEach((message) => toApp(message));
    entry.questions[page] = bundle.seen;
    await saveEntry(tabId, entry);
    const filled = fields.filter((field) => field.mapped && ['filled', 'pick', 'attached'].includes(field.status)).length;
    if (filled) {
      const from = payload.source === 'claude' ? 'Claude Haiku, stored for the next time' : 'the stored mapping, no tokens';
      notice(tabId, 'Form agent', `${filled} more field(s) filled (${from}). Check them before you submit.`);
    }
  } catch (error) {
    /* the tab is gone */
  } finally {
    busy.delete(tabId);
  }
}

const NEEDS_YOU = new Set(['Cover letter not attached', 'Check the cover letter upload', 'jobfilter needs you',
  'Arbeitsagentur: solve the CAPTCHA once']);

async function notice(tabId, title, message, pkgId) {
  const id = `jf-${tabId === null ? 'x' : tabId}-${Date.now()}`;
  // The last ten notices stay readable for this browser session (the panel and the tests read them).
  const recent = await session('notices', []);
  recent.push({ tabId, title, message, at: Date.now() });
  chrome.storage.session.set({ notices: recent.slice(-10) }).catch(() => {});
  const options = { type: 'basic', iconUrl: 'icon128.png', title, message, priority: 2, requireInteraction: Boolean(pkgId) };
  if (pkgId) options.buttons = [{ title: '✅ Ich bewerbe mich' }, { title: 'Skip this job' }];
  // Only what needs the person pops up (Farzad, 2026-12-08): a letter that could not be attached, a page jobfilter
  // cannot handle, a CAPTCHA to solve. Everything else (filled, attached, more fields) the panel shows.
  if (NEEDS_YOU.has(title)) chrome.notifications.create(id, options);
  if (pkgId) {
    const notes = await session('notes', {});
    notes[id] = { id: pkgId, action: 'confirm' };
    await chrome.storage.session.set({ notes });
  }
  if (tabId !== null) chrome.action.setBadgeText({ tabId, text: '!' }).catch(() => {});
}

chrome.notifications.onClicked.addListener(async (id) => {
  const tabId = Number(id.split('-')[1]);
  if (Number.isInteger(tabId)) {
    try {
      const tab = await chrome.tabs.update(tabId, { active: true });
      await chrome.windows.update(tab.windowId, { focused: true });
    } catch (error) { /* the tab is gone */ }
  }
  chrome.notifications.clear(id);
});

// The two buttons of a "form ready" notification: the user's own record of what happened.
chrome.notifications.onButtonClicked.addListener(async (id, index) => {
  const notes = await session('notes', {});
  const saved = notes[id];
  chrome.notifications.clear(id);
  if (!saved) return;
  delete notes[id];
  await chrome.storage.session.set({ notes });
  const pkgId = typeof saved === 'string' ? saved : saved.id;
  toApp(index === 0 ? { action: 'confirm', id: pkgId } : { action: 'outcome', id: pkgId, outcome: 'skipped' });
});

// Runs in an Arbeitsagentur job page: waits until the user has solved the CAPTCHA and the way to
// apply is shown, then reports the e-mail address or the employer's link. It reads only.
function watchContact() {
  if (window.__jfWatching) return;
  window.__jfWatching = true;
  const EMAIL = /[\w.+-]+@[\w-]+(?:\.[\w-]+)+/;
  const started = Date.now();
  const look = () => {
    let email = '';
    let link = '';
    for (const root of document.querySelectorAll('[id^="detail-bewerbung"], [id*="kontakt" i], [class*="kontakt" i]')) {
      const mail = root.querySelector('a[href^="mailto:"]');
      if (!email && mail) email = mail.getAttribute('href').slice(7).split('?')[0];
      if (!email) { const found = (root.innerText || '').match(EMAIL); if (found) email = found[0]; }
      for (const anchor of root.querySelectorAll('a[href^="http"]')) {
        let host = '';
        try { host = new URL(anchor.href).hostname; } catch (error) { continue; }
        if (!link && !/(^|\.)arbeitsagentur\.de$/.test(host)) link = anchor.href;
      }
    }
    if (/@arbeitsagentur\.de$/i.test(email)) email = '';
    if (email || link) { chrome.runtime.sendMessage({ type: 'jf-contact', email, link }); return; }
    if (Date.now() - started < 15 * 60 * 1000) setTimeout(look, 1500);
  };
  look();
}

// Runs in each frame after the first fill. It only counts visible form controls and asks the
// background worker to re-fill when a collapsed section or wizard step reveals more fields.
function closeUploadBanners() {
  const SUCCESS = /hooray|successfully uploaded|has been uploaded|upload(?:ed)? successful|erfolgreich hochgeladen|wurde hochgeladen/i;
  const BOXES = '[role="alert"],[role="status"],[aria-live],[class*="toast" i],[class*="snack" i],[class*="notif" i],[class*="alert" i],[class*="banner" i],[class*="message" i]';
  const close = () => {
    for (const box of document.querySelectorAll(BOXES)) {
      const text = String(box.innerText || '').trim();
      if (!text || text.length > 240 || !SUCCESS.test(text) || box.querySelector('input,select,textarea,button[type="submit"]')) continue;
      box.style.setProperty('display', 'none', 'important');   // hidden only: the worker never clicks anything
    }
  };
  close();
  if (window.__jfBannerWatch) return;
  window.__jfBannerWatch = new MutationObserver(close);
  window.__jfBannerWatch.observe(document.documentElement, { childList: true, subtree: true });
  setTimeout(() => { if (window.__jfBannerWatch) { window.__jfBannerWatch.disconnect(); window.__jfBannerWatch = null; } }, 600000);
}

function watchFields() {
  if (window.__jfFieldWatcher) return;
  window.__jfFieldWatcher = true;
  const shownFields = () => Array.from(document.querySelectorAll('input, select, textarea')).filter((el) => {
    const style = getComputedStyle(el);
    const box = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && box.width > 1 && box.height > 1;
  });
  const count = () => shownFields().length;
  // A wizard's next step (Workday "Save and Continue") can show other fields without more of them.
  const names = () => shownFields().map((el) => el.name || el.id || el.getAttribute('data-automation-id') || '').sort().join('|');
  let previous = count();
  let previousNames = names();
  const started = Date.now();
  const look = () => {
    const current = count();
    const currentNames = names();
    if (current > previous || (current > 0 && currentNames !== previousNames && !previousNames.split('|').some((name) => name && currentNames.includes(name)))) {
      chrome.runtime.sendMessage({ type: 'jf-fields-grown' });
    }
    previous = current;
    previousNames = currentNames;
    if (Date.now() - started < 15 * 60 * 1000) setTimeout(look, 2000);
  };
  setTimeout(look, 2000);
}

// ---- extension_mode: uploads (Track B, HQ 2026-12-13) --------------------------------------------------------------
// Claude in Chrome fills the text fields and walks through the steps; this extension only puts the files into the
// file fields of every page of the form. It writes no text, clicks nothing, follows no link. It waits until the page
// is quiet and nobody is typing, then sets the files, and shows "jobfilter uploads: done" in a small box on the page
// (and data-jf-uploads="done" on <html>), which Claude waits for before it goes to the next step.

function pageBadge(state, text) {
  let box = document.getElementById('jf-uploads');
  if (!box) {
    box = document.createElement('div');
    box.id = 'jf-uploads';
    box.setAttribute('role', 'status');
    box.style.cssText = 'position:fixed;right:6px;bottom:6px;z-index:2147483647;max-width:440px;font:12px/1.35 Arial,'
      + 'sans-serif;background:#fff8d6;color:#222;border:1px solid #c9b458;border-radius:4px;padding:4px 7px;'
      + 'white-space:pre-line;pointer-events:none';
    (document.body || document.documentElement).appendChild(box);
  }
  box.textContent = text;
  document.documentElement.dataset.jfUploads = state;
}

function pageIdle(quietMs, limitMs) {
  return new Promise((resolve) => {
    if (!window.__jfKeys) {
      window.__jfKeys = true;
      const typed = () => { window.__jfLastKey = Date.now(); };
      document.addEventListener('keydown', typed, true);
      document.addEventListener('input', typed, true);
    }
    let last = Date.now();
    const observer = new MutationObserver((records) => {
      if (records.some((record) => !(record.target.closest && record.target.closest('#jf-uploads')))) last = Date.now();
    });
    observer.observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
    const started = Date.now();
    const tick = () => {
      const focus = document.activeElement;
      const typing = focus && /^(INPUT|TEXTAREA|SELECT)$/.test(focus.tagName) && focus.type !== 'file'
        && Date.now() - (window.__jfLastKey || 0) < 1500;
      if ((Date.now() - last >= quietMs && !typing && document.readyState === 'complete') || Date.now() - started >= limitMs) {
        observer.disconnect();
        resolve(true);
      } else setTimeout(tick, 250);
    };
    tick();
  });
}

function watchFiles() {
  if (window.__jfFileWatcher) return;
  window.__jfFileWatcher = true;
  const signature = () => (window.__jfFiller?.scan().fields || [])
    .filter((field) => field.kind === 'file')
    // New or changed file fields only: the files a field holds are left out, because a portal that reads the CV
    // (SmartRecruiters, 2026-12-18) re-renders its box after every upload, and the upload then ran again and again,
    // each time resetting what had been corrected in the form.
    .map((field) => JSON.stringify([field.id, field.label, field.required, field.accept])).join('|');
  let previous = signature();
  const started = Date.now();
  const look = () => {
    const current = signature();
    if (current !== previous) {
      const box = document.getElementById('jf-uploads');
      if (box) box.textContent = 'jobfilter uploads: working';
      document.documentElement.dataset.jfUploads = 'working';
      chrome.runtime.sendMessage({ type: 'jf-files-grown' });
    }
    previous = current;
    if (Date.now() - started < 30 * 60 * 1000) setTimeout(look, 1000);
  };
  setTimeout(look, 1000);
}

async function bindGo(tabId, url, id) {
  const app = new URL(url).origin;
  await saveEntry(tabId, { id, hops: 0, done: {}, asked: {}, questions: {}, fieldSets: {}, bound: true, boundAt: Date.now(), app });
  await chrome.storage.session.set({ appOrigin: app });
  await moveEarlierJobs(tabId, id);
  await ownWindow(tabId);
}

// Claude in Chrome keeps one tab group for its sessions, so the jobs of one run piled up in one window (real run
// 2026-12-19). When a new job is bound, the tabs of every earlier job in the same window (its form session is over)
// move out, each job into a window of its own, where she finds it and goes on when she wants.
async function moveEarlierJobs(tabId, id) {
  try {
    const tab = await chrome.tabs.get(tabId);
    const tabs = await tabsState();
    const byJob = {};
    for (const item of await chrome.tabs.query({ windowId: tab.windowId })) {
      const entry = tabs[item.id];
      if (item.id === tabId || !entry || !entry.id || entry.id === id || entry.sentSeen) continue;
      (byJob[entry.id] = byJob[entry.id] || []).push(item.id);
    }
    for (const ids of Object.values(byJob)) {
      if (ids.length && (await chrome.tabs.get(ids[0]).catch(() => null)) && (await chrome.tabs.get(ids[0])).groupId !== -1) {
        await chrome.tabs.ungroup(ids).catch(() => {});
      }
      const fresh = await chrome.windows.create({ tabId: ids[0], focused: false });
      if (ids.length > 1) await chrome.tabs.move(ids.slice(1), { windowId: fresh.id, index: -1 }).catch(() => {});
    }
  } catch (error) { /* the tabs stay where they are */ }
}

// Every job opens in a window of its own (Farzad, 2026-12-18: the forms to send got lost among the tabs of earlier
// runs). A tab in a tab group (Claude in Chrome's) is moved with its whole group, so Claude keeps reaching it; a
// window that holds only this group stays as it is. Never moved: a group that also holds another job's tab.
async function ownWindow(tabId) {
  try {
    const tab = await chrome.tabs.get(tabId);
    const others = (await chrome.tabs.query({ windowId: tab.windowId })).filter((item) => item.id !== tabId);
    const grouped = tab.groupId !== undefined && tab.groupId !== -1;
    const outside = others.filter((item) => !grouped || item.groupId !== tab.groupId);
    if (!outside.length) return;
    if (!grouped) { await chrome.windows.create({ tabId, focused: false }); return; }
    const tabs = await tabsState();
    const mixed = others.some((item) => item.groupId === tab.groupId && tabs[item.id] && tabs[item.id].id && tabs[item.id].id !== tabs[tabId].id);
    if (mixed) return;
    const fresh = await chrome.windows.create({ focused: false });
    const blank = (fresh.tabs || []).map((item) => item.id);
    await chrome.tabGroups.move(tab.groupId, { windowId: fresh.id, index: -1 });
    for (const id of blank) await chrome.tabs.remove(id).catch(() => {});
  } catch (error) { /* the tab stays where it is */ }
}

// The go page sends its whole address as referrer: the form's first page names the package even when the tab's own
// address change was missed.
async function boundByReferrer(tabId) {
  try {
    const [found] = await chrome.scripting.executeScript({ target: { tabId }, func: () => document.referrer });
    const go = GO.exec(String(found && found.result || ''));
    if (!go) return null;
    await bindGo(tabId, found.result, go[1]);
    return (await tabsState())[tabId] || null;
  } catch (error) { return null; }
}

// A job board can open the employer's form in a tab that names no opener (XING, 2026-12-17): the form then belongs to
// the job whose tab it came from. Only in the uploads mode, only within the tab group of Claude in Chrome, only when
// the page names that tab's site as the page it came from, and only for the job bound last (one form after the other).
async function boundByGroup(tab) {
  try {
    if (tab.groupId === undefined || tab.groupId === -1) return null;
    const data = await JFCore.loadData();
    if (data.mode !== 'uploads') return null;
    const tabs = await tabsState();
    const near = (await chrome.tabs.query({ groupId: tab.groupId }))
      .filter((other) => other.id !== tab.id && tabs[other.id] && tabs[other.id].bound)
      .sort((a, b) => Number(tabs[b.id].boundAt || 0) - Number(tabs[a.id].boundAt || 0));
    const from = near[0];
    if (!from || Date.now() - Number(tabs[from.id].boundAt || 0) > 20 * 60 * 1000) return null;
    const [found] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: () => document.referrer });
    const origin = (address) => { try { return new URL(address).hostname; } catch (error) { return ''; } };
    const came = origin(String(found && found.result || ''));
    // A page opened with no referrer at all (Workday after yourfirm, real run 2026-12-18: the form got no uploads)
    // still belongs to the job bound last in the group, if that was bound in the last 10 minutes.
    const fresh = Date.now() - Number(tabs[from.id].boundAt || 0) <= 10 * 60 * 1000;
    if (came ? came !== origin(from.url || '') : !fresh) return null;
    const parent = tabs[from.id];
    const entry = { id: parent.id, hops: parent.hops, done: {}, asked: {}, questions: {}, fieldSets: {}, bound: true,
      boundAt: parent.boundAt, app: parent.app };
    await saveEntry(tab.id, entry);
    return entry;
  } catch (error) { return null; }
}

async function uploadsOnly(tab, entry, pkg, data, page) {
  const tabId = tab.id;
  const badge = (state, text) => chrome.scripting.executeScript({ target: { tabId }, func: pageBadge, args: [state, text] }).catch(() => {});
  await badge('working', 'jobfilter uploads: working');
  await chrome.scripting.executeScript({ target: { tabId }, func: pageIdle, args: [1500, 10000] }).catch(() => {});
  const check = await reportToApp(entry, { check: true, id: pkg.id });
  if (!check || check.allowed !== true) {
    await badge('done', 'jobfilter uploads: done\nerror: ' + (check && check.reason || 'quality check unavailable'));
    return;
  }
  let fields = [];
  try { fields = await JFCore.fillTab(tab, pkg, data, null, { uploadsOnly: true }); }
  catch (error) { await badge('done', `jobfilter uploads: done\nerror: ${String(error && error.message || error).slice(0, 160)}`); return; }
  const label = (field) => String(field.label || 'upload field').replace(/[\s*]+$/, '').slice(0, 80);
  const names = (field) => (field.status === 'kept' ? (field.selectedFiles || field.autoFiles || [])
    : String(field.value || '').split('\n')[0].split(', ').map((name) => name.trim()).filter(Boolean));
  const report = fields.filter((field) => field.kind === 'file' && !field.uploadWarning).map((field) => {
    const ok = ['attached', 'kept', 'unconfirmed'].includes(field.status);
    const left = String(field.value || '').split('\n').slice(1).join(' ').trim();
    // A field with nothing meant for it (an optional "Weitere Dokumente" when no file is left) is not a failed upload
    // (send rehearsal 2026-12-13: it kept a confirmed send from counting).
    const nothing = !ok && field.status === 'manual' && !String(field.value || '').trim();
    const filled = field.status === 'attached' || (field.status === 'kept' && field.filled);
    return { field: label(field), field_id: field.uid, kind: field.key || 'generic',
      required: Boolean(field.required), filled, files: ok ? names(field) : [], status: field.status, nothing,
      why: ok ? left : nothing ? 'nothing to attach here' : (String(field.value || '').trim() || field.status).slice(0, 200) };
  });
  const notes = fields.filter((field) => field.uploadWarning).map((field) => String(field.value || '').slice(0, 200));
  const empty = report.filter((item) => item.required && !item.filled).map((item) => item.field);
  const lines = report.length ? report.map((item) => (item.files.length ? `${item.field}: ${item.files.join(', ')}${item.why ? ` (${item.why})` : ''}`
    : `${item.field}: empty (${item.why})`)) : ['no file field on this page'];
  await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: watchFiles }).catch(() => {});
  await reportToApp(entry, { id: pkg.id, page, inventory: true, uploads: report, empty, notes });
  await badge('done', ['jobfilter uploads: done', ...lines, ...notes].join('\n'));
  entry.done[page] = true;
  if (report.some((item) => item.files.length)) entry.uploaded = true;   // this tab holds the job's form
  // The form, not Claude's empty "New Tab", is what the person sees first in the job's window (2026-12-18).
  if (entry.uploaded) chrome.tabs.update(tabId, { active: true }).catch(() => {});
  await saveEntry(tabId, entry);
}

// Sent: the tab that held the job's form shows the employer's confirmation ("Vielen Dank für Ihre Bewerbung", "Wir
// haben Ihre Bewerbung erhalten"): the app records the job as sent with that text and the tab closes (Farzad,
// 2026-12-18). Looked at when a page of such a tab loads and every 30 seconds (a confirmation without a new page).
const SENT = /(?:vielen dank|danke)(?: dir| ihnen)? f(?:ü|ue)r (?:ihre|deine) bewerbung|(?:wir haben|haben wir) (?:ihre|deine) bewerbung (?:erhalten|bekommen)|(?:ihre|deine) bewerbung (?:wurde |ist )?(?:erfolgreich )?(?:versendet|verschickt|eingegangen|übermittelt|uebermittelt|abgeschickt|gesendet|eingereicht)|bewerbung erfolgreich (?:versendet|gesendet|eingereicht|übermittelt)|thank you for (?:applying|your application)|(?:your )?application (?:has been|was) (?:successfully )?(?:submitted|received|sent)|we(?:'ve| have) received your application/i;
async function checkSent(tabId) {
  const entry = (await tabsState())[tabId];
  if (!entry || !entry.id || !entry.uploaded || entry.sentSeen) return;
  let seen = null;
  try {
    const [found] = await chrome.scripting.executeScript({ target: { tabId }, func: () => {
      const visible = Array.from(document.querySelectorAll('input[type="file"], button[type="submit"], input[type="submit"]'))
        .filter((el) => el.offsetParent !== null).length;
      // A press on a send-like button or a form submit in this tab is told to the worker once per page.
      if (!window.__jfPressWatch) {
        window.__jfPressWatch = true;
        const tell = () => { try { chrome.runtime.sendMessage({ type: 'jf-send-press' }); } catch (error) { /* gone */ } };
        document.addEventListener('submit', tell, true);
        document.addEventListener('click', (event) => {
          const el = event.target && event.target.closest ? event.target.closest('button, input[type="submit"], [role="button"], a') : null;
          const text = el ? `${el.innerText || ''} ${el.value || ''} ${el.getAttribute('aria-label') || ''}`.toLowerCase() : '';
          if (/absenden|abschicken|senden|einreichen|bewerbung|bewerben|submit|send|apply|finish|fertig|abschlie/.test(text)) tell();
        }, true);
      }
      return { text: `${document.title}\n${String(document.body ? document.body.innerText : '').slice(0, 5000)}`, visible };
    } });
    seen = found && found.result;
  } catch (error) { return; }
  if (!seen) return;
  const match = SENT.exec(seen.text);
  // Release 11 (Codex review of release 10): a thank-you sentence alone proves nothing. Needed, in this order: the
  // job's form seen in this tab (its controls visible) without that sentence; a press on a send button here in the
  // last 30 minutes; then the sentence on a page where no upload or send control is left.
  if (seen.visible > 0) {
    if (!entry.formSeen || entry.thanksAtForm !== Boolean(match)) {
      entry.formSeen = true;
      entry.thanksAtForm = Boolean(match);
      await saveEntry(tabId, entry);
    }
    return;
  }
  const pressed = Date.now() - Number(entry.pressedAt || 0) <= 30 * 60 * 1000;
  if (!match || !entry.formSeen || entry.thanksAtForm || !pressed) return;
  const tab = await chrome.tabs.get(tabId).catch(() => null);
  if (!tab) return;
  entry.sentSeen = true;
  entry.sentUrl = tab.url || '';
  await saveEntry(tabId, entry);
  const line = seen.text.split('\n').find((text) => SENT.test(text)) || match[0];
  await reportToApp(entry, { id: entry.id, sent_seen: true, evidence: 'form+press+new confirmation',
    confirmation: line.trim().slice(0, 250), page: tab.url || '' });
  setTimeout(() => closeSent(tabId, entry.id).catch(() => {}), 4000);
}

// The sent job's tab closes (Farzad, 2026-12-18). Release 11 (Codex review of release 10): checked again at the
// moment of closing: the tab is still this job's and still on the confirmation page. Its window closes with it only
// when every other tab there is an empty new tab; a tab of the app, of another job or of anything else keeps the
// window open, and only the sent tab closes.
async function closeSent(tabId, jobId) {
  const tab = await chrome.tabs.get(tabId);
  const tabs = await tabsState();
  const entry = tabs[tabId];
  if (!entry || entry.id !== jobId || !entry.sentSeen || (tab.url || '') !== entry.sentUrl) return;
  const others = (await chrome.tabs.query({ windowId: tab.windowId })).filter((item) => item.id !== tabId);
  const empty = (item) => !tabs[item.id] && /^(?:chrome:\/\/newtab|about:blank|chrome:\/\/new-tab-page)/.test(item.url || item.pendingUrl || '');
  if (others.length && others.every(empty)) await chrome.windows.remove(tab.windowId);
  else await chrome.tabs.remove(tabId);
}
chrome.alarms.create('jf-sent', { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name !== 'jf-sent') return;
  const tabs = await tabsState();
  for (const tabId of Object.keys(tabs)) if (tabs[tabId] && tabs[tabId].uploaded && !tabs[tabId].sentSeen) checkSent(Number(tabId));
});

async function missingPackage(tab, entry, page) {
  entry.missing = entry.missing || {};
  if (entry.missing[page]) return;
  entry.missing[page] = true;
  await saveEntry(tab.id, entry);
  const why = `job ${entry.id} is not in the extension data`;
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: pageBadge, args: ['done', `jobfilter uploads: done\nerror: ${why}`] }).catch(() => {});
  await reportToApp(entry, { id: entry.id, page: String(tab.url || '').split(/[?#]/)[0], uploads: [], empty: [why], notes: [] });
}

// The one call of this extension outside itself: to the jobfilter app on this computer (127.0.0.1), never elsewhere.
async function reportToApp(entry, body) {
  const app = entry.app || await session('appOrigin', '');
  if (!app || !/^http:\/\/(?:127\.0\.0\.1|localhost):\d+$/.test(app)) return;
  return fetch(`${app}/ext/upload-report`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-JF-Ext': '1' },
    body: JSON.stringify(body) }).then(response => body.check && response.ok ? response.json() : null)
    .catch(() => null);
}

async function onContact(tabId, found) {
  const entry = (await tabsState())[tabId];
  if (!entry || entry.contactSent) return;
  entry.contactSent = true;
  if (found.link && !found.email) {
    // The employer's own form: open it in this tab, where it is filled as usual.
    Object.assign(entry, { hops: 0, done: {}, asked: {}, questions: {} });
    await saveEntry(tabId, entry);
    toApp({ action: 'contact', id: entry.id, email: '', link: found.link });
    chrome.tabs.update(tabId, { url: found.link });
    return;
  }
  await saveEntry(tabId, entry);
  toApp({ action: 'contact', id: entry.id, email: found.email || '', link: found.link || '' });
}

const pendingFileScan = new Set();
const pendingLoad = new Set();   // a page that loaded again while this extension was still busy with it
// True for a document this extension has not worked on yet: the page was loaded again (fix of 2026-12-17: declining
// the cookies reloaded an employer's form, the files were gone and never attached again).
async function freshDocument(tabId) {
  try {
    const [found] = await chrome.scripting.executeScript({ target: { tabId }, func: () => !window.__jfFileWatcher });
    return Boolean(found && found.result);
  } catch (error) { return false; }
}
async function handle(tabId, attempt = 0, refill = false, documentsReady = false) {
  if (busy.has(tabId)) {
    if (documentsReady) pendingFileScan.add(tabId);
    else if (!refill) pendingLoad.add(tabId);
    return null;
  }
  busy.add(tabId);
  let retry = false;
  let filled = null;
  const dataAt = Date.now();
  try {
    const { auto } = await chrome.storage.local.get({ auto: true });
    if (!auto) return;
    const tab = await chrome.tabs.get(tabId);
    if (!/^https?:/.test(tab.url || '')) return;
    const host = hostOf(tab.url);
    const go = GO.exec(tab.url || '');
    if (go) {
      await bindGo(tabId, tab.url, go[1]);
      return;
    }
    let entry = (await tabsState())[tabId] || await boundByReferrer(tabId) || await boundByGroup(tab);
    if (documentsReady && entry) {
      entry.done = {}; entry.asked = {}; entry.fieldSets = {};
    } else if (refill && entry && Date.now() - Number(entry.lastRefill || 0) < 5000) return;
    if (refill && entry) entry.lastRefill = Date.now();
    const current = await session('current', '');
    if (!entry) {
      const hosts = await knownHosts();
      const packageHost = hosts.some((known) => host === known || host.endsWith(`.${known}`));
      if (!packageHost && !(current && JF.looksLikeApplication(tab.url, tab.title))) return;
    }
    const data = await JFCore.loadData();
    const { remembered = {} } = await chrome.storage.local.get({ remembered: {} });
    const page = strip(tab.url);
    // Keep an ad's package when the person follows its Apply link during keyword review.
    const reviewing = entry && data.packages.find((p) => p.id === entry.id && p.keywords_pending);
    const choice = entry && entry.bound ? { pkg: data.packages.find((p) => p.id === entry.id) || null }
      : JF.pickPackage(data.packages, tab.url, tab.title, reviewing ? entry.id : current, remembered);
    if (choice.pkg && (!entry || entry.id !== choice.pkg.id)) {
      entry = { id: choice.pkg.id, hops: 0, done: {}, asked: {}, questions: {}, fieldSets: {}, bound: Boolean(entry && entry.bound), app: entry && entry.app };
    } else if (!choice.pkg && (!entry || (current && entry.id !== current))) {
      return;
    }
    const pkg = entry && data.packages.find((p) => p.id === entry.id);
    if (!pkg && entry && entry.bound && data.mode === 'uploads') {
      // Fault of 2026-12-13 (yourfirm.de, HQ run 15:12): the tab was opened for a job that the extension's data did not
      // hold, and nothing showed. Say so on the page, for Claude, and to the app, once per page.
      await missingPackage(tab, entry, page);
      return;
    }
    if (pkg && data.mode === 'uploads' && entry.done[page] && !refill && await freshDocument(tabId)) delete entry.done[page];
    if (!pkg || (entry.done[page] && !refill)) return;
    entry.asked = entry.asked || {};
    entry.questions = entry.questions || {};
    entry.fieldSets = entry.fieldSets || {};
    if (data.mode === 'uploads') {
      await uploadsOnly(tab, entry, pkg, data, page);
      return;
    }
    const look = await JFCore.inspect(tabId);
    const step = JF.decide(look, { hops: entry.hops, host: new URL(tab.url).hostname,
      follow: !pkg.keywords_pending && Boolean(data.form && data.form.follow_apply_links) });
    const who = `${pkg.employer}: ${pkg.title}`.slice(0, 90);
    if (step.action === 'fill') {
      delete entry.hint;
      entry.maps = entry.maps || {};
      const fields = await JFCore.fillTab(tab, pkg, data, entry.maps[page] || null);
      // Knock-out questions the person has a stored answer for (salary, notice period, work permit, relocation, degree)
      // are written at once (Farzad, 2026-12-08: the form should be filled); the panel lists them under "check". Without
      // a stored answer they stay with the person.
      for (const field of fields) {
        if (field.status !== 'knockout' || !field.value) continue;
        const match = /^f(\d+)-(.+)$/.exec(String(field.uid || ''));
        if (!match) continue;
        try {
          const [written] = await JFCore.inPage({ tabId: tab.id, frameIds: [Number(match[1])] },
            (id, label, value) => window.__jfFiller.setAnswer(id, label, value), [match[2], String(field.label || ''), String(field.value)]);
          if (written && written.result && written.result.status === 'filled') field.status = 'filled';
        } catch (error) { /* the person answers it */ }
      }
      const fieldSet = fields.filter((field) => !field.uploadWarning)
        .map((field) => `${field.frameId}:${field.kind}:${String(field.label || '').toLowerCase().replace(/\s+/g, ' ').trim()}`)
        .sort().join('|');
      if (refill && entry.fieldSets[page] === fieldSet) {
        entry.done[page] = true;
        await saveEntry(tabId, entry);
        return;
      }
      entry.fieldSets[page] = fieldSet;
      const bundle = JFCore.fillMessages(tab, pkg, fields, look, entry.questions[page] || []);
      const sum = bundle.summary;
      entry.done[page] = true;
      const yours = bundle.yours;
      // Form agent (setting form_agent): the fields the rules do not know go to the app first (its stored mapping, or
      // one Claude Haiku request after "Ich bewerbe mich"); the open questions follow with its answer (applyMapping).
      const ask = data.form && data.form.agent ? await JFCore.unmapped(tabId, fields, entry.maps[page] || {}) : [];
      if (ask.length) {
        bundle.messages.slice(0, 2).forEach((message) => toApp(message));
        toApp({ action: 'map-fields', origin: 'automatic', id: pkg.id, tabId, pageKey: JF.pageKey(tab.url), portal: JFCore.portalOf(fields), host, fields: ask });
      } else {
        bundle.messages.forEach((message) => toApp(message));
        entry.questions[page] = bundle.seen;
      }
      filled = { fields, pkg };
      toPanel(tabId, pkg, fields);
      if (!refill) {
        const uploadWarning = bundle.messages[0].upload_warning ? ` ${bundle.messages[0].upload_warning}.` : '';
        notice(tabId, sum.open || look.password ? 'Form filled, needs you' : 'Form ready for your check',
          `${who}\n${sum.filled} field(s) filled, ${sum.attached} upload(s) attached.${uploadWarning} Yours: ${yours.concat('final check', 'submit').join(', ')}.`, pkg.id);
      } else if (sum.filled + sum.attached > 0 && Date.now() - (entry.lastMore || 0) >= 30000) {
        entry.lastMore = Date.now();
        notice(tabId, 'More fields filled', `${who}\nCheck the newly revealed fields before you submit.`);
      }
      await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: watchFields });
      // The employer page's own "upload successful" banner (HelloFresh: "Hooray! Your Cover Letter has been
      // successfully uploaded.") is closed as soon as it appears (Farzad, 2026-12-08).
      await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, func: closeUploadBanners }).catch(() => {});
    } else if (step.action === 'button') {
      // A button "Bewerben" opens the form on this page: the panel says so, and the form is filled when it appears
      // (watchFields reports new fields). The extension never clicks (Forms fix, HQ 2026-12-12).
      entry.hint = step.reason;
      entry.asked[page] = true;
      await saveEntry(tabId, entry);
      chrome.runtime.sendMessage({ type: 'jf-panel-hint', payload: { tabId, text: step.reason } }).catch(() => {});
      toApp({ action: 'form-state', id: pkg.id, state: 'needs', reason: step.reason });
      await chrome.scripting.executeScript({ target: { tabId }, func: watchFields });
      return;
    } else if (step.action === 'read') {
      // An ad page: nothing happens until the person clicks "Apply"; no pop-up.
      entry.asked[page] = true;
      await saveEntry(tabId, entry);
      return;
    } else if (step.action === 'follow') {
      entry.hops += 1;
      await saveEntry(tabId, entry);
      await chrome.tabs.update(tabId, { url: step.url });
      return;
    } else if (isAfa(host)) {
      // The way to apply appears only after the CAPTCHA: watch for it and hand it to jobfilter.
      await chrome.scripting.executeScript({ target: { tabId }, func: watchContact });
      if (!entry.asked[page]) {
        entry.asked[page] = true;
        toApp({ action: 'form-state', id: pkg.id, state: 'needs', reason: 'CAPTCHA' });
        notice(tabId, 'Arbeitsagentur: solve the CAPTCHA once',
          `${who}\nShow the contact details with the CAPTCHA. jobfilter then reads the e-mail address or link and prepares the application.`);
      }
    } else if (attempt < RETRY_MS.length && !entry.asked[page]) {
      retry = true;  // the form may still be loading
    } else if (!entry.asked[page]) {
      entry.asked[page] = true;  // said once; the page is looked at again whenever it reloads
      toApp({ action: 'form-state', id: pkg.id, state: 'needs', reason: step.reason });
      notice(tabId, 'jobfilter needs you', `${who}\n${step.reason}`);
    }
    await saveEntry(tabId, entry);
  } catch (error) {
    /* pages the browser protects (store, settings) cannot be read: nothing to do */
  } finally {
    busy.delete(tabId);
    if (pendingFileScan.delete(tabId)) { pendingLoad.delete(tabId); handle(tabId, 0, true, true).catch(() => {}); }
    else if (pendingLoad.delete(tabId)) handle(tabId).catch(() => {});
  }
  if (retry) { await sleep(RETRY_MS[attempt]); return handle(tabId, attempt + 1); }
  // The letter became ready while this fill ran on older data: fill once more, now with the letter.
  const entry = (await tabsState())[tabId];
  if (filled && entry && Number((await session('letterReady', {}))[entry.id] || 0) >= dataAt) letterRefill(tabId, 'letter-ready');
  return filled;
}

// Waits while the tab is being filled (a refill never gets lost), then fills it again with the newest data.
async function letterRefill(tabId, action) {
  for (let waited = 0; busy.has(tabId) && waited < 60000; waited += 300) await sleep(300);
  await chrome.runtime.sendMessage({type:'jf-panel-refilling', tabId}).catch(() => {});
  const result = await handle(tabId, 0, true, true);
  if (action === 'letter-ready') reportLetter(tabId, result);
}

// What happened to the cover letter, in plain words: the notification says it, the panel and the app show the fields.
async function reportLetter(tabId, result) {
  const report = JF.letterReport(result ? result.fields : null, result ? result.pkg : null);
  notice(tabId, report.title, report.message);
}

// The panel shows the fields of a fill the background worker did, when it shows that tab.
function toPanel(tabId, pkg, fields) {
  const slim = fields.map((field) => ({ ...field, value: String(field.value || '').slice(0, 400), options: (field.options || []).slice(0, 60) }));
  chrome.runtime.sendMessage({ type: 'jf-panel-fill', payload: { tabId, id: pkg.id, pkg, fields: slim } }).catch(() => {});
}

chrome.tabs.onUpdated.addListener((tabId, info) => {
  const go = GO.exec(info.url || '');
  if (go) bindGo(tabId, info.url, go[1]);
  if (info.status === 'complete') {
    handle(tabId);
    setTimeout(() => checkSent(tabId), 2000);
    // The tab can join Claude's tab group a moment after its page is complete: looked at once more, a no-op when done.
    setTimeout(async () => { if (!(await tabsState())[tabId]) handle(tabId); }, 2500);
  }
});
// A form that opens in a new tab keeps the application of the tab it came from.
chrome.tabs.onCreated.addListener(async (tab) => {
  if (!tab.openerTabId) return;
  const parent = (await tabsState())[tab.openerTabId];
  if (parent) await saveEntry(tab.id, { id: parent.id, hops: parent.hops, done: {}, asked: {}, questions: {}, fieldSets: {},
    bound: Boolean(parent.bound), boundAt: parent.boundAt, app: parent.app });
});
chrome.tabs.onRemoved.addListener((tabId) => { saveEntry(tabId, null); });


