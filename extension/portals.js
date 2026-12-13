// jobfilter: portal adapters for the extended form filling (setting extended_form_filling).
// Contract, one small object per portal:
//   detect()            -> { confidence, evidence } or null: is this page from the portal?
//   describe()          -> { stage, label, step, steps, wall, notes }: where in the portal's flow the page is; wall
//                          (optional) is a wall the portal knows itself, e.g. an e-mailed passcode; skip (optional)
//                          lists controls that are no fields, e.g. the month and year of a calendar
//   fill(profile, extra, context) -> field results (filler.js and entries.js do the work; the adapter only
//                          adds what is special: walls left alone, stages without fields, field hints)
//   verify(results)     -> the same results, checked again against the page after it re-rendered
//   fieldHints()        -> [{ key, name: RegExp } or { key, label: RegExp }]: profile keys for fields the rules miss
//   pageLang()          -> optional: the language of the form when the page declares another one
// The generic adapter serves every other page. An account or login wall is never filled: it goes to the person.
// Local only: no network, never a click on submit, save, sign-in or create-account controls. Needs filler.js first.
(() => {
  if (window.__jfPortals && window.__jfPortals.version === 1) return;
  const I = window.__jfFiller && window.__jfFiller.internals;
  if (!I) return;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clean = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  const words = (text) => I.norm(text).replace(/[^\p{L}\p{N}\s/&.+#'-]/gu, ' ').replace(/\s+/g, ' ').trim();
  const has = (selector) => { try { return Boolean(document.querySelector(selector)); } catch (error) { return false; } };
  const host = () => location.hostname.toLowerCase();
  const controls = () => I.allElements(document, 'input, select, textarea')
    .filter((el) => !['hidden', 'submit', 'button', 'reset', 'image'].includes((el.type || '').toLowerCase()) && I.visible(el) && !el.disabled);

  // ---- Account and login walls ----------------------------------------------------------------------------
  const CREATE = /create (?:an )?account|new account|register|registration|sign ?up|registrier|konto (?:erstellen|anlegen|eroeffnen)|benutzerkonto anlegen|neues passwort|new password|verify (?:new )?password|confirm password|re-?enter|passwort wiederholen|passwort bestaetigen/;
  const SIGN_IN = /sign ?in|log ?in|anmelden|einloggen|login|passwort vergessen|forgot (?:your )?password/;
  const VERIFY = /verify your (?:e-?mail|account)|confirm your e-?mail|bestaetigen sie ihre e-?mail|e-?mail(?:-adresse)? bestaetigen|verification (?:e-?mail|code)|bestaetigungs(?:code|link)/;

  // The smallest part of the page that holds every password field (and its e-mail field): the account part.
  const accountScope = (passwords) => {
    let scope = passwords[0].parentElement;
    while (scope && passwords.some((el) => !scope.contains(el))) scope = scope.parentElement;
    for (let depth = 0; scope && depth < 6 && scope !== document.body; depth += 1) {
      const parent = scope.parentElement;
      if (!parent || parent === document.body) break;
      const inside = controls().filter((el) => parent.contains(el) && el.type !== 'password');
      const heading = words((parent.querySelector('h1, h2, h3, legend, [role="heading"]') || {}).textContent || '');
      if (inside.length > 4 && !(CREATE.test(heading) || SIGN_IN.test(heading))) break;
      scope = parent;
      if (/^(?:FORM|SECTION|FIELDSET)$/.test(scope.tagName) || scope.getAttribute('role') === 'dialog') break;
    }
    return scope || document.body;
  };

  const accountWall = () => {
    const passwords = I.allElements(document, 'input[type="password"]').filter((el) => I.visible(el));
    const text = words(document.body ? document.body.innerText : '');
    if (!passwords.length) return VERIFY.test(text) && !controls().length ? { kind: 'verify_email', scope: document.body, page: true } : null;
    const scope = accountScope(passwords);
    // Two password fields or a "new password" field create an account; one password field signs in.
    const heading = words((scope.querySelector('h1, h2, h3, legend, [role="heading"]') || document.querySelector('h1, h2') || {}).textContent || '');
    const create = passwords.length > 1 || passwords.some((el) => /new-password/.test(el.getAttribute('autocomplete') || '')) || (CREATE.test(heading) && !SIGN_IN.test(heading));
    const kind = create ? 'create_account' : 'sign_in';
    const outside = controls().filter((el) => !scope.contains(el));
    return { kind, scope, page: outside.length === 0 };
  };

  const WALL_TEXT = {
    sign_in: 'Sign in yourself (jobfilter never types passwords); the form is filled once it opens',
    create_account: 'Create the account yourself (jobfilter never creates accounts or types passwords); fill again on the next page',
    verify_email: 'Confirm your e-mail address yourself, then sign in; the form is filled once it opens',
    verify_code: 'Type the code from the e-mail yourself (jobfilter never types codes or passwords); fill again on the next page',
  };
  const outside = (scope) => controls().filter((el) => !scope.contains(el)).length;

  // ---- Page language -----------------------------------------------------------------------------------------
  // Some portals declare <html lang="en"> around German labels (Personio): dates and answers follow the labels.
  const GERMAN_LABELS = /\b(?:vorname|nachname|anrede|telefon(?:nummer)?|e-?mail-?adresse|wohnort|strasse|postleitzahl|lebenslauf|anschreiben|gehaltsvorstellung|gehaltswunsch|verfuegbar ab|eintrittstermin|kuendigungsfrist|geburtsdatum|staatsangehoerigkeit|zeugnisse|anhaenge)\b/;
  const ENGLISH_LABELS = /\b(?:first name|last name|surname|phone|resume|cover letter|salary|start date|notice period|date of birth|nationality|city|country)\b/;
  const labelLanguage = () => {
    let german = 0;
    let english = 0;
    for (const el of controls()) {
      // The visible label only: technical field names are English on most portals.
      const technical = I.technicalText(el);
      const text = words(I.labelTexts(el).find((label) => label !== technical) || '');
      if (GERMAN_LABELS.test(text)) german += 1;
      if (ENGLISH_LABELS.test(text)) english += 1;
    }
    return german >= 2 && german > english * 2 ? 'de' : '';
  };
  const pageLanguage = (adapter) => {
    const own = adapter.pageLang ? adapter.pageLang() : '';
    if (own) return own;
    return /^de/i.test(document.documentElement.lang || '') ? '' : labelLanguage();
  };

  // ---- Generic adapter -------------------------------------------------------------------------------------
  const generic = {
    id: 'generic', name: 'Generic form',
    detect: () => ({ confidence: 0.1, evidence: ['no portal recognised'] }),
    describe: () => ({ stage: '', label: '', step: 0, steps: 0, notes: [] }),
    fieldHints: () => [],
  };

  // ---- Workday ---------------------------------------------------------------------------------------------
  const WORKDAY_STEPS = [
    ['my_information', /my information|meine informationen|personal information|persoenliche (?:daten|informationen)/],
    ['my_experience', /my experience|meine erfahrung|berufserfahrung und ausbildung|experience/],
    ['questions', /application questions|bewerbungsfragen|questions|fragen/],
    ['voluntary_disclosures', /voluntary disclosures|freiwillige angaben/],
    ['self_identify', /self identify|self-identify|selbstidentifikation/],
    ['review', /^review$|ueberpruefen|pruefen|zusammenfassung/],
  ];
  const workday = {
    id: 'workday', name: 'Workday',
    detect: () => {
      const evidence = [];
      let score = 0;
      if (/myworkdayjobs\.com$|myworkday(?:site)?\.com$|(?:^|\.)workday\.com$|^wd\d+\./.test(host())) { score += 0.7; evidence.push('Workday host'); }
      if (has('[data-automation-id="applyFlowPage"], [data-automation-id="progressBar"], [data-automation-id="bottom-navigation-next-button"], [data-automation-id="signInContent"]')) {
        score += 0.5; evidence.push('Workday page controls');
      }
      if (has('[data-automation-id="workExperienceSection"], [data-automation-id="educationSection"], [data-automation-id^="legalNameSection"], [data-automation-id*="dateSectionMonth"], [data-automation-id="workday-candidate-application"]')) {
        score += 0.4; evidence.push('Workday form sections');
      }
      return score >= 0.45 ? { confidence: Math.min(score, 0.99), evidence } : null;
    },
    describe: () => {
      // Multi-step: the progress bar names the steps and marks the current one.
      const bar = document.querySelector('[data-automation-id="progressBar"], [data-automation-id="progressBarSteps"]');
      const items = bar ? Array.from(bar.querySelectorAll('li, span, [data-automation-id^="progressBar"]')).filter((el) => clean(el.textContent) && !el.querySelector('li, span')) : [];
      const active = items.find((el) => el.getAttribute('aria-current') === 'step' || el.getAttribute('data-automation-id') === 'progressBarActiveStep');
      const heading = clean((document.querySelector('[data-automation-id="applyFlowPage"] h2, main h2, h2, h1') || {}).textContent);
      // Screen-reader text such as "current step 1 of 5" is no part of the step name.
      const label = clean(active ? active.textContent : heading).replace(/^(?:current step|step)\s*\d+\s*(?:of|von)\s*\d+\s*/i, '');
      const stage = (WORKDAY_STEPS.find(([, pattern]) => pattern.test(words(label))) || [''])[0];
      const notes = [];
      if (/thank you for applying|application (?:has been )?submitted|vielen dank fuer ihre bewerbung/.test(words(document.body ? document.body.innerText : ''))) {
        return { stage: 'submitted', label: label || 'Submitted', step: 0, steps: items.length, notes: [{ status: 'submitted', value: 'This application is already submitted' }] };
      }
      if (stage === 'review') notes.push({ status: 'review', value: 'Review step: check every page yourself, then submit yourself' });
      if (stage === 'voluntary_disclosures' || stage === 'self_identify') notes.push({ status: 'yours', value: 'Voluntary questions (gender, ethnicity, veteran status, disability): only your own stored answers are used, the rest is yours' });
      const step = active ? items.indexOf(active) + 1 : 0;
      if (label && stage && stage !== 'review') notes.push({ status: 'step', value: `Workday step ${step ? `${step} of ${items.length}: ` : ''}${label}. Check it, then click "Save and Continue" yourself; the next step is filled when it opens` });
      return { stage, label, step, steps: items.length, notes };
    },
    fieldHints: () => [],
  };

  // ---- Personio (<company>.jobs.personio.de / .com) -------------------------------------------------------------
  // The form at /job/<id>/apply: first_name, last_name, email, phone, available_from, salary_expectations, gender,
  // birthday, location, custom_attribute_<n>, and one file input per document category (documents.cv,
  // documents.cover-letter, documents.employment-reference, documents.certificate, documents.work-sample, documents.other).
  const personio = {
    id: 'personio', name: 'Personio',
    detect: () => {
      const evidence = [];
      let score = 0;
      if (/(?:^|\.)jobs\.personio\.(?:de|com)$/.test(host())) { score += 0.7; evidence.push('Personio host'); }
      if (has('input[name^="documents."], input[name^="custom_attribute_"], input[name="available_from"], input[name="salary_expectations"], form[class*="DynamicForm_"], .career-submit-application-btn')) {
        score += 0.45; evidence.push('Personio form fields');
      }
      return score >= 0.45 ? { confidence: Math.min(score, 0.99), evidence } : null;
    },
    describe: () => {
      const notes = [];
      if (!has('input[name^="documents."], input[name="first_name"], input[name="email"]')) {
        if (/\/job\/\d+/.test(location.pathname)) notes.push({ status: 'step', value: 'Personio job page: open the application form ("Bewerben") yourself; it is filled when it opens' });
        return { stage: 'job', label: '', step: 0, steps: 0, notes };
      }
      if (has('input[type="file"][name^="documents."]')) notes.push({ status: 'portal', value: 'Personio stores an attached file at once, before you send the application' });
      return { stage: 'apply', label: '', step: 0, steps: 0, notes };
    },
    // "location" is the applicant's place of residence; its label ("Standort") alone is too vague for the rules.
    // "public_profile" ("Öffentliches Profil") is the public profile, here the LinkedIn profile of the person.
    fieldHints: () => [{ key: 'city', name: /^location$/ }, { key: 'linkedin', name: /^public_profile$/ }],
    pageLang: () => {
      const lang = (new URLSearchParams(location.search).get('language') || '').toLowerCase();
      return /^[a-z]{2}$/.test(lang) ? lang : '';
    },
  };

  // ---- softgarden (<company>.softgarden.io, <company>.career.softgarden.de) --------------------------------------
  // The current form (checked read-only on real pages, 2026-11-29) is <company>.career.softgarden.de/application/:
  // a few steps ("Lebenslauf", "Persönliche Angaben", "Zusätzliche Fragen"); the first holds the CV upload
  // (cv-file), XING or LinkedIn import, further attachments, sometimes the letter as text and a video application,
  // and "zum nächsten Schritt" opens the next step after a CV upload. The classic form: field names that are
  // component paths (firstNameBorder:firstNameBorder_body:firstName), job questions
  // questions:questions:<n>:question:border:border_body:answer and the CV upload of the CV parser at the top.
  const SOFTGARDEN_FIELDS = '[name*="Border_body:"], input[name*=":cvParser:"], [name^="questions:questions:"], input[name="cv-file"], [name^="applicationData."], .CVConnectors';
  const buttonText = (el) => clean(`${el.textContent || ''} ${el.getAttribute('aria-label') || ''} ${el.getAttribute('title') || ''}`);
  const softgarden = {
    id: 'softgarden', name: 'softgarden',
    detect: () => {
      const evidence = [];
      let score = 0;
      if (/(?:^|\.)softgarden\.(?:io|de)$/.test(host())) { score += 0.7; evidence.push('softgarden host'); }
      if (has(SOFTGARDEN_FIELDS)) { score += 0.45; evidence.push('softgarden form fields'); }
      // Some employers serve the form on their own domain (karriere.<employer>.com/application/...): the footer says so.
      if (has('a[href^="https://softgarden.com"], a[href^="https://www.softgarden.com"]')) { score += 0.2; evidence.push('powered by softgarden'); }
      return score >= 0.45 ? { confidence: Math.min(score, 0.99), evidence } : null;
    },
    describe: () => {
      const notes = [];
      if (has('input[type="file"][name*=":cvParser:"]')) {
        notes.push({ status: 'portal', value: 'softgarden may read the CV you upload at the top and change fields: check them after the upload' });
      }
      // Applying with a XING or LinkedIn profile signs in at that site: never clicked.
      const imports = I.allElements(document, 'button, a, [role="button"]')
        .filter((el) => I.visible(el) && /\b(?:xing|linkedin|indeed)\b/i.test(buttonText(el)) && /bewerb|apply|import|profil/i.test(buttonText(el)));
      if (imports.length || has('[id^="apply-with-linkedin"]')) notes.push({ status: 'yours', value: 'Applying with a XING or LinkedIn profile signs you in at that site: only you can do that' });
      if (Array.from(document.querySelectorAll('h2, h3')).some((el) => /videobewerbung|video application/i.test(el.textContent || ''))) {
        notes.push({ status: 'yours', value: 'The video application is optional and records you with the camera: only you can do that' });
      }
      // The steps of the current form: the next one opens after the CV upload and "zum nächsten Schritt".
      const steps = Array.from(document.querySelectorAll('aside ol > li, [class*="ApplicationStepContainer"] li'));
      const next = I.allElements(document, 'button').find((el) => I.visible(el) && /zum n(?:ae|ä)chsten schritt|next step/i.test(buttonText(el)));
      if (next) {
        const count = steps.length ? ` (${steps.length} steps in all)` : '';
        notes.push({ status: 'step', value: `softgarden: more steps follow${count}; attach the CV, then click "zum nächsten Schritt" yourself; the next step is filled when it opens` });
      }
      return { stage: 'apply', label: '', step: 0, steps: steps.length, notes };
    },
    fieldHints: () => [],
  };

  // ---- JOIN (join.com) -------------------------------------------------------------------------------------------
  // A wizard, one step per page: /companies/<company>/<job id>/apply/<step>, steps authentication (the e-mail), cv,
  // personalInformation, professionalLinks, coverLetter, question-<n> or workAuthorization, availability,
  // salaryExpectation, then review (the send) and success. A choice question is a set of cards; a click on a card
  // moves the wizard on by itself, so cards are never clicked.
  const JOIN_STEPS = {
    authentication: 'E-mail', cv: 'CV', personalinformation: 'Personal information', professionallinks: 'Links', coverletter: 'Cover letter',
    workauthorization: 'Work permit', availability: 'Availability', salaryexpectation: 'Salary expectation', question: 'Question',
  };
  const joinStep = () => {
    const match = /\/apply\/([a-z]+)(?:-\d+)?\/?$/i.exec(location.pathname);
    return match ? match[1].toLowerCase() : '';
  };
  const join = {
    id: 'join', name: 'JOIN',
    detect: () => {
      const evidence = [];
      let score = 0;
      if (/(?:^|\.)join\.com$/.test(host())) { score += 0.7; evidence.push('JOIN host'); }
      if (has('[data-testid="ApplyButton"], [data-testid="CandidateEmail"], [data-testid="ContinueButton"], [name^="screeningQuestions."], #salaryExpectationAmount')) { score += 0.45; evidence.push('JOIN apply controls'); }
      return score >= 0.45 ? { confidence: Math.min(score, 0.99), evidence } : null;
    },
    describe: () => {
      const step = joinStep();
      if (!step) {
        const notes = has('[data-testid="ApplyButton"]') ? [{ status: 'step', value: 'JOIN job page: click "Jetzt bewerben" yourself; each step of the application is filled when it opens' }] : [];
        return { stage: 'job', label: '', step: 0, steps: 0, notes };
      }
      if (step === 'success') return { stage: 'submitted', label: 'Sent', step: 0, steps: 0, notes: [{ status: 'submitted', value: 'This application is already submitted' }] };
      if (step === 'review') return { stage: 'review', label: 'Review', step: 0, steps: 0, notes: [{ status: 'review', value: 'Review step: check every answer, then send the application yourself' }] };
      const notes = [];
      // "Weiter mit Google" signs in with a Google account: never clicked.
      if (has('[data-testid="GoogleIdentityButton"]')) notes.push({ status: 'yours', value: 'Continuing with Google signs you in with your Google account: only you can do that' });
      const cards = I.allElements(document, '[role="radio"], [role="checkbox"]').filter((el) => el.tagName !== 'INPUT' && I.visible(el));
      if (cards.length) {
        const question = clean((document.querySelector('main h1, main h2, main legend, h1, h2, legend') || {}).textContent);
        notes.push({ status: 'yours', value: `${question ? `"${question}"` : 'Choice question'}: choose your answer yourself (a click on a card moves the application on)` });
      }
      // A date question is a calendar: its month and year dropdowns only page it, the day is chosen with a click.
      const calendar = document.querySelector('[data-part="table-cell"][data-value]');
      const skip = [];
      if (calendar) {
        notes.push({ status: 'yours', value: 'Choose the date in the calendar yourself' });
        const root = calendar.closest('[data-scope="date-picker"]') || calendar.closest('table').parentElement;
        skip.push(...root.querySelectorAll('input, select'));
      }
      if (step === 'cv' || step === 'coverletter') notes.push({ status: 'portal', value: 'JOIN stores an uploaded file at once, before you send the application' });
      const label = JOIN_STEPS[step] || step;
      notes.push({ status: 'step', value: `JOIN step "${label}": check it, then click "Weiter" (Continue) yourself; the next step is filled when it opens` });
      return { stage: step, label, step: 0, steps: 0, notes, skip };
    },
    fieldHints: () => [],
  };

  // ---- SAP SuccessFactors (career<n>.successfactors.eu / .com, career<n>.sapsf.eu, <employer>.jobs.hr.cloud.sap) -----
  // Applying needs an account per employer: sign-in (#username, #password), sign-up (#fbclc_ fields), an e-mailed
  // passcode (#otpContainer), or Quick Apply, whose one submit (#fbqa_apply) creates the account and sends.
  // The application behind the sign-in is one page of sections: .RCMFormField with label.rcmFormFieldLabel.
  const SF_HOST = /(?:^|\.)career\d*\.successfactors\.(?:eu|com)$|(?:^|\.)career\d*\.sapsf\.(?:eu|com|cn)$|(?:^|\.)career-hcm\d*\.ns2cloud\.com$|\.jobs\.hr\.cloud\.sap$/;
  const successfactors = {
    id: 'successfactors', name: 'SuccessFactors',
    detect: () => {
      const evidence = [];
      let score = 0;
      if (SF_HOST.test(host())) { score += 0.7; evidence.push('SuccessFactors host'); }
      if (has('[id^="fbclc_"], #fbqa_apply, #otpContainer, .RCMFormField, label.rcmFormFieldLabel, input.rcmpaginatedselectinput, [id$="_expandAllSections"], body.careerUserLoggedIn, body.cxApplyEnabled, a[href*="login_ns=register"]')) {
        score += 0.45; evidence.push('SuccessFactors page controls');
      }
      return score >= 0.45 ? { confidence: Math.min(score, 0.99), evidence } : null;
    },
    describe: () => {
      const notes = [];
      // An e-mailed passcode for the new account: never typed by jobfilter.
      const otp = document.querySelector('#otpContainer');
      const code = otp && Array.from(otp.querySelectorAll('input')).find((el) => I.visible(el));
      if (code) return { stage: 'verify', label: '', step: 0, steps: 0, notes, wall: { kind: 'verify_code', scope: otp, page: outside(otp) === 0 } };
      if (has('#fbqa_apply')) notes.push({ status: 'account', value: 'Quick Apply: sending this page also creates your account at this employer, so the account part stays with you' });
      if (document.body && document.body.classList.contains('cxApplyEnabled') && has('.RCMFormField')) {
        notes.push({ status: 'step', value: 'Step-by-step application: check each step, then click "Weiter" yourself; the next step is filled when it opens' });
      }
      const expand = document.querySelector('[id$="_expandAllSections"]');
      if (expand && I.visible(expand) && I.allElements(document, '[aria-expanded="false"]').some((el) => I.visible(el))) {
        notes.push({ status: 'step', value: 'Some sections are closed: open them yourself ("Alle Abschnitte erweitern"), then fill again' });
      }
      if (has('.attachmentField')) {
        notes.push({ status: 'portal', value: 'Attach your CV and letter yourself: SuccessFactors first asks where the file comes from and keeps an upload in your profile at once' });
      }
      return { stage: has('.RCMFormField') ? 'application' : '', label: '', step: 0, steps: 0, notes };
    },
    fieldHints: () => [],
  };

  const ADAPTERS = [workday, personio, softgarden, join, successfactors, generic];
  const register = (adapter) => { if (!ADAPTERS.some((item) => item.id === adapter.id)) ADAPTERS.splice(ADAPTERS.length - 1, 0, adapter); };

  const detect = () => {
    const found = ADAPTERS.map((adapter) => ({ adapter, result: adapter.detect() })).filter((item) => item.result)
      .sort((a, b) => b.result.confidence - a.result.confidence);
    return found[0] || { adapter: generic, result: generic.detect() };
  };

  // Profile fields the page took back (React re-renders): reported as reverted, never retyped in a loop.
  const verify = async (results) => {
    await sleep(200);
    for (const field of results) {
      if (field.status !== 'filled' || field.source === 'cv' || !field.id) continue;
      const el = I.registry.get(field.id);
      if (!el) continue;
      if (!el.isConnected) { field.status = 'gone'; continue; }
      // A React dropdown shows its choice next to its emptied search input (Greenhouse).
      const kept = el.tagName === 'SELECT' ? el.selectedIndex > 0 || el.value !== '' : (el.type === 'radio' ? true
        : Boolean(el.value) || (el.getAttribute('role') === 'combobox' && Boolean(I.currentValue && I.currentValue(el))));
      if (!kept) { field.status = 'reverted'; field.value = `${field.value || ''} (the page did not keep it)`; }
    }
    return results;
  };

  const note = (adapter, item, index) => ({ id: `jf-note-portal-${index}`, label: adapter.name, kind: 'note', ...item });

  // One page: detect the portal, leave an account wall alone, fill the rest, check the result.
  const run = async (profile, extra, fillPage) => {
    const { adapter, result } = detect();
    const page = adapter.describe();
    const wall = page.wall || accountWall();
    const notes = page.notes.map((item, index) => note(adapter, item, index));
    if (wall) notes.unshift(note(adapter, { status: 'account', value: WALL_TEXT[wall.kind] }, 'wall'));
    const walled = wall ? new Set(controls().filter((el) => wall.scope.contains(el))) : new Set();
    let fields = [];
    if (page.stage !== 'submitted' && page.stage !== 'review' && !(wall && wall.page)) {
      const exclude = new Set([...walled, ...(page.skip || [])]);
      fields = await fillPage(profile, extra, { exclude, hints: adapter.fieldHints(), pageLang: pageLanguage(adapter) });
    }
    // Every control of the wall is listed for the person, none is touched.
    const listed = new Set(fields.map((field) => field.id));
    for (const el of walled) {
      if (el.type === 'password') continue; // never a field of jobfilter: the note says what to do
      const id = I.idFor(el);
      if (listed.has(id)) continue;
      const labels = I.labelTexts(el);
      fields.push({ id, label: labels[0] || I.technicalText(el) || '', kind: el.type === 'checkbox' ? 'checkbox' : (el.tagName === 'SELECT' ? 'select' : 'text'),
        key: null, required: I.isRequired(el, labels), filled: el.type === 'checkbox' ? el.checked : Boolean(el.value), status: 'account', value: '' });
    }
    await verify(fields);
    const portal = { id: adapter.id, name: adapter.name, confidence: result.confidence, stage: page.stage, wall: wall ? wall.kind : '' };
    return I.inPageOrder(fields).map((field) => ({ ...field, portal: portal.id })).concat(notes.map((item) => ({ ...item, portal: portal.id })));
  };

  // ---- Read-only recognition -------------------------------------------------------------------------------------
  // What fill() would treat on this page, without writing a value or clicking: the portal, its stage, a wall, the
  // notes, and every field with the profile key or CV entry it would get (key null: not recognised). Used to check
  // real pages read-only (Form Filling follow-up, 2026-11-29).
  const recognise = (cv = null) => {
    const { adapter, result } = detect();
    const page = adapter.describe();
    const wall = page.wall || accountWall();
    const walled = wall ? controls().filter((el) => wall.scope.contains(el)) : [];
    const plan = window.__jfEntries ? window.__jfEntries.plan(cv) : { byKind: {}, claimed: new Set() };
    const entries = [];
    for (const [kind, cards] of Object.entries(plan.byKind)) {
      for (const card of cards) for (const field of card.fields) {
        if (!walled.includes(field.el)) entries.push({ label: field.label, kind: field.kind, key: `${kind}.${field.entryKey}` });
      }
    }
    const skipped = new Set([...walled, ...(page.skip || []), ...plan.claimed]);
    const blocked = (wall && wall.page) || page.stage === 'submitted' || page.stage === 'review';
    const fields = blocked ? [] : window.__jfFiller.describeExtended({ exclude: skipped, hints: adapter.fieldHints(), pageLang: pageLanguage(adapter) })
      .map((field) => ({ label: field.label, kind: field.kind, key: field.key || null, required: field.required }));
    const account = walled.filter((el) => el.type !== 'password').map((el) => ({ label: I.labelTexts(el)[0] || I.technicalText(el), kind: 'account' }));
    return {
      portal: adapter.id, confidence: result.confidence, evidence: result.evidence || [], stage: page.stage,
      wall: wall ? wall.kind : '', notes: page.notes || [], account, fields: [...entries, ...fields],
    };
  };

  window.__jfPortals = { version: 1, adapters: ADAPTERS, register, detect, describe: () => detect().adapter.describe(), accountWall, run, verify, recognise };
})();
