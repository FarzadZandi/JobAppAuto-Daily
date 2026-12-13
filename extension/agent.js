// jobfilter form agent (setting form_agent, Form Agent chat 2026-11-29), page part.
// For the fields the rules do not recognise: a short digest (label, type, options, section, required) made of the
// page's own text, never a value of the person, and an identity per field that stays the same when the form is
// opened again (the key of its stored mapping). Local only: no network, nothing written, never a click.
// Needs filler.js first.
(() => {
  if (window.__jfAgent && window.__jfAgent.version === 1) return;
  const I = window.__jfFiller && window.__jfFiller.internals;
  if (!I) return;

  const FOLLOWING = 4; // Node.DOCUMENT_POSITION_FOLLOWING
  const LIMIT = 12; // digest records per frame: one request per form stays small
  const clean = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  const cut = (text, limit) => clean(text).slice(0, limit).trim();
  // Normalised words: umlauts folded, symbols such as * ✱ ? removed.
  const words = (text) => I.norm(text).replace(/[^\p{L}\p{N}\s/&.+#'-]/gu, ' ').replace(/\s+/g, ' ').trim();

  // Never in a digest and never mapped: consent and declarations, CAPTCHA and passwords, and the questions only the
  // person answers (gender, origin, disability, health, religion, criminal record and the like).
  const NEVER = /captcha|passwor[dt]|kennwort|sicherheitscode|security code|verification code|bestaetigungscode|einwillig|\bwillige\b|zustimm|datenschutz|privacy|consent|\bterms\b|\bagb\b|bedingungen|i agree|ich stimme|ich bestaetige|i confirm|i certify|declaration|erklaerung|acknowledg|gender|geschlecht|pronoun|\brace\b|ethnic|hispanic|latino|veteran|disab|behinder|accommodation|sexual|orientation|religio|konfession|criminal|convicted|felony|vorstraf|straftat|marital|familienstand|pregnan|schwanger|gesundheit|\bhealth\b|gewerkschaft|\bunion\b|\bage\b|\balter\b/;
  // Options that make a choice a gender question, whatever its label says ("Please select": Female, Male).
  const NEVER_OPTION = /^(?:male|female|maennlich|weiblich|divers|diverse|non ?binary|nonbinary)$/;
  // Placeholder options ("Select One", "Bitte wählen"): no answer, never part of the digest.
  const PLACEHOLDER = /^(?:-+|\.+|select(?: one| an? \w+)?|please (?:select|choose)(?: \w+){0,3}|choose(?: an? \w+)?(?: answer)?|make a selection|bitte (?:aus)?waehlen|auswaehlen|waehlen sie(?: \w+){0,2}|keine auswahl|none selected)$/;
  // A label that names only a part of a question ("Month" of a date, "Details"): the group around it says more.
  const PART = /^(?:month|day|year|monat|tag|jahr|mm|dd|yyyy|yy|tt|jjjj|jj|from|to|von|bis|start|end|beginn|ende|details?|other|sonstiges?|weitere[rs]?|please select|select|choose|bitte (?:aus)?waehlen|text|value|answer|antwort|eingabe|input)$/;
  const HINT = /^(?:mm|dd|yyyy|yy|tt|jjjj|jj|mm\/yyyy|mm\/jjjj|optional|required|pflicht(?:feld)?|\*)$/;
  const CONTROLS = 'input:not([type="hidden"]), select, textarea';

  const technical = (el) => clean(I.technicalText(el));
  const isTechnical = (el, text) => Boolean(text) && clean(text) === technical(el);
  const shortText = (node, limit = 80) => { const text = clean(node && (node.innerText || node.textContent)); return text.length <= limit ? text : ''; };

  // The nearest heading before the control that names a part of the form ("Education", "Questions"). A heading that
  // is a question ("Are you willing to relocate?") belongs to another field and is skipped; so is a legend of a
  // fieldset the control is not in.
  const sectionTitle = (el) => {
    let node = el.parentElement;
    for (let depth = 0; depth < 14 && node && node !== document.documentElement; depth += 1, node = node.parentElement) {
      const own = node.tagName === 'FIELDSET' ? node.querySelector(':scope > legend') : null;
      const before = Array.from(node.querySelectorAll('h1, h2, h3, h4, h5, [role="heading"]'))
        .filter((heading) => !heading.contains(el) && (heading.compareDocumentPosition(el) & FOLLOWING))
        .map((heading) => clean(heading.textContent)).filter((text) => text && text.length <= 60 && !/\?\s*$/.test(text));
      if (before.length) return cut(before[before.length - 1], 60);
      const legend = own && clean(own.textContent);
      if (legend && legend.length <= 60 && !/\?\s*$/.test(legend)) return cut(legend, 60);
    }
    return '';
  };

  // The label of the small group around a control whose own label is missing or names only a part: "Date
  // Available" around the inputs Month, Day and Year, "Field of Study" above a catalogue input.
  const groupText = (el) => {
    let node = el.parentElement;
    for (let depth = 0; depth < 8 && node && node !== document.body; depth += 1, node = node.parentElement) {
      const controls = Array.from(node.querySelectorAll(CONTROLS)).filter((item) => I.visible(item));
      if (controls.length > 4) break;
      const labelled = (node.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)
        .map((id) => document.getElementById(id)).filter(Boolean).map((item) => shortText(item, 80)).join(' ');
      if (labelled && !HINT.test(words(labelled))) return cut(labelled, 80);
      const before = (item) => !item.contains(el) && !item.querySelector(CONTROLS) && (item.compareDocumentPosition(el) & FOLLOWING);
      const useful = (text) => text.length >= 2 && !HINT.test(words(text)) && !PART.test(words(text));
      // A label of another control (label for="...") is never this control's group.
      const leads = Array.from(node.querySelectorAll('label, legend, [class*="label" i], [data-automation-id*="label" i]'))
        .filter((item) => before(item) && !(item.htmlFor && item.htmlFor !== el.id && document.getElementById(item.htmlFor)))
        .map((item) => shortText(item, 80)).filter(useful);
      if (leads.length) return cut(leads[leads.length - 1], 80);
      // A plain text block in front of the control ("<div>Field of Study</div>" above a catalogue input).
      const plain = Array.from(node.children).filter((child) => before(child) && /^(?:DIV|SPAN|P|STRONG|B|H4|H5|H6)$/.test(child.tagName))
        .map((child) => shortText(child, 60)).filter(useful);
      if (plain.length) return cut(plain[plain.length - 1], 80);
    }
    return '';
  };

  const typeOf = (el, field) => {
    if (field.kind === 'radio') return 'radio';
    if (field.kind === 'file') return 'file';
    if (field.kind === 'textarea') return 'textarea';
    if (field.kind === 'select') return el.tagName === 'SELECT' ? 'select' : 'combobox';
    if (el.getAttribute('role') === 'combobox' || field.custom) return 'combobox';
    const type = (el.type || '').toLowerCase();
    return ['email', 'tel', 'url', 'number', 'date', 'month'].includes(type) ? type : 'text';
  };

  const optionsOf = (el, field) => {
    let texts = [];
    if (el.tagName === 'SELECT') {
      texts = Array.from(el.options).filter((option) => option.value !== '' || !PLACEHOLDER.test(words(option.text)))
        .map((option) => clean(option.text));
    } else if (field.kind === 'radio') texts = (field.options || []).map(clean);
    texts = texts.filter((text) => text && !PLACEHOLDER.test(words(text)));
    return { options: texts.slice(0, 8).map((text) => cut(text, 40)), more: Math.max(0, texts.length - 8), all: texts };
  };

  // What the digest says about one field: the page's own text only.
  const partsOf = (el, field) => {
    const { options, more, all } = optionsOf(el, field);
    let label = field.kind === 'radio' ? clean(field.label)
      : (I.labelTexts(el).find((text) => !isTechnical(el, text)) || '');
    // A label element around a select also holds its option texts: they are no part of the label.
    if (field.kind === 'select' && label) {
      for (const text of [...all].reverse()) if (text && label.endsWith(text)) label = clean(label.slice(0, -text.length));
      const placeholder = el.tagName === 'SELECT' && el.options.length ? clean(el.options[0].text) : '';
      if (placeholder && label.endsWith(placeholder)) label = clean(label.slice(0, -placeholder.length));
    }
    if (field.kind === 'radio' && isTechnical(el, label)) label = '';
    // The required marker is a field of its own in the digest: "Date Available:*" is "Date Available".
    const bare = (text) => clean(text).replace(/[\s:*✱]+$/, '');
    label = bare(label);
    let group = '';
    if (!label || PART.test(words(label))) group = bare(groupText(el));
    if (group && words(group) === words(label)) group = '';
    // Only a technical name: its row numbers change from visit to visit (education-23--prompt-input).
    if (!label && !group) label = (field.kind === 'radio' ? (el.getAttribute('name') || '') : technical(el)).replace(/[_\-.\[\]]+/g, ' ');
    return {
      label: cut(label, 120), group: cut(group, 80), type: typeOf(el, field), options, more,
      section: sectionTitle(el), required: Boolean(field.required),
    };
  };

  // The same field gets the same identity on every visit: words only, row numbers left out.
  const identity = (parts) => [parts.label, parts.group, parts.type, parts.section, (parts.options || []).join('/')]
    .map((text) => words(text).replace(/\d{2,}/g, '#')).join('|').slice(0, 300);

  const neverControl = (el, field) => {
    if (field.kind === 'checkbox' || (el.type || '').toLowerCase() === 'password') return true;
    // A picker that is open (search results of a dropdown) is no field of the form.
    if (el.closest('[role="listbox"], [role="menu"], [role="option"], [role="tree"]')) return true;
    return Boolean(el.closest('.g-recaptcha, .h-captcha, [class*="captcha" i], [id*="captcha" i]'));
  };
  // A section of voluntary questions (U.S. equal opportunity, self-identification): every field of it is the person's.
  const VOLUNTARY = /equal (?:employment )?opportunit|\beeo\b|voluntary (?:disclosure|self)|self ?identif|freiwillige angaben/;
  const neverText = (parts, el) => NEVER.test(words(`${parts.label} ${parts.group} ${technical(el)}`))
    || VOLUNTARY.test(words(parts.section)) || (parts.options || []).some((text) => NEVER_OPTION.test(words(text)));

  // ---- Knock-out questions -------------------------------------------------------------------------------------
  // Work permit, salary floor, degree, years of experience, notice period, relocation: found by rules on the page's
  // own text, never by a model. With the agent on they wait for the person in the panel before any answer is written,
  // and they never go into a digest (idea from career-ops: a knock-out scan before any answer; rules only).
  const KNOCKOUT = [
    ['work_permit', /arbeitserlaubnis|arbeitsberechtigung|aufenthalts(?:titel|erlaubnis|genehmigung)|\bvisum\b|\bvisa\b|sponsor|work permit|work authori[sz]ation|authori[sz]ed to work|eligible to work|right to work|legally (?:allowed|entitled|permitted|authori[sz]ed) to work|staatsbuergerschaft|citizenship|immigration/],
    ['salary', /gehalt|salary|verguetung|compensation|jahresbrutto|bruttojahres|einkommen|\blohn\b|pay (?:expectation|range|requirement)|desired pay|stundenlohn|stundensatz|hourly (?:rate|wage)|tagessatz|verdienen/],
    ['degree', /(?:abgeschlossene[nrs]?|completed|have you (?:completed|earned|obtained)|do you (?:have|hold|possess)|haben sie|verfuegen sie (?:ueber)?|besitzen sie).{0,60}(?:studium|hochschul|degree|bachelor|master|diplom|promotion|phd|doctorate|abschluss)|(?:hoechste[nrsm]?|highest).{0,30}(?:abschluss|bildung|degree|education|qualification)|(?:degree|abschluss|studium) in\b|required degree/],
    ['years', /(?:how many|wie viele|anzahl).{0,40}(?:years|jahre)|years? of (?:professional |relevant |work )?experience|jahre(?:n)? (?:berufs|praxis)?erfahrung|(?:berufs|praxis)erfahrung.{0,20}jahren|erfahrung in jahren|at least \d+ years|mindestens \d+ jahre/],
    ['notice_period', /kuendigungsfrist|notice period|\bnotice\b|freistellung/],
    ['relocation', /relocat|umzug|umzieh|umzugsbereit|willing to move|bereit.{0,40}(?:umzuziehen|zu ziehen)|standortwechsel|wohnortwechsel/],
  ];
  // Keys the rules give such a field count as well.
  const KEY_TOPIC = { salary: 'salary', hourly_rate: 'salary', work_authorisation_text: 'work_permit', notice_period: 'notice_period',
    highest_education: 'degree', relocation: 'relocation' };
  // The person's own stored answer to show next to a knock-out question (never written on its own).
  const TOPIC_KEY = { work_permit: 'work_authorisation_text', salary: 'salary', degree: 'highest_education', notice_period: 'notice_period',
    relocation: 'relocation', years: '' };
  const knockout = (field, el = null) => {
    if (!field || field.source === 'cv' || !['text', 'textarea', 'select', 'radio'].includes(field.kind)) return '';
    if (KEY_TOPIC[field.key]) return KEY_TOPIC[field.key];
    const element = el || I.registry.get(field.id);
    const parts = element ? partsOf(element, field) : { label: field.label || '', group: '' };
    const text = words(`${parts.label} ${parts.group}`);
    for (const [topic, pattern] of KNOCKOUT) if (pattern.test(text)) return topic;
    return '';
  };
  // A knock-out question on the page gets a dashed outline: the person sees which fields wait for them.
  const markKnockout = (field) => {
    const el = I.registry.get(field.id);
    if (el) { el.style.outline = '2px dashed #b04a00'; el.style.outlineOffset = '1px'; }
  };

  // ---- Checkboxes on portals that may show a CAPTCHA when one is ticked ------------------------------------------
  // Lever (career-ops: ticking its boxes can trigger a CAPTCHA) and any page that shows a CAPTCHA widget: no checkbox is
  // ticked there, not even "I currently work here" of a CV entry; they stay with the person. With the agent on or off
  // (filler.js asks this check in every extended fill; HQ 2026-11-30, general from Release).
  const captchaRisk = () => /(?:^|\.)lever\.co$/i.test(location.hostname)
    || Boolean(document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey]'));

  // The fields a fill left unrecognised: open text and choice fields without a key, and uploads without a key that
  // got no file.
  const unrecognised = (field) => (field.status === 'unknown' && !field.key && ['text', 'textarea', 'select', 'radio'].includes(field.kind))
    || (field.kind === 'file' && !field.key && field.status === 'manual' && !field.filled && !field.manualOnly);

  // The digest of one frame: records in page order, the same field once, never more than LIMIT.
  const digest = (fields) => {
    const records = [];
    const skipped = { never: 0, same: 0, knockout: 0 };
    for (const field of fields || []) {
      if (!unrecognised(field)) continue;
      const el = I.registry.get(field.id);
      if (!el || !el.isConnected) continue;
      const parts = partsOf(el, field);
      if (neverControl(el, field) || neverText(parts, el)) { skipped.never += 1; continue; }
      if (knockout(field, el)) { skipped.knockout += 1; continue; }
      const id = identity(parts);
      const same = records.find((item) => item.identity === id);
      if (same) { same.ids.push(field.id); skipped.same += 1; continue; }
      // ids: the fields of this frame with this identity (for the panel); never sent to a model.
      records.push({ identity: id, ...parts, ids: [field.id] });
    }
    return { fields: records.slice(0, LIMIT), skipped, more: Math.max(0, records.length - LIMIT) };
  };

  // The identity of a control the way digest() gives it (used to find the field again for its stored mapping).
  const identityOf = (el, field) => identity(partsOf(el, field));

  // ---- The stored mapping (the app's answer to a digest): keys the extension fills itself --------------------
  // The same names as jobfilter/formagent.py KEYS: profile keys through the filler (data.json profile, with the
  // answer-bank facts the export put into it), one CV entry through entries.js, the package's files.
  const PROFILE_KEYS = new Set(['salutation', 'academic_title', 'first_name', 'last_name', 'full_name', 'email', 'phone',
    'street', 'house_number', 'street_full', 'postal_code', 'city', 'postal_city', 'address_full', 'country', 'nationality',
    'birth_date', 'birth_day', 'birth_month', 'birth_year', 'birth_place', 'linkedin', 'xing', 'github', 'website',
    'german_level', 'english_level', 'other_languages', 'start_date', 'start_day', 'start_month', 'start_year',
    'current_title', 'current_employer', 'current_employment', 'graduation_date', 'travel_willingness', 'driving_licence',
    'source', 'cover_letter_text']);
  const ENTRY_KEYS = {
    'work.title': ['work', 'job_title'], 'work.employer': ['work', 'company'], 'work.location': ['work', 'location'],
    'work.description': ['work', 'description'], 'education.school': ['education', 'school'],
    'education.degree': ['education', 'degree'], 'education.field': ['education', 'field'], 'education.grade': ['education', 'grade'],
    'language.name': ['language', 'language'], 'language.level': ['language', 'proficiency'], skill: ['skill', 'skill'],
  };
  const FILE_KEYS = new Set(['cv', 'letter', 'attachments', 'documents']);

  // The field shape describe() gives a control that is no radio button (entries.js has elements only).
  const fieldOf = (el) => {
    const labels = I.labelTexts(el);
    const type = (el.type || '').toLowerCase();
    const kind = el.tagName === 'SELECT' ? 'select' : (el.tagName === 'TEXTAREA' ? 'textarea'
      : ({ file: 'file', checkbox: 'checkbox', radio: 'radio' }[type] || 'text'));
    const custom = el.getAttribute('role') === 'combobox' || Boolean(el.getAttribute('aria-autocomplete'))
      || /suchen|aus der liste|search|select from/.test(I.norm(labels.join(' ')));
    return { kind, label: labels[0] || '', custom, required: false, options: [] };
  };

  // The stored key of a control, or null: never for a control the agent never maps, never for "ask".
  const mappedOf = (map, el, field) => {
    if (!map || !el) return null;
    const own = field || fieldOf(el);
    if (neverControl(el, own)) return null;
    const parts = partsOf(el, own);
    if (neverText(parts, el)) return null;
    const id = identity(parts);
    const item = map[id];
    if (!item || !item.key || item.key === 'ask') return null;
    return { key: String(item.key), by: String(item.by || 'store'), identity: id };
  };

  // For describe(): the profile key (or, for an upload, the file key) of a field the rules do not know.
  const profileKey = (map, el, field) => {
    const hit = mappedOf(map, el, field);
    if (!hit) return null;
    return (field.kind === 'file' ? FILE_KEYS.has(hit.key) : PROFILE_KEYS.has(hit.key)) ? hit : null;
  };

  // For entries.js: the CV entry part a control takes ({ kind, entryKey }), never for a radio button or a checkbox.
  const entryHint = (map, el) => {
    if (!['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName) || ['radio', 'checkbox', 'file'].includes((el.type || '').toLowerCase())) return null;
    const hit = mappedOf(map, el, null);
    const entry = hit && ENTRY_KEYS[hit.key];
    return entry ? { kind: entry[0], entryKey: entry[1], by: hit.by, identity: hit.identity } : null;
  };

  // When the person changes a mapping in the panel: a value the agent wrote itself is taken back, nothing else.
  const clearOwn = (id) => {
    const el = I.registry.get(id) || document.querySelector(`[data-jf-id="${id}"]`);
    if (!el || !el.isConnected || el.dataset.jfAgentValue === undefined) return false;
    if (String(el.value || '') !== el.dataset.jfAgentValue) return false;
    if (el.tagName === 'SELECT') { el.selectedIndex = 0; I.fire(el, ['input', 'change']); } else I.setText(el, '');
    el.style.outline = '';
    delete el.dataset.jfAgentValue;
    return true;
  };

  window.__jfAgent = {
    version: 1, LIMIT, digest, identityOf, partsOf, sectionTitle, groupText, unrecognised, neverControl, neverText,
    profileKey, entryHint, clearOwn, PROFILE_KEYS, ENTRY_KEYS, FILE_KEYS, knockout, markKnockout, TOPIC_KEY, captchaRisk,
  };
})();
