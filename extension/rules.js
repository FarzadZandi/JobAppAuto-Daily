// Pure helpers shared by the panel and background worker: package matching, file assignment and page decisions.
(function (root) {
  const norm = (value) => (value || '').toString().toLowerCase()
    .replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss');
  const GENERIC = new Set(['gmbh', 'ag', 'kg', 'co', 'und', 'the', 'der', 'die', 'das', 'eine', 'marke', 'germany', 'deutschland',
    'group', 'holding', 'se', 'mbh', 'ohg', 'perm', 'tech', 'experts', 'for', 'fuer', 'mit', 'von', 'im', 'in', 'm', 'w', 'd']);
  const tokens = (text) => norm(text).split(/[^a-z0-9]+/).filter((t) => t.length >= 3 && !GENERIC.has(t));

  function pageKey(value) {
    try {
      const url = new URL(value);
      const host = url.hostname.toLowerCase().replace(/^www\./, '');
      const path = url.pathname.replace(/\/+$/, '') || '/';
      return `${host}${path}`;
    } catch (error) { return ''; }
  }

  const labelKey = (value) => norm(value).replace(/[*:()\[\]"„“”]/g, ' ').replace(/\s+/g, ' ').trim();
  const sameFieldLabel = (expected, current) => Boolean(labelKey(expected)) && labelKey(expected) === labelKey(current);
  const ANSWER_BANK = /notice period|k[uü]ndigungsfrist|start date|earliest.{0,30}start|eintritt|verf[uü]gbar|startdatum|\bstarten\b|wann.{0,40}(?:beginnen|starten|anfangen)|salary|gehalt|verdienen|jahresbrutto|verg[uü]tung|gesamtverg[uü]tung|other languages|weitere sprachen|relocat|umzug|travel|reise|driving licen[cs]e|f[uü]hrerschein|work authori[sz]ation|work permit|arbeitserlaubnis|years? of experience|how many years|erfahrung in jahren|wie viele.{0,30}jahr|rate your.{0,80}(?:scale|skala)|bewerte.{0,80}(?:scale|skala)|do you have.{0,100}experience|experience (?:working|building|using|with|in)|erfahrung.{0,60}(?:mit|in)|hr tech domain/i;
  const CLAUDE_YOURS = /salary|gehalt|verg[uü]tung|compensation|birth|geburt|nationality|citizenship|staatsangeh[oö]rig|residence|aufenthalt|visa|visum|work permit|arbeitserlaubnis|disabil|behinder|health|gesund|religion|union|gewerkschaft|criminal|vorstraf|marital|familienstand|gender|geschlecht|consent|privacy|datenschutz|terms|bedingungen|captcha|password|passwort/i;

  function claudeFieldMode(field) {
    const kind = String(field && field.kind || '').toLowerCase();
    const label = String(field && field.label || '');
    if (['text', 'textarea'].includes(kind) && ANSWER_BANK.test(label)) return 'bank';
    if (['checkbox', 'file', 'password'].includes(kind) || CLAUDE_YOURS.test(label)) return 'yours';
    if (['text', 'textarea'].includes(kind)) return 'answer';
    if (['select', 'radio'].includes(kind)) return 'suggest';
    return 'yours';
  }

  function claudeAvailability(payload) {
    const status = payload || {};
    const login = status.login || 'claude auth login';
    if (status.connected === false || status.error) {
      return { state: 'blocked', enabled: false, reason: 'jobfilter app not connected: refresh the jobfilter window' };
    }
    if (status.writer !== 'claude') {
      return { state: 'blocked', enabled: false, reason: 'letter_writer is standard: Claude answers are off' };
    }
    if (status.installed === false || status.kind === 'not_installed') {
      return { state: 'blocked', enabled: false, reason: `Claude Code is not installed: run ${status.install || 'irm https://claude.ai/install.ps1 | iex'}` };
    }
    if (status.kind === 'limit' || /limit reached|usage limit/i.test(status.reason || '')) {
      return { state: 'blocked', enabled: false, reason: status.reason || 'Claude plan limit reached; wait for the reset shown by Claude' };
    }
    if (status.kind === 'sign_in') {
      return { state: 'blocked', enabled: false, reason: status.reason || `Claude is not signed in: run ${login}` };
    }
    if (status.kind === 'paid') {
      return { state: 'blocked', enabled: false, reason: status.reason || `Claude is signed in outside the Claude plan: run ${login}` };
    }
    if (status.kind === 'error') {
      return { state: 'blocked', enabled: false, reason: status.reason || 'Claude could not answer; test the Claude connection again.' };
    }
    if (status.signed_in === null) {
      return { state: 'unknown', enabled: true, reason: 'Claude sign-in could not be read; the first request will check it.' };
    }
    if (status.signed_in === false) {
      return { state: 'blocked', enabled: false, reason: `Claude is not signed in: run ${login}` };
    }
    if (status.plan === true) {
      return { state: 'ready', enabled: true, reason: 'Claude Haiku is ready.' };
    }
    return {
      state: 'blocked', enabled: false,
      reason: `Claude is signed in outside the Claude plan: run ${login}`,
    };
  }

  function cachedClaudeAvailability(record, now = Date.now(), ttl = 600000) {
    if (!record || !Number.isFinite(Number(record.at)) || now - Number(record.at) >= ttl) return null;
    return claudeAvailability(record.payload);
  }

  function bestFieldForQuestion(question, fields) {
    const synonyms = (value) => norm(value)
      .replace(/notice period|kuendigungsfrist/g, ' notice ')
      .replace(/why|warum|weshalb/g, ' reason ')
      .replace(/role|position|stelle/g, ' position ')
      .replace(/experience|erfahrung/g, ' experience ');
    const wanted = new Set(tokens(synonyms(question)));
    let best = null; let score = 0;
    for (const field of fields || []) {
      const candidate = new Set(tokens(synonyms(field.label || '')));
      const overlap = [...wanted].filter((word) => candidate.has(word)).length;
      const share = overlap / Math.max(1, new Set([...wanted, ...candidate]).size);
      const exact = labelKey(question) === labelKey(field.label || '') ? 2 : 0;
      if (exact + share > score) { best = field; score = exact + share; }
    }
    return best;
  }

  const stripQuery = (url) => (url || '').split(/[?#]/)[0].replace(/\/$/, '');
  const hostOf = (url) => { try { return new URL(url).hostname.replace(/^www\./, ''); } catch (e) { return ''; } };
  // Job boards may submit a stored profile from their own buttons, so they are never recognised
  // as employer application forms and their links are never followed automatically.
  const NO_FOLLOW = /(^|\.)(indeed|xing|linkedin|stepstone|arbeitsagentur|glassdoor|kununu|monster)\./i;
  const ATS_HOSTS = /(^|\.)(avature|successfactors|workday|myworkdayjobs|personio|softgarden|greenhouse|lever|smartrecruiters|join\.com|onlyfy|dvinci|rexx|umantis|concludis|recruitee|teamtailor|icims|taleo|ashbyhq|helixjobs|bewerbermanagement)(\.|$)/i;
  // Exact employer hosts where the read-only Round 4 survey found a form although the
  // editorial-looking /karriere path alone deliberately remains insufficient.
  const SURVEY_APPLICATION_HOSTS = /^(?:www\.)?(?:commerzbank\.de|dsv\.com|gpanrw\.de)$/i;

  function isJobBoard(hostOrUrl) {
    const value = hostOrUrl || '';
    const host = value.includes('://') ? hostOf(value) : value.replace(/^www\./, '');
    return NO_FOLLOW.test(host);
  }

  function looksLikeApplication(url, title) {
    const host = hostOf(url);
    if (!host || isJobBoard(host)) return false;
    if (/bewerb|application|apply/i.test(title || '')) return true;
    if (ATS_HOSTS.test(host)) return true;
    if (SURVEY_APPLICATION_HOSTS.test(host)) return true;
    const hostParts = host.split(/[.\-]+/).filter(Boolean);
    if (hostParts.some((part) => /^(?:bewerb\w*|karriere|career|careers|jobs?|stellen?|recruit\w*|talent|register)$/.test(part))) return true;
    let pathParts = [];
    try { pathParts = new URL(url).pathname.split(/[\/\-]+/).filter(Boolean); } catch (e) { return false; }
    // Generic editorial career sections such as spiegel.de/karriere are deliberately excluded.
    return pathParts.some((part) => /^(?:bewerb\w*|apply|application|jobs?|stellen?|recruit\w*|register)$/i.test(part));
  }

  function packageHasHost(pkg, host) {
    const hosts = (pkg.hosts || []).concat((pkg.urls || []).map(hostOf));
    return hosts.some((known) => known && (host === known || host.endsWith(`.${known}`)));
  }

  // Exact page, then the app's current package, then an unambiguous remembered employer host.
  function pickPackage(packages, url, title, current, remembered) {
    const page = stripQuery(url);
    const host = hostOf(url);
    const exact = packages.find((pkg) => (pkg.urls || []).some((known) => stripQuery(known) === page));
    if (exact) return { pkg: exact, reason: 'exact URL' };
    const currentPackage = current && packages.find((pkg) => pkg.id === current);
    if (currentPackage && !isJobBoard(host) && packageHasHost(currentPackage, host)) {
      return { pkg: currentPackage, reason: 'current package on its own host' };
    }
    if (current && looksLikeApplication(url, title)) {
      if (currentPackage) return { pkg: currentPackage, reason: 'current package' };
    }
    if (!current && remembered && remembered[host]) {
      const onHost = packages.filter((pkg) => packageHasHost(pkg, host));
      if (onHost.length === 1 && onHost[0].id === remembered[host].id) {
        return { pkg: onHost[0], reason: 'unambiguous remembered host' };
      }
    }
    return { pkg: null, reason: 'no safe package match' };
  }

  // Which package belongs to the open page? Exact link first, then employer and job title.
  function matchPackage(packages, url, title, remembered) {
    const page = stripQuery(url);
    const host = hostOf(url);
    const exact = packages.find((p) => p.urls.some((u) => stripQuery(u) === page));
    if (exact) return { pkg: exact, reason: 'link of the job ad' };
    // Some employer pages rewrite a path job ID into a malformed/repeated query.
    // On the same host, a unique long numeric ID is still an exact job identity.
    const ids = new Set((url.match(/\d{7,}/g) || []));
    if (ids.size) {
      const byId = packages.filter((pkg) => packageHasHost(pkg, host) && (pkg.urls || []).some(
        (known) => (known.match(/\d{7,}/g) || []).some((id) => ids.has(id)),
      ));
      if (byId.length === 1) return { pkg: byId[0], reason: 'job ID in the link' };
    }
    if (remembered && remembered[host]) {
      const onHost = packages.filter((pkg) => packageHasHost(pkg, host));
      const kept = onHost.length === 1 && onHost[0].id === remembered[host].id && remembered[host].page === page
        ? onHost[0] : null;
      if (kept) return { pkg: kept, reason: 'last chosen for this page' };
    }
    let decoded = url || '';
    try { decoded = decodeURIComponent(decoded); } catch (e) { /* keep the raw URL */ }
    const haystack = norm(`${decoded} ${title}`);
    const scored = packages.map((pkg) => {
      const employer = tokens(pkg.employer).filter((t) => haystack.includes(t)).length;
      const words = tokens(pkg.title);
      const share = words.length ? words.filter((t) => haystack.includes(t)).length / words.length : 0;
      return { pkg, employer, share, score: share * 3 + Math.min(employer, 2) + (pkg.hosts.includes(host) ? 1 : 0) };
    }).sort((a, b) => b.score - a.score);
    const best = scored[0];
    if (best && (best.share >= 0.7 || (best.employer >= 1 && best.share >= 0.3))) {
      return { pkg: best.pkg, reason: 'job title found on the page' };
    }
    const sameEmployer = scored.filter((item) => item.employer >= 1);
    if (sameEmployer.length === 1) return { pkg: sameEmployer[0].pkg, reason: 'employer found, please check the job' };
    return { pkg: null, reason: 'No application recognised. Choose one at the top.' };
  }

  // Attachment categories (setting attachment_index; Farzad, 2026-12-02): the same for everyone. The export gives one
  // file per category, one per pair and the combined file (education first). A field that names categories gets their
  // file; categories without a field of their own go to a field for all attachments ("Weitere Unterlagen", "Anlagen");
  // a form with one attachments field gets the combined file. ID and residence documents only into a field that
  // explicitly asks for that document, and only those the person allowed in setup.
  const CATEGORY_ORDER = ['certificates', 'references', 'other'];
  const CATEGORY_WORDS = {
    references: /arbeitszeugnis|zwischenzeugnis|praktikumszeugnis|praktikumsbescheinigung|dienstzeugnis|arbeitgeberzeugnis|referenz|reference|empfehlung|recommendation|employment certificate|certificate of employment|work certificate/,
    certificates: /notenspiegel|notenuebersicht|leistungsuebersicht|leistungsnachweis|transcript|grades|zertifikat|certificat|hochschulzeugnis|abschlusszeugnis|bachelorzeugnis|masterzeugnis|diplomzeugnis|schulzeugnis|abiturzeugnis|\babitur|urkunde|diplom|degree|sprachnachweis|sprachzertifikat|language|immatrikulation|studienbescheinigung|enrol|weiterbildung|fortbildung|qualifikation/,
    other: /sonstig|weitere|other|additional|zusaetzlich|portfolio|arbeitsprobe|work sample|further|misc/,
  };
  const REFERENCE_PHRASES = /certificate of employment|employment certificate|work certificate|arbeitszeugnis\w*|zwischenzeugnis\w*|praktikumszeugnis\w*/g;
  const BARE_ZEUGNIS = /(?:^|[^a-z])zeugniss?e?(?:$|[^a-z])/; // "Zeugnisse" alone names certificates and references
  const ID_WORDS = {
    residence: /aufenthalt|visum|\bvisa\b|residence|work permit|arbeitserlaubnis|beschaeftigungserlaubnis|blaue karte|blue card|niederlassung|fiktion|work authori|right to work/,
    passport: /reisepass|passport/,
    id_card: /personalausweis|\bausweis|identity card|\bid card|identitaet|identity document|identification document/,
  };
  function namedCategories(label) {
    const text = norm(label);
    const cats = new Set();
    if (CATEGORY_WORDS.references.test(text)) cats.add('references');
    if (CATEGORY_WORDS.certificates.test(text.replace(REFERENCE_PHRASES, ' '))) cats.add('certificates');
    if (BARE_ZEUGNIS.test(text)) { cats.add('certificates'); cats.add('references'); }
    const other = CATEGORY_WORDS.other.test(text);
    if (other) cats.add('other');
    // A field for all attachments says "weitere", "sonstige" or "other", or names no category ("Anlagen", "Upload");
    // "Arbeitszeugnisse (eine Datei)" is the field for references only.
    return { cats, all: other || cats.size === 0 };
  }
  // "Zertifikate" without "Zeugnis" (and the other way round): the field asks for one attachment type only.
  const DEGREE_WORDS = /zeugnis|transcript|notenspiegel|notenuebersicht|leistungsuebersicht|urkunde|diplom|degree|abitur|grades/;
  const CERT_WORDS = /zertifikat|certificat|sprachnachweis|weiterbildung|fortbildung|qualifikation|language/;
  function typeOnly(label) {
    const text = norm(label).replace(REFERENCE_PHRASES, ' ');
    const degree = DEGREE_WORDS.test(text);
    const cert = CERT_WORDS.test(text);
    if (degree && !cert) return 'zeugnisse';
    if (cert && !degree) return 'zertifikate';
    return '';
  }
  const restrictedKinds = (label) => Object.keys(ID_WORDS).filter((kind) => ID_WORDS[kind].test(norm(label)));
  // The documents an upload field can name. A field that names two or more of them ("Bewerbungsunterlagen (Anschreiben,
  // Lebenslauf, Zeugnisse)", "Lebenslauf und Anschreiben") is the bundle field: one PDF with all of them (HQ, 2026-12-02).
  const NAMED_DOCUMENTS = [
    /anschreiben|bewerbungsschreiben|motivationsschreiben|cover letter|motivation letter/,
    /lebenslauf|\bcv\b|resume/,
    /zeugnis|zertifikat|certificate|nachweis|transcript|notenspiegel|referenz|reference/,
  ];
  const namesSeveralDocuments = (label) => NAMED_DOCUMENTS.filter((pattern) => pattern.test(label)).length >= 2;

  // A file of the index export and the categories it holds.
  function categoriesInFile(pkg, file) {
    if (!pkg.attachment_categories || !file) return [];
    const present = CATEGORY_ORDER.filter((category) => pkg.attachment_categories[category]);
    if (file === pkg.combined || file === pkg.attachments_combined) return present;
    const single = present.find((category) => file === pkg.attachment_categories[category]);
    if (single) return [single];
    const pair = Object.entries(pkg.attachment_sets || {}).find(([, value]) => value === file);
    return pair ? pair[0].split('+') : [];
  }

  // Which files go into which upload field. With the attachment index, a category that no field takes and that is not
  // listed for the person to attach is named in plan.notes, so nothing is left out without a word.
  function assignFiles(fields, pkg) {
    const plan = planFiles(fields, pkg);
    if (!pkg.attachment_categories) return plan;
    const slots = Object.values(plan);
    if (slots.some((slot) => slot.held)) return plan;
    const seen = new Set();
    for (const slot of slots) {
      for (const file of [...(slot.files || []), ...(slot.manual || []), ...(slot.left || [])]) {
        categoriesInFile(pkg, file).forEach((category) => seen.add(category));
      }
    }
    const missing = CATEGORY_ORDER.filter((category) => pkg.attachment_categories[category] && !seen.has(category));
    if (missing.length && fields.some((field) => field.kind === 'file')) {
      const names = missing.map((category) => pkg.attachment_categories[category].name).join(', ');
      Object.defineProperty(plan, 'notes', { value: [`Not attached, no field for it on this page: ${names}`],
        enumerable: false, configurable: true });
    }
    return plan;
  }

  const OTHER_DOCUMENT = /fuehrungszeugnis|polizeilich|certificate of (?:good )?conduct|police (?:clearance|certificate|record)|criminal record|gesundheitszeugnis|gesundheitsausweis|gesundheitspass|schufa|bonitaet|impf|masern|immunisierung|immunitaet|vaccin|immuni[sz]ation|infektionsschutz/;
  // Which files go into which upload field, within the limits the form states next to the field.
  function planFiles(fields, pkg) {
    // Release 7 blocker (Codex, 16 Dec): a field for a document the package never holds (police certificate, health
    // certificate, Schufa, vaccination proof) gets no file on any path; it stays empty for the person.
    const otherDocument = (f) => f.key === 'other_document' || OTHER_DOCUMENT.test(norm(f.label));
    const uploads = fields.filter((f) => f.kind === 'file' && !otherDocument(f));
    const plan = {};
    for (const f of fields.filter((item) => item.kind === 'file' && otherDocument(item))) {
      plan[f.uid] = { files: [], left: [], note: 'This field asks for a document that is not among your files; attach it yourself.' };
    }
    const used = new Set();
    const indexed = Boolean(pkg.attachment_categories);
    const present = indexed ? CATEGORY_ORDER.filter((category) => pkg.attachment_categories[category]) : [];
    const placed = new Set();
    const fileFor = (cats) => {
      if (!cats.length) return null;
      if (cats.length === 1) return pkg.attachment_categories[cats[0]];
      if (cats.length === present.length) return pkg.attachments_combined;
      return (pkg.attachment_sets || {})[CATEGORY_ORDER.filter((category) => cats.includes(category)).join('+')] || null;
    };
    const coveredBy = (file) => {
      if (!indexed || !file) return [];
      if (file === pkg.combined || file === pkg.attachments_combined) return present;
      const single = present.find((category) => file === pkg.attachment_categories[category]);
      if (single) return [single];
      const pair = Object.entries(pkg.attachment_sets || {}).find(([, value]) => value === file);
      return pair ? pair[0].split('+') : [];
    };
    const letterAlreadyPresent = fields.some((field) =>
      (field.key === 'cover_letter_text' && field.filled)
      || (field.kind === 'file' && field.filled && (
        field.key === 'letter' || (field.autoFiles || []).some((name) => /anschreiben|cover.?letter|motivation/i.test(String(name)))
      )));
    const identity = (file) => file && (file.path || file.disk_path || file.name);
    const accept = (field, file) => {
      if (!file) return false;
      const limitBytes = field.maxMb ? field.maxMb * 1024 * 1024 : Infinity;
      if (file.size && file.size > limitBytes) return false;
      const rule = String(field.accept || '').trim().toLowerCase();
      if (!rule) return true;
      return rule.split(',').some((part) => {
        const token = part.trim();
        return token === 'application/pdf' || token === '.pdf' || token === 'application/*' || token === '*/*';
      });
    };
    const put = (field, wanted, originals = wanted) => {
      const candidates = wanted.filter((file) => file && !used.has(identity(file)));
      const fits = candidates.filter((file) => accept(field, file));
      const files = fits.slice(0, field.multiple ? (field.maxFiles || fits.length) : 1);
      files.forEach((file) => used.add(identity(file)));
      // A combined file represents the original documents, so those cannot be attached again.
      files.forEach((file) => coveredBy(file).forEach((category) => placed.add(category)));
      if (files.some((file) => file === pkg.combined)) [pkg.letter, pkg.cv, ...(pkg.attachments || [])].forEach((file) => used.add(identity(file)));
      if (files.some((file) => file === pkg.letter_cv_combined || file === pkg.cv_letter_combined)) [pkg.letter, pkg.cv].forEach((file) => used.add(identity(file)));
      if (files.some((file) => file === pkg.attachments_combined)) (pkg.attachments || []).forEach((file) => used.add(identity(file)));
      plan[field.uid] = { files, left: candidates.filter((file) => !files.includes(file)).concat(
        originals.filter((file) => file && !accept(field, file) && !candidates.includes(file)),
      ) };
    };
    const classify = (field) => {
      const label = norm(field.label);
      if (/^(datei|upload|anhang|anlage|attach|file)(en|e|s)?\*?$/.test(label.trim())) return 'generic';
      if (indexed && restrictedKinds(field.label).length) {
        return namedCategories(field.label.replace(/nachweis\w*/gi, ' ')).cats.size ? 'mixed_restricted' : 'restricted';
      }
      const residence = /passport|reisepass|\bvisum\b|\bvisa\b|aufenthaltstitel|aufenthaltserlaubnis|aufenthaltsdokument|residence (permit|document)|proof of (residence|work authori[sz]ation)|work (permit|authori[sz]ation)/.test(label);
      const attachments = /zeugnis|certificate|nachweis|weitere anlage|sonstige anlage|other attachment|additional document/.test(label);
      if (residence && attachments) return 'mixed_residence_attachments';
      if (residence) return 'residence';
      // A CV reader at the top of the form ("einen vorhandenen Lebenslauf scannen lassen", "Upload your CV to autofill")
      // fills fields from the file; it is no upload of the application. Real run 2026-12-18 (rexx, an employer): it took
      // the CV and the form's own "Lebenslauf" field stayed empty.
      if (/scann|einles|auslesen|\bpars|automatisch|autofill|auto-fill|vorausf|ausfuellen lassen|import/.test(label)
        && /lebenslauf|\bcv\b|resume/.test(label)) return 'parser';
      // An "Easy Apply" box that fills the form from a file (SmartRecruiters: "Choose an option to autocomplete your
      // application") is a CV reader too, though it names no CV.
      if (/^easy apply\b|autocomplete your (?:application|profile)|bewerbung automatisch ausfuellen/.test(label)) return 'parser';
      if (namesSeveralDocuments(label)) return 'documents';
      if (/anschreiben|bewerbungsschreiben|motivationsschreiben|cover letter|motivation letter/.test(label)) return 'letter';
      if (/lebenslauf|\bcv\b|resume/.test(label)) return 'cv';
      // With the index the field's own words decide ("Notenspiegel", "Sonstige Unterlagen"), whatever key it got.
      if (indexed && field.key !== 'documents' && (namedCategories(field.label).cats.size
        || /sonstig|weitere|other|additional|zusaetzlich|anlage|attachment/.test(label))) return 'attachments';
      if (/zeugnis|certificate|nachweis|weitere anlage|additional document/.test(label)) return 'attachments';
      if (/foto|photo|picture|bild/.test(label)) return 'photo';
      if (field.key) return field.key;
      return 'generic';
    };
    // Attachment fields with the categories they get (index only): the most specific field for each category, then a
    // field for all attachments; one attachments field on the form gets them all.
    const holders = indexed ? uploads.filter((field) => ['attachments', 'mixed_restricted'].includes(classify(field))) : [];
    const target = {};
    // Fields that ask for certificates only (degree, transcript, language certificate): each gets the one
    // "Zeugnisse und Zertifikate" file (HQ, 2026-12-02), not only the first of them.
    const certificateOnly = new Set();
    for (const category of present) {
      const named = holders.map((field) => [field, namedCategories(field.label)]);
      const specific = named.filter(([, names]) => names.cats.has(category))
        .sort((a, b) => a[1].cats.size - b[1].cats.size)[0];
      const all = holders.length === 1 ? named[0] : named.find(([, names]) => names.all);
      const chosen = specific || all;
      if (chosen) target[category] = chosen[0].uid;
      if (category === 'certificates') {
        named.filter(([, names]) => names.cats.size === 1 && names.cats.has('certificates') && !names.all)
          .forEach(([field]) => certificateOnly.add(field.uid));
      }
    }
    const categoriesOf = (field) => present.filter((category) => target[category] === field.uid
      || (category === 'certificates' && certificateOnly.has(field.uid)));
    const free = () => present.filter((category) => !target[category] && !placed.has(category));
    const freeFiles = () => [fileFor(free())].filter(Boolean);
    // Track B (extension_mode: uploads, HQ 2026-12-13): a field for several files gets every attachment as its own
    // file; the combined file only where one file must hold them.
    const separate = Boolean(pkg.separate_attachments);
    const allAttachments = () => (indexed ? (separate ? present.map((category) => pkg.attachment_categories[category])
      : [pkg.attachments_combined]).filter(Boolean) : (pkg.attachments || []));
    const wholeDocuments = (field) => pkg.uploads_only && pkg.attachments_combined
      && accept(field, pkg.attachments_combined) && (
        !present.length || (holders.length <= 1 && categoriesOf(field).length === present.length)
        || (!indexed && field.multiple));
    // The attachment files for some categories within the field's limits (Forms fix, HQ 2026-12-12: a real job board's
    // "Weitere Dokumente" took 10 MB per file, the combined file was larger and nothing was attached). The file of all
    // of them when it fits; else, for a field of several files, each category's own file; for a field of one file, the
    // largest set of categories that fits. What does not fit is left for the person ("manual").
    const fitted = (field, cats) => {
      // Attachment types (Farzad, 2026-12-13): a field that asks only for Zeugnisse or only for Zertifikate gets the
      // person's own file of that type, when she gave one.
      const only = cats.length === 1 && cats[0] === 'certificates' ? typeOnly(field.label) : '';
      const typedFile = only && (pkg.attachment_types || {})[only];
      if (typedFile && accept(field, typedFile)) return { files: [typedFile], left: [], manual: [] };
      if (separate && field.multiple && cats.length > 1) {
        const own = cats.map((category) => pkg.attachment_categories[category]).filter(Boolean);
        const fit = own.filter((file) => accept(field, file));
        const room = field.maxFiles ? field.maxFiles - (letterFirst(field) ? 1 : 0) : Infinity;
        if (fit.length <= room) return { files: fit, left: own.filter((file) => !fit.includes(file)), manual: [] };
      }
      const whole = fileFor(cats);
      if (!cats.length || (whole && accept(field, whole))) return { files: [whole].filter(Boolean), left: [], manual: [] };
      const fileOf = (category) => pkg.attachment_categories[category];
      const tooBig = cats.filter((category) => !accept(field, fileOf(category)));
      if (field.multiple) return { files: cats.filter((category) => !tooBig.includes(category)).map(fileOf), left: tooBig.map(fileOf), manual: [] };
      const sets = Object.entries(pkg.attachment_sets || {}).map(([names, file]) => [names.split('+'), file])
        .filter(([names, file]) => names.every((category) => cats.includes(category)) && accept(field, file))
        .sort((x, y) => y[0].length - x[0].length);
      const single = cats.find((category) => !tooBig.includes(category));
      const [covered, file] = sets[0] || (single ? [[single], fileOf(single)] : [[], null]);
      return { files: [file].filter(Boolean), left: tooBig.filter((category) => !covered.includes(category)).map(fileOf),
        manual: cats.filter((category) => !covered.includes(category) && !tooBig.includes(category)).map(fileOf) };
    };
    const restrictedFor = (field) => {
      const kinds = restrictedKinds(field.label);
      return [...(pkg.residence_documents || []), ...(pkg.id_documents || [])].filter((doc) => kinds.includes(doc.kind));
    };
    const putRestricted = (field, extra = []) => {
      const documents = restrictedFor(field);
      put(field, field.multiple ? [...extra, ...documents] : (extra.length ? extra : documents).slice(0, 1));
      if (!field.multiple && extra.length) plan[field.uid].manual = documents;
      if (!documents.length) plan[field.uid].note = 'ID or residence document: attach it yourself if you want; setup did not allow one for forms';
    };
    // Typed attachments (Farzad, 2026-12-13): "Zertifikate" alone gets her Zertifikate file; "Zeugnisse" gets her
    // Zeugnisse file when the form has its own field for Arbeitszeugnisse (else "Zeugnisse" means both, as before).
    const referencesField = holders.some((other) => { const names = namedCategories(other.label);
      return names.cats.size === 1 && names.cats.has('references') && !names.all; });
    const typedFor = (field) => {
      const types = pkg.attachment_types || {};
      const only = typeOnly(field.label);
      const bare = BARE_ZEUGNIS.test(norm(field.label));
      const file = only === 'zertifikate' ? types.zertifikate
        : (only === 'zeugnisse' && (!bare || referencesField) ? types.zeugnisse : null);
      return file && accept(field, file) ? file : null;
    };
    const explicitLetter = uploads.find((field) => classify(field) === 'letter');
    const multipleDocuments = uploads.find((field) => field.multiple && ['documents', 'attachments'].includes(classify(field)));
    const multipleCv = uploads.find((field) => field.multiple && classify(field) === 'cv');
    const singleCv = uploads.find((field) => !field.multiple && classify(field) === 'cv');
    const bundled = uploads.find((field) => ['documents', 'generic'].includes(classify(field)));
    // A text box for the letter (Output quality, 2026-12-10): the letter goes there as text, so the CV's own field
    // takes the CV alone and never waits for the letter.
    const letterTextBox = fields.some((field) => field.key === 'cover_letter_text');
    // A second upload field for the application ("Datei", "Bewerbungsunterlagen") takes the letter before the CV's own
    // field does (Held-letter fix, 2026-12-11): the CV stays alone in its field and is never put in two fields, also
    // while the letter is held.
    const letterTarget = explicitLetter || multipleDocuments || bundled || multipleCv
      || (letterTextBox ? null : singleCv) || null;
    // One file field that takes one file (Output quality, 2026-12-10: a Greenhouse form with only "Resume/CV" got the
    // letter in front of the CV): the CV and the letter in one PDF, the CV first, when the form has no letter field and
    // no letter text box; otherwise the CV alone. The CV is never replaced by a file without it.
    const cvFirst = () => ((letterTextBox || letterAlreadyPresent || !pkg.cv_letter_combined) ? pkg.cv : pkg.cv_letter_combined);
    // The CV is written again after the keywords were confirmed (cv_pending): every field that would get the CV waits
    // too, so the first upload is the final CV (2026-12-08). Attachment and ID fields are filled at once.
    const holdForLetter = (field) => {
      const kind = classify(field);
      if (pkg.keywords_pending) {
        return ['cv', 'letter', 'documents', 'generic'].includes(kind)
          || (kind === 'attachments' && (uploads.length === 1 || field.uid === letterTarget?.uid));
      }
      return (pkg.letter_pending && field.uid === letterTarget?.uid)
        || (pkg.cv_pending && (['cv', 'documents', 'generic'].includes(kind) || field.multiple));
    };
    // A field for several further files ("Weitere Dokumente", "Anlagen", "Zeugnisse", "Sonstige Unterlagen") on a form
    // without an upload for the letter: the letter goes there too, first (Forms fix, HQ 2026-12-12).
    const letterFirst = (field) => Boolean(field.multiple && !explicitLetter && pkg.letter && !pkg.letter_pending
      && field.uid === letterTarget?.uid);
    const warn = (message) => Object.defineProperty(plan, 'warning', { value:message, enumerable:false, configurable:true });
    // Why the letter went into no field, in plain words (Real Use Fixes 2: the panel said "no suitable upload field" on a
    // form with a "Cover Letter" field). The upload fields seen are named, so a real case can be traced.
    const noLetterField = () => {
      if (!pkg.letter && !pkg.combined && !pkg.letter_cv_combined && !pkg.cv_letter_combined) {
        return 'Cover letter could not be attached: the letter is not in the form data yet. In the jobfilter window click '
          + '"Update PDFs and form data", then click Fill';
      }
      if (explicitLetter && pkg.letter && !accept(explicitLetter, pkg.letter)) {
        return `Cover letter could not be attached to ${String(explicitLetter.label || 'the upload field').replace(/[\s*]+$/, '')}: `
          + `the field does not take ${pkg.letter.name} (file type or size limit). Attach it yourself`;
      }
      const seen = uploads.map((field) => `${String(field.label || 'upload').replace(/[\s*]+$/, '')} (${classify(field)})`);
      return `Cover letter could not be attached: no upload field on this page takes a cover letter (upload fields: ${seen.join(', ') || 'none'})`;
    };
    // One field for the whole application ("Upload", "Datei", "Bewerbungsunterlagen"): the CV first, then the letter,
    // then the attachments, as in the CV's own field (Output quality review, 2026-12-11, decision b). The CV comes
    // first and is never replaced.
    const putApplicationBundle = (field) => {
      // The CV is in its own field already: the letter here, then the attachments; never the CV twice.
      if (pkg.cv && used.has(identity(pkg.cv))) {
        const extras = indexed ? freeFiles() : (pkg.attachments || []).filter(Boolean);
        put(field, field.multiple ? [pkg.letter, ...extras] : [pkg.letter].filter(Boolean));
        if (!field.multiple) plan[field.uid].manual = extras;
        return;
      }
      // With the index, a category that has its own field is not sent a second time inside the bundle.
      const twice = indexed && present.some((category) => target[category] || placed.has(category));
      if (!twice && pkg.combined && accept(field, pkg.combined)) {
        put(field, [pkg.combined]);
        return;
      }
      if (pkg.cv_letter_combined && accept(field, pkg.cv_letter_combined)) {
        put(field, [pkg.cv_letter_combined]);
        plan[field.uid].manual = indexed ? freeFiles() : (pkg.attachments || []).filter(Boolean);
        return;
      }
      // No file with the CV first fits (file type or size): the CV alone, the letter and the rest for the person.
      put(field, [pkg.cv].filter(Boolean));
      plan[field.uid].manual = [pkg.letter, ...(indexed ? freeFiles() : (pkg.attachments || []))].filter(Boolean);
    };
    if (uploads.length === 1) {
      const field = uploads[0];
      const key = classify(field);
      if (holdForLetter(field)) {
        plan[field.uid] = { files: [], left: [], held: true };
        return plan;
      }
      // A CV reader never gets a file, also when it is the only upload field left on the page (real run 2026-12-18,
      // rexx an employer: a second pass found only the reader and put the whole application PDF into it).
      if (key === 'parser') put(field, []);
      else if (key === 'restricted') putRestricted(field);
      else if (key === 'mixed_restricted') putRestricted(field, allAttachments());
      else if (key === 'mixed_residence_attachments') {
        if (field.multiple) put(field, [...(pkg.attachments || []), ...(pkg.residence_documents || [])]);
        else {
          put(field, [pkg.attachments_combined || (pkg.attachments || [])[0]]);
          plan[field.uid].manual = (pkg.residence_documents || []).filter(Boolean);
        }
      } else if (key === 'residence') put(field, pkg.residence_documents || []);
      else if (key === 'photo') put(field, []);
      else if (key === 'letter') put(field, [pkg.letter]);
      // The only upload field of the form (an employer, bewerbung.jobs, 2026-12-18: the letter went nowhere): the CV with
      // the letter behind it in one PDF, when the form has no letter text box.
      else if (key === 'cv') put(field, pkg.uploads_only ? [field.multiple ? pkg.cv : cvFirst(), ...(field.multiple && pkg.letter && !letterTextBox ? [pkg.letter] : [])]
        : field.multiple ? [pkg.cv, pkg.letter, ...allAttachments()] : [cvFirst()]);
      else if (key === 'attachments' && pkg.uploads_only) {
        const typed = typedFor(field);
        if (typed) put(field, [typed]);
        else if (wholeDocuments(field)) put(field, [pkg.attachments_combined]);
        else if (indexed) {
          const { files, left, manual } = fitted(field, categoriesOf(field));
          put(field, files, [...files, ...left]);
          if (manual.length) plan[field.uid].manual = manual;
        } else put(field, pkg.attachments || []);
      } else if (key === 'attachments') {
        if (field.multiple) put(field, [pkg.cv, pkg.letter, ...allAttachments()]);
        else putApplicationBundle(field);
      } else if (field.multiple) put(field, [pkg.cv, pkg.letter, ...allAttachments()]);
      else putApplicationBundle(field);
      const hasLetter = (plan[field.uid].files || []).some((file) =>
        file === pkg.letter || file === pkg.combined || file === pkg.letter_cv_combined || file === pkg.cv_letter_combined);
      if (pkg.uploads_only && ['cv', 'attachments'].includes(key)) return plan;
      if (letterTextBox && !hasLetter) return plan;   // the letter goes into the text box
      if (!pkg.letter_pending && !hasLetter && !letterAlreadyPresent) warn(noLetterField());
      return plan;
    }
    // Reserve explicit slots first, even when a generic slot appears earlier in DOM order; the CV's own field first of
    // all, so a field for the whole application that comes earlier on the page does not take the CV (Held-letter fix).
    const explicit = uploads.filter((item) => classify(item) !== 'generic');
    for (const field of [...explicit.filter((item) => classify(item) === 'cv'), ...explicit.filter((item) => classify(item) !== 'cv')]) {
      const key = classify(field);
      if (holdForLetter(field)) {
        plan[field.uid] = { files: [], left: [], held: true };
        continue;
      }
      if (key === 'photo') put(field, []);
      else if (key === 'restricted') putRestricted(field);
      else if (key === 'mixed_restricted') putRestricted(field, [fileFor(categoriesOf(field))].filter(Boolean));
      else if (key === 'mixed_residence_attachments') {
        if (field.multiple) put(field, [...(pkg.attachments || []), ...(pkg.residence_documents || [])]);
        else {
          put(field, [pkg.attachments_combined || (pkg.attachments || [])[0]]);
          plan[field.uid].manual = (pkg.residence_documents || []).filter(Boolean);
        }
      }
      else if (key === 'residence') put(field, pkg.residence_documents || []);
      else if (key === 'cv') put(field, [pkg.cv]);
      else if (key === 'letter') put(field, [pkg.letter]);
      else if (key === 'documents') {
        if (field.multiple) put(field, [pkg.cv, ...(field.uid === letterTarget.uid ? [pkg.letter] : []), ...(indexed ? freeFiles() : (pkg.attachments || []))]);
        else putApplicationBundle(field);
      }
      else if (key === 'attachments' && typedFor(field)) put(field, [typedFor(field)]);
      else if (key === 'attachments' && wholeDocuments(field)) put(field, [pkg.attachments_combined]);
      else if (key === 'attachments' && indexed) {
        const file = fileFor(categoriesOf(field));
        if (file && certificateOnly.has(field.uid) && used.has(identity(file))) {
          // The same certificates file again, in the next field that asks for certificates only.
          plan[field.uid] = accept(field, file) ? { files: [file], left: [] } : { files: [], left: [file] };
        } else {
          const { files, left, manual } = fitted(field, categoriesOf(field));
          const wanted = letterFirst(field) ? [pkg.letter, ...files] : files;
          put(field, wanted, [...wanted, ...left]);
          if (manual.length) plan[field.uid].manual = manual;
        }
      }
      else if (key === 'attachments') {
        const extras = field.multiple ? (pkg.attachments || []) : [pkg.attachments_combined];
        put(field, letterFirst(field) ? [pkg.letter, ...extras] : extras);
      }
      else put(field, []);
    }
    const remaining = () => {
      if (pkg.cv && !used.has(identity(pkg.cv))) return [pkg.cv];
      if (pkg.letter && !used.has(identity(pkg.letter))) return [pkg.letter];
      if (indexed) return freeFiles().length ? freeFiles()
        : !present.length && pkg.uploads_only ? [pkg.attachments_combined].filter(Boolean) : [];
      const extras = (pkg.attachments || []).filter((file) => !used.has(identity(file)));
      return extras;
    };
    for (const field of uploads.filter((item) => classify(item) === 'generic')) {
      if (holdForLetter(field)) {
        plan[field.uid] = { files: [], left: [], held: true };
        continue;
      }
      const candidates = remaining();
      if (!field.multiple && candidates.length > 1 && pkg.attachments_combined) put(field, [pkg.attachments_combined], candidates);
      else put(field, candidates);
    }
    if (pkg.letter_pending) {
      if (!letterTarget) warn(noLetterField());
      return plan;
    }
    const assigned = Object.values(plan).some((item) => (item.files || []).some((file) =>
      file === pkg.letter || file === pkg.combined || file === pkg.letter_cv_combined || file === pkg.cv_letter_combined));
    if (!assigned && letterTarget) {
      const slot = plan[letterTarget.uid] || { files: [], left: [] };
      if (letterTarget.multiple && pkg.letter && accept(letterTarget, pkg.letter)
          && slot.files.length < (letterTarget.maxFiles || Infinity)) {
        slot.files.push(pkg.letter); used.add(identity(pkg.letter)); plan[letterTarget.uid] = slot;
      } else if (!letterTarget.multiple && classify(letterTarget) === 'cv' && pkg.cv_letter_combined
          && accept(letterTarget, pkg.cv_letter_combined)) {
        // The CV's own field: the CV first, then the letter (Output quality, 2026-12-10).
        slot.files = [pkg.cv_letter_combined]; slot.left = [];
        used.add(identity(pkg.cv)); used.add(identity(pkg.letter)); plan[letterTarget.uid] = slot;
      } else if (!letterTarget.multiple && ['documents', 'generic'].includes(classify(letterTarget))
          && pkg.combined && accept(letterTarget, pkg.combined)) {
        slot.files = [pkg.combined]; slot.left = [];
        [pkg.cv, pkg.letter, ...(pkg.attachments || [])].forEach((file) => used.add(identity(file)));
        present.forEach((category) => placed.add(category));
        plan[letterTarget.uid] = slot;
      } else if (!letterTarget.multiple && ['documents', 'generic'].includes(classify(letterTarget))
          && pkg.cv_letter_combined && accept(letterTarget, pkg.cv_letter_combined)) {
        slot.files = [pkg.cv_letter_combined]; slot.left = [];
        slot.manual = indexed ? freeFiles() : (pkg.attachments || []).filter(Boolean);
        used.add(identity(pkg.cv)); used.add(identity(pkg.letter)); plan[letterTarget.uid] = slot;
      }
    }
    const nowAssigned = Object.values(plan).some((item) => (item.files || []).some((file) =>
      file === pkg.letter || file === pkg.combined || file === pkg.letter_cv_combined || file === pkg.cv_letter_combined));
    if (!nowAssigned && !letterAlreadyPresent && !letterTextBox) warn(noLetterField());
    return plan;
  }

  // What the automatic filler does with a page of one of the user's applications.
  // Every document of the package and whether an upload field on this page took it (Real Use Fixes chat, step 2).
  // A document no field took is named, with the note that this is expected when the form has no such field.
  // ID and residence documents go only into a field that asks for them, so they are never listed as missing.
  // Never silent (Track B, HQ 2026-12-12): after each fill, one line per upload field with the files that went in, or
  // why none did; and one line for the package's attachments when no field on the page took them. The panel shows
  // these lines and the form log keeps them.
  function uploadReport(fields, pkg) {
    const uploads = (fields || []).filter((field) => field.kind === 'file' && !field.uploadWarning);
    const clean = (label) => String(label || 'Upload').replace(/^[\s*]+|[\s*]+$/g, '').slice(0, 120);
    const lines = uploads.map((field) => {
      const value = String(field.value || '');
      const [first, ...rest] = value.split('\n');
      const restOf = (prefix) => (rest.find((line) => line.startsWith(prefix)) || '').replace(/^[^:]+:\s*/, '');
      const names = (text) => String(text || '').split(/,\s*/).map((name) => name.trim()).filter(Boolean);
      let files = [];
      let why = '';
      if (['attached', 'unconfirmed'].includes(field.status) || (field.status === 'manual' && !field.manualOnly && /\.pdf\b/i.test(first))) files = names(first);
      if (field.status === 'waiting_letter') {
        why = pkg && pkg.keywords_pending ? 'waiting for your keywords'
          : pkg && pkg.cv_pending ? 'waiting for the new CV and letter'
          : pkg && pkg.letter_hold && (pkg.writer_open || (pkg.letter_marks || []).length) ? 'letter has open marks'
          : pkg && pkg.letter_hold ? 'letter is held: choose in the jobfilter window'
          : 'waiting for the cover letter';
      } else if (field.status === 'kept') {
        files = (field.autoFiles || []).map(String);
        why = files.length ? 'already in the field' : 'kept the file that was already in the field';
      }
      else if (field.status === 'cv_kept') why = 'holds your CV, which is never replaced';
      else if (!files.length) why = value ? value.split('\n')[0].slice(0, 200) : 'no file of the package fits this field';
      const over = names(restOf('Not attached (limit of the form)'));
      const manual = names(restOf('Attach manually'));
      if (over.length) why = [why, `file over the size limit: ${over.join(', ')}`].filter(Boolean).join('; ');
      if (manual.length) why = [why, `attach yourself: ${manual.join(', ')}`].filter(Boolean).join('; ');
      return { label: clean(field.label), files, why };
    });
    const report = documentReport(fields, pkg);
    const extras = pkg ? (pkg.attachment_categories ? Object.values(pkg.attachment_categories) : (pkg.attachments || [])).filter(Boolean) : [];
    const extraNames = new Set(extras.map((file) => String(file.name || '')));
    const missingExtras = report.missing.filter((name) => extraNames.has(name));
    const waiting = lines.some((line) => /letter has open marks|letter is held|waiting for/.test(line.why));
    if (missingExtras.length && !waiting) {
      lines.push({ label: 'Attachments', files: [], why: uploads.length
        ? `no field for attachments on this page (${missingExtras.join(', ')})`
        : `this page has no upload field (${missingExtras.join(', ')})` });
    }
    return lines;
  }

  function documentReport(fields, pkg) {
    if (!pkg) return { documents: [], missing: [], text: '' };
    const uploads = (fields || []).filter((field) => field.kind === 'file' && !field.uploadWarning);
    const docs = [];
    if (pkg.cv) docs.push({ kind: 'cv', label: 'CV', file: pkg.cv });
    if (pkg.letter) docs.push({ kind: 'letter', label: 'cover letter', file: pkg.letter });
    else if (pkg.letter_pending) docs.push({ kind: 'letter', label: 'cover letter', file: null });
    const extras = pkg.attachment_categories ? Object.values(pkg.attachment_categories) : (pkg.attachments || []);
    extras.filter(Boolean).forEach((file) => docs.push({ kind: 'attachment', label: String(file.name || ''), file }));
    const named = new Set();
    let waitingLetter = false;
    for (const field of uploads) {
      if (field.status === 'waiting_letter') waitingLetter = true;
      const lines = String(field.value || '').split('\n');
      const names = [lines[0], ...lines.slice(1).filter((line) => /^(Attach manually|Also needed):/.test(line))
        .map((line) => line.replace(/^[^:]+:\s*/, ''))].join(', ').split(/,\s*/);
      [...names, ...(field.autoFiles || [])].map((name) => name.trim()).filter(Boolean).forEach((name) => named.add(name));
    }
    const has = (file) => file && named.has(String(file.name || ''));
    const everything = has(pkg.combined);
    const letterAndCv = everything || has(pkg.letter_cv_combined) || has(pkg.cv_letter_combined);
    const allExtras = everything || has(pkg.attachments_combined);
    for (const doc of docs) {
      // Attachments wait with the letter in the field that takes both (Track B, 2026-12-12): not "no field".
      doc.field = ((doc.kind === 'letter' && !doc.file) || doc.kind === 'attachment') && waitingLetter || has(doc.file)
        || (doc.kind !== 'attachment' && letterAndCv) || (doc.kind === 'attachment' && allExtras);
    }
    const missing = docs.filter((doc) => !doc.field).map((doc) => (doc.kind === 'attachment' ? doc.label
      : `${doc.label}${doc.file ? ` (${doc.file.name})` : ''}`));
    const text = !missing.length ? '' : !uploads.length
      ? `This page has no upload field, so no document was attached: ${missing.join(', ')}. That is expected when the form asks for no documents.`
      : `No field on this page for: ${missing.join(', ')}. That is expected when the form has no such field.`;
    return { documents: docs.map(({ kind, label, field }) => ({ kind, label, field: Boolean(field) })), missing, text };
  }

  // After "letter-ready": what happened to the cover letter on this page, in plain words (Real Use Fixes chat).
  function letterReport(fields, pkg) {
    const title = 'Cover letter not attached';
    if (!fields || !pkg) {
      return { state: 'not_filled', title, message: 'The form could not be filled again after the letter was ready. '
        + 'Open the jobfilter panel on the form and click Fill, or attach the letter yourself.' };
    }
    const letter = pkg.letter || pkg.cv_letter_combined || pkg.letter_cv_combined || pkg.combined;
    const names = [pkg.letter, pkg.combined, pkg.letter_cv_combined, pkg.cv_letter_combined].filter(Boolean)
      .map((file) => String(file.name || ''));
    const uploads = fields.filter((field) => field.kind === 'file' && !field.uploadWarning);
    const holds = (field) => String(field.value || '').split(/, |\n/).some((name) => names.includes(name.trim()));
    const label = (field) => String(field.label || 'upload').replace(/^[\s*]+|[\s*]+$/g, '');
    const done = uploads.find((field) => field.status === 'attached' && holds(field));
    if (done) {
      return { state: 'attached', title: 'Letter attached', message: `${String(done.value).split(/, |\n/).find((name) => names.includes(name.trim()))} `
        + `is in "${label(done)}". Check the cover letter and every form field before you submit.` };
    }
    const unsure = uploads.find((field) => field.status === 'unconfirmed' && holds(field));
    if (unsure) {
      return { state: 'unconfirmed', title: 'Check the cover letter upload', message: `The letter was put into "${label(unsure)}", `
        + 'but the page does not show its name. Check the upload before you submit.' };
    }
    const warning = fields.find((field) => field.uploadWarning && field.key === 'letter' && /cover letter/i.test(String(field.value || '')));
    if (warning) return { state: 'not_attached', title, message: `${warning.value}.` };
    if (pkg.letter_hold && pkg.writer_open) {
      // Writer B (2026-12-12): Claude's letter waits only for its "decide" marks and open fields.
      const marks = (pkg.writer_marks || []).map((item) => item.kind === 'field' ? `fill ${item.text}` : `"${item.text}"`);
      return { state: 'hold', title: 'Letter has open marks', message: 'The letter is attached when you have decided '
        + `its open marks in the jobfilter letter window${marks.length ? `: ${marks.join('; ')}` : ''}.` };
    }
    if (pkg.letter_hold) {
      // Output quality, 2026-12-10: the standard letter is held until the person chooses in the jobfilter window.
      return { state: 'hold', title: 'Letter needs you', message: 'Claude\'s drafts did not pass the checks, so the '
        + 'standard letter is held and nothing was attached. In the jobfilter window choose "Write again" or "Use the '
        + `standard letter anyway".${pkg.letter_reason ? ` Why: ${pkg.letter_reason}` : ''}` };
    }
    if (pkg.letter_pending || !letter) {
      return { state: 'pending', title, message: 'The letter is not in the form data yet. In the jobfilter window click '
        + '"Update PDFs and form data", then click Fill in the jobfilter panel.' };
    }
    const tried = uploads.find((field) => holds(field));
    if (tried) {
      return { state: 'not_attached', title, message: `The letter could not be attached to "${label(tried)}" (${tried.status}). `
        + `Attach ${letter.name} yourself.` };
    }
    if (uploads.some((field) => field.status === 'waiting_letter')) {
      return { state: 'pending', title, message: 'The upload field still waits for the letter. Click Fill in the jobfilter panel.' };
    }
    return { state: 'no_field', title: 'No field for the cover letter', message: 'This form has no upload field for a cover '
      + 'letter, so the letter was not attached. That is expected when the form does not ask for one.' };
  }

  function decide(look, context) {
    if (look.known >= 3 || look.files >= 1) return { action: 'fill' };
    if (look.password) return { action: 'ask', reason: 'This page asks for a login. Sign in; the form is filled as soon as it opens.' };
    const link = look.links[0];
    // An ad page with an "Apply" link: the person reads the ad first and clicks it (Farzad, 2026-12-08: the page jumped
    // straight to the form). Following the link by itself happens only when the setting asks for it.
    if (link && context.hops < 2 && !NO_FOLLOW.test(context.host || '')) {
      if (context.follow) return { action: 'follow', url: link };
      return { action: 'read', reason: 'Read the ad. When you are ready, click "Apply" on the page: the form is filled as soon as it opens.' };
    }
    if (look.captcha) return { action: 'ask', reason: 'This page shows a CAPTCHA. Solve it; the form is filled as soon as it opens.' };
    // Only a button that opens the form on this page (Forms fix, HQ 2026-12-12): the person clicks it; the extension
    // never does, and fills the form when it appears.
    if (look.button) return { action: 'button', reason: `Click ${look.button} on the page; I fill the form that opens.` };
    return { action: 'ask', reason: 'No application form found here. Click "Bewerben" yourself; the form is filled as soon as it opens.' };
  }

  function summary(fields) {
    const count = (statuses, kinds) => fields.filter((f) => statuses.includes(f.status) && (!kinds || kinds.includes(f.kind))).length;
    return {
      filled: count(['filled', 'pick']), attached: count(['attached']),
      open: count(['unknown', 'no_match', 'no_value'], ['text', 'textarea', 'select', 'radio']),
      consent: count(['consent']),
      manualUploads: fields.filter((f) => f.kind === 'file' && f.status === 'manual').length,
    };
  }

  // Which filled or open fields may be watched so the answer bank can learn from them (Tracker and Answers chat: also
  // checkboxes and profile fields; the app lists a profile field only when its value differs from the profile).
  // Uploads, passwords, consent, marketing, data retention, gender, diversity, disability, health, ID and bank numbers
  // and fields about another person are never recorded.
  const ID_KEYS = new Set(['first_name', 'last_name', 'full_name', 'email', 'email_repeat', 'phone', 'street',
    'house_number', 'street_full', 'postal_code', 'city', 'postal_city', 'address_full', 'country', 'birth_date',
    'birth_day', 'birth_month', 'birth_year', 'salutation', 'academic_title', 'nationality', 'linkedin', 'xing',
    'github', 'website']);
  // Never recorded: the person's own choice (sensitive) and answers about another person.
  const NEVER_KEYS = new Set(['sensitive', 'referrer', 'other_person']);
  const NEVER_LEARN = /passwor|kennwort|captcha|datenschutz|privacy|consent|einwilligung|(?:nutzungs|teilnahme|geschaefts|geschäfts)bedingungen|terms (?:and|&|of)|\bagb\b|i agree|ich stimme|best[aä]tig|confirm|personenbezogen|newsletter|gender|geschlecht|pronoun|sponsorship|visa\b|visum|aufenthalt|disab|behinder|ethnic|race\b|veteran|religio|nationalit|staatsangeh|sexual|orientation|gesundheitlich|gesundheitszustand|krankheit|erkrank|schwanger|pregnan|personalausweis|ausweisnummer|reisepass|passport|steuer-?id|steuernummer|sozialversicherung|social security|\biban\b|\bbic\b|kontonummer|bankverbindung|bank account|kreditkarte|credit card|notfallkontakt|emergency contact|referenzperson|\breferee/i;
  const JUNK_LABEL = /^\s*(?:(?:bitte\s+)?(?:aus)?w[aä]hlen|select(?:\.\.\.)?|choose|please select|option|(?:sprache|language)(?:\s+(?:aus)?w[aä]hlen|\s+select)?)\s*\*?\s*$|^(\w+)(?:\s+\1){1,}\b/i;
  function observable(field) {
    if (!field || !['text', 'textarea', 'select', 'radio', 'checkbox'].includes(field.kind)) return false;
    if (field.source === 'cv') return false; // CV entries come from the CV data, not from the answer bank
    if (field.key && NEVER_KEYS.has(field.key)) return false;
    const label = String(field.label || '');
    // A date part ("Tag", "Monat") and a checkbox of a group are named by their group in the page.
    if (field.kind === 'checkbox' || /^(?:tag|monat|jahr|day|month|year)$/i.test(label.trim())) return !NEVER_LEARN.test(label);
    return (label.match(/\p{L}/gu) || []).length >= 4 && !NEVER_LEARN.test(label) && !JUNK_LABEL.test(label);
  }

  const api = {
    observable,
    matchPackage, pickPackage, assignFiles, isOtherDocument: (label) => OTHER_DOCUMENT.test(norm(label)), documentReport, uploadReport, letterReport, tokens, decide, summary, pageKey, sameFieldLabel, claudeFieldMode,
    bestFieldForQuestion,
    claudeAvailability, cachedClaudeAvailability,
    looksLikeApplication, isJobBoard,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.JF = api;
})(typeof window !== 'undefined' ? window : globalThis);
