// jobfilter form filler. Runs inside the page (every frame). Local only: no network, no submit.
(() => {
  if (window.__jfFiller && window.__jfFiller.version === 1) return;

  const norm = (value) => (value || '').toString().toLowerCase()
    .replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss')
    .replace(/[­​]/g, '').replace(/[*:()\[\]"„“”]/g, ' ').replace(/[\s ]+/g, ' ').trim();

  // Order matters: the first rule that matches wins.
  // A text area for a message to the employer ("Nachricht an den Arbeitgeber", "Ihre Nachricht", "Message to the
  // recruiter"): it takes the letter's text like a cover-letter box (Forms fix, HQ 2026-12-12).
  const MESSAGE_LABEL = /^(?:ihre |deine |persoenliche |kurze |zusaetzliche )?nachricht\b|nachricht an (?:den |die |das )?(?:arbeitgeber|unternehmen|recruiter|personal|ansprechpartner|firma|team)|mitteilung an (?:den |die |das )?(?:arbeitgeber|unternehmen|recruiter)|^(?:your |personal |a )?message\b|message (?:to|for) (?:the )?(?:employer|recruiter|hiring|company|team)/;
  const RULES = [
    ['skip', /captcha|passwor[dt]|kennwort|suchbegriff|\bsuche\b|\bsearch\b|newsletter|gutschein|coupon/],
    ['phone_country', /laendervorwahl|landesvorwahl|internationale vorwahl|vorwahl|country code|phone code|dial(l)?ing code|dial code/],
    ['email_repeat', /(mail).*(wiederhol|bestaetig|confirm|repeat|erneut)|(wiederhol|bestaetig|confirm|repeat).*(mail)/],
    // The text of the application e-mail on a job board ("E-Mail-Text", "Text Ihrer E-Mail", "Bewerbungstext"): a text
    // area for the letter, not the address (Track B, HQ 2026-12-12: the site's default text stayed on a real form).
    ['cover_letter_text', /^e-?mail-?text\b|^text (?:ihrer |der |deiner )?e-?mail|bewerbungstext|anschreibentext|^ihr anschreiben\b/],
    ['email', /e-?mail|\bmail\b/],
    ['phone', /telefon|handy|mobil|\bphone\b|\btel\b|rufnummer/],
    ['full_name', /vor- und nachname|vor und nachname|vor- & nachname|full ?name|vollstaendiger name|^(ihr |dein )?name$/],
    ['first_name', /vorname|first ?name|given ?name|\bfname\b|rufname/],
    ['last_name', /nachname|familienname|last ?name|surname|family ?name|\blname\b|zuname/],
    ['salutation', /anrede|salutation/],
    ['academic_title', /akademischer titel|akad\. titel|^titel$|^title$/],
    ['birth_place', /geburtsort|place of birth/],
    ['birth_day', /^(?:geburts)?tag$|^birth day$|^day of birth$/],
    ['birth_month', /^(?:geburts)?monat$|^birth month$|^month of birth$/],
    ['birth_year', /^(?:geburts)?jahr$|^birth year$|^year of birth$/],
    ['birth_date', /geburtsdatum|geburtstag|date of birth|birthday|\bdob\b|geboren am/],
    ['nationality', /staatsangehoerigkeit|nationalitaet|nationality|citizenship/],
    ['street_full', /strasse.*(haus|nr)|street.*(number|no\b)|address ?line ?1|adresszeile ?1|anschrift ?1/],
    ['house_number', /hausnummer|house ?number|hausnr|haus-nr/],
    ['street', /strasse|\bstreet\b/],
    ['postal_city', /(plz|postleitzahl).*(ort|stadt)|zip.*city|postal.*city/],
    ['postal_code', /\bplz\b|postleitzahl|postal ?code|postcode|\bzip\b/],
    ['city', /^current location\b/],
    ['city', /wohnort|\bort\b|\bstadt\b|\bcity\b|\btown\b/],
    ['work_authorisation_text', /authori[sz]ed to work|eligible to work|permitted to work|entitled to work|work authori[sz]ation|work permit|arbeitserlaubnis|arbeitsberechtigung/],
    ['country', /\bland\b|\bcountry\b/],
    ['address_full', /adresse|anschrift|\baddress\b/],
    ['source', /aufmerksam.*(?:geworden|durch)|wie.*(?:von uns|stelle).*(?:erfahren|gefunden)|how did you hear|referral source|linkedin.*indeed.*stepstone.*xing/],
    ['linkedin', /linkedin/],
    ['xing', /xing/],
    ['github', /github/],
    ['website', /website|homepage|portfolio|webseite/],
    ['german_level', /deutschkenntnisse|deutsch.*niveau|^deutsch.*(?:grundkenntnisse|fliessend|verhandlungssicher|muttersprache)|german.*(?:skills|level|proficiency)/],
    ['english_level', /englischkenntnisse|englisch.*niveau|english.*(?:skills|level|proficiency)|(?:skills|level|proficiency).*english/],
    ['disability', /behinderung|schwerbehindert|schwerbehinderung|disabilit(?:y|ies)|disabled/],
    ['highest_education', /highest (?:level of )?education|highest degree|hoechster bildungsabschluss|hochschulabschluss/],
    ['current_employment', /current employment|current position|derzeitige beschaeftigung|aktuelle beschaeftigung/],
    ['other_languages', /other languages|additional languages|weitere sprachen|anderen sprachen|ausser.*(?:deutsch|englisch).*sprachen/],
    ['spoken_languages', /which languages?\b|language\(s\)|welche sprache|languages? (?:do|can) you|languages you (?:speak|write)|(?:speak|write) fluently|sprachen (?:sprechen|beherrschen)|sprechen sie fliessend|gesprochene sprachen|languages spoken/],
    ['notice_period', /kuendigungsfrist|notice period/],
    ['start_day', /^(?:eintritts|start )?tag$|^available day$/],
    ['start_month', /^(?:eintritts|start )?monat$|^available month$/],
    ['start_year', /^(?:eintritts|start )?jahr$|^available year$/],
    ['start_date', /fruehestmoeglicher eintrittstermin|eintrittsdatum|verfuegbar ab|earliest start date|available from|notice period\s*\/\s*availability|starttermin|start ?date|startdatum|moeglicher beginn|\bstarten\b|wann.*(?:beginnen|starten|anfangen)/],
    ['salary', /gehalt|salary|verguetung|compensation|verdienen|jahresbrutto|gesamtverguetung/],
    ['cover_letter_text', /anschreiben|motivationsschreiben|motivation letter|cover ?letter/],
    // A message to the employer in the form (Forms fix, HQ 2026-12-12): a text area only (see below).
    ['cover_letter_text', MESSAGE_LABEL],
  ];
  // Extended form filling only (setting extended_form_filling): German labels of employer portals that RULES miss.
  // Asked after RULES, so they never change what the standard filler recognises.
  const EXTENDED_RULES = [
    ['start_date', /eintrittstermin|eintrittszeitpunkt|einstiegstermin|einstiegsdatum|startzeitpunkt/],
    ['source', /wie .*(?:position|job|stellenanzeige|anzeige|ausschreibung).*(?:gefunden|erfahren)|\bwo\b.*(?:von uns|stelle|position|job|anzeige).*(?:erfahren|gefunden|gesehen)|bewerbungsquelle/],
    ['current_title', /^(?:aktuelle|derzeitige|jetzige) (?:position|berufsbezeichnung|stelle|taetigkeit)\b|^(?:current|present) (?:job )?title\b/],
    ['current_employer', /^(?:aktueller|derzeitiger|jetziger) arbeitgeber\b|^(?:aktuelles|derzeitiges) unternehmen\b|^(?:current|present) (?:employer|company)\b/],
    // From the read-only check of real Personio pages (Form Filling follow-up, 2026-11-29).
    ['residence', /^wohnsitz\b|^wohnsitzland\b|^land des wohnsitzes\b|^country of residence\b/],
    ['graduation_date', /voraussichtliche[sr]? (?:studien)?abschluss|(?:studien)?abschlussdatum|abschluss voraussichtlich|expected graduation|graduation date/],
    ['gender', /^geschlecht\b|^gender\b/],
    ['hourly_rate', /stundenlohn|stundensatz|hourly (?:rate|wage)/],
    ['weekly_hours', /wochenstunden|stunden(?:anzahl|zahl|umfang)? ?(?:pro|je|in der|\/) ?woche|wochenarbeitszeit|hours per week|weekly hours/],
    ['referrer', /empfehlung|empfohlen|referred by|referr(?:er|al) name|name des mitarbeiters/],
    ['preferred_location', /^(?:bevorzugter |gewuenschter |wunsch)?(?:standort|einsatzort|arbeitsort)\b|^preferred (?:location|office)\b/],
  ];
  // Recognised, never written: the person's own choice or a sensitive answer (panel status "yours").
  const PERSON_ONLY = new Set(['gender', 'hourly_rate', 'weekly_hours', 'referrer', 'preferred_location', 'other_person', 'sensitive']);
  // A language dropdown named only "Sprachkenntnisse" whose options all name one language and a level.
  const languageOfOptions = (labels, options) => {
    if (!labels.some((text) => /sprach(?:kenntnisse|niveau)|language (?:skills|level|proficiency)/.test(norm(text)))) return null;
    const named = options.map((text) => norm(text)).filter((text) => text && !/bitte|auswaehlen|please|select/.test(text));
    if (named.length < 2) return null;
    if (named.every((text) => /\bdeutsch|\bgerman/.test(text))) return 'german_level';
    if (named.every((text) => /\benglisch|\benglish/.test(text))) return 'english_level';
    return null;
  };
  // A file input whose own label says only "document" or "upload": its field name tells more (softgarden "cv-file").
  const GENERIC_UPLOAD = /^(?:dokument|document|datei|file|upload|dateien|files|hochladen|anhang|attachment)$/;
  // Extended form filling only: uploads FILE_RULES miss. A picture upload (join.com "Profilbild") is never a place for
  // the CV; further attachments may be named only in the field name (softgarden "attachments:uploadForm:upload").
  const EXTENDED_FILE_RULES = [
    ['photo', /profilbild|profilfoto|profile (?:picture|photo|image)|\bfoto\b|lichtbild|\bavatar\b/],
    ['attachments', /\battachments?\b|anhaenge|anhang\b|\bbeilagen\b/],
  ];
  const AUTOCOMPLETE = {
    'given-name': 'first_name', 'family-name': 'last_name', 'name': 'full_name', 'email': 'email',
    'tel': 'phone', 'tel-national': 'phone', 'street-address': 'address_street', 'address-line1': 'street_full',
    'postal-code': 'postal_code', 'address-level2': 'city', 'country-name': 'country', 'country': 'country',
    'bday': 'birth_date', 'bday-day': 'birth_day', 'bday-month': 'birth_month', 'bday-year': 'birth_year',
    'honorific-prefix': 'salutation',
  };
  const FILE_RULES = [
    // A document the package never holds: named before the broad "zeugnis" and "nachweis" words, never filled.
    ['other_document', /fuehrungszeugnis|polizeilich|certificate of (?:good )?conduct|police (?:clearance|certificate|record)|criminal record|gesundheitszeugnis|gesundheitsausweis|gesundheitspass|schufa|bonitaet|impf|masern|immunisierung|immunitaet|vaccin|immuni[sz]ation|infektionsschutz/],
    ['residence', /passport|reisepass|\bvisum\b|\bvisa\b|aufenthaltstitel|aufenthaltserlaubnis|aufenthaltsdokument|residence (?:permit|document)|proof of (?:residence|work authori[sz]ation)|work (?:permit|authori[sz]ation)/],
    ['documents', /application documents|bewerbungsunterlagen/],
    ['photo', /application picture|bewerbungsfoto|application photo|portrait/],
    ['cv', /lebenslauf|\bcv\b|resume|curriculum|vita/],
    ['letter', /anschreiben|motivationsschreiben|cover ?letter|bewerbungs?schreiben/],
    ['attachments', /zeugnis|zertifikat|anlage|weitere|sonstige|certificate|additional|other|nachweis|unterlagen|dokument|document/],
  ];
  const SYNONYMS = {
    deutschland: ['germany', 'deutschland', 'de', 'deu', 'ger', 'bundesrepublik deutschland'],
    no: ['no', 'nein'],
    herr: ['herr', 'mr', 'mr.', 'mann', 'maennlich', 'male'],
    frau: ['frau', 'ms', 'ms.', 'mrs', 'mrs.', 'weiblich', 'female'],
    'bundesagentur fuer arbeit': ['bundesagentur fuer arbeit', 'agentur fuer arbeit', 'arbeitsagentur', 'jobboerse', 'jobboerse der bundesagentur fuer arbeit'],
    xing: ['xing'], linkedin: ['linkedin'], indeed: ['indeed'], stepstone: ['stepstone'],
    'karriereseite des unternehmens': ['company website', 'company career site', 'careers page', 'career site', 'company careers page',
      'karriereseite', 'karriereseite des unternehmens', 'unternehmenswebsite', 'finanz informatik website',
      'karriereportal', 'webseite', 'website', 'homepage', 'internet'],
  };

  // Dialling codes with the country's English and German name (Real Use Fixes 2: a phone number with its own
  // country control). Countries whose national numbers start with a trunk 0 ("0151 ...") are in TRUNK_ZERO.
  const DIAL = [
    ['49', 'Germany', 'Deutschland'], ['43', 'Austria', 'Österreich'], ['41', 'Switzerland', 'Schweiz'], ['423', 'Liechtenstein', 'Liechtenstein'],
    ['33', 'France', 'Frankreich'], ['31', 'Netherlands', 'Niederlande'], ['32', 'Belgium', 'Belgien'], ['352', 'Luxembourg', 'Luxemburg'],
    ['44', 'United Kingdom', 'Vereinigtes Königreich'], ['353', 'Ireland', 'Irland'], ['39', 'Italy', 'Italien'], ['34', 'Spain', 'Spanien'],
    ['351', 'Portugal', 'Portugal'], ['45', 'Denmark', 'Dänemark'], ['46', 'Sweden', 'Schweden'], ['47', 'Norway', 'Norwegen'],
    ['358', 'Finland', 'Finnland'], ['354', 'Iceland', 'Island'], ['48', 'Poland', 'Polen'], ['420', 'Czechia', 'Tschechien'],
    ['421', 'Slovakia', 'Slowakei'], ['36', 'Hungary', 'Ungarn'], ['40', 'Romania', 'Rumänien'], ['359', 'Bulgaria', 'Bulgarien'],
    ['30', 'Greece', 'Griechenland'], ['385', 'Croatia', 'Kroatien'], ['386', 'Slovenia', 'Slowenien'], ['381', 'Serbia', 'Serbien'],
    ['387', 'Bosnia and Herzegovina', 'Bosnien und Herzegowina'], ['389', 'North Macedonia', 'Nordmazedonien'], ['355', 'Albania', 'Albanien'],
    ['370', 'Lithuania', 'Litauen'], ['371', 'Latvia', 'Lettland'], ['372', 'Estonia', 'Estland'], ['380', 'Ukraine', 'Ukraine'],
    ['373', 'Moldova', 'Moldau'], ['375', 'Belarus', 'Belarus'], ['7', 'Russia', 'Russland'], ['90', 'Turkey', 'Türkei'],
    ['995', 'Georgia', 'Georgien'], ['374', 'Armenia', 'Armenien'], ['994', 'Azerbaijan', 'Aserbaidschan'], ['98', 'Iran', 'Iran'],
    ['964', 'Iraq', 'Irak'], ['963', 'Syria', 'Syrien'], ['961', 'Lebanon', 'Libanon'], ['962', 'Jordan', 'Jordanien'],
    ['972', 'Israel', 'Israel'], ['971', 'United Arab Emirates', 'Vereinigte Arabische Emirate'], ['966', 'Saudi Arabia', 'Saudi-Arabien'],
    ['20', 'Egypt', 'Ägypten'], ['212', 'Morocco', 'Marokko'], ['213', 'Algeria', 'Algerien'], ['216', 'Tunisia', 'Tunesien'],
    ['234', 'Nigeria', 'Nigeria'], ['233', 'Ghana', 'Ghana'], ['254', 'Kenya', 'Kenia'], ['251', 'Ethiopia', 'Äthiopien'],
    ['27', 'South Africa', 'Südafrika'], ['91', 'India', 'Indien'], ['92', 'Pakistan', 'Pakistan'], ['880', 'Bangladesh', 'Bangladesch'],
    ['94', 'Sri Lanka', 'Sri Lanka'], ['93', 'Afghanistan', 'Afghanistan'], ['86', 'China', 'China'], ['852', 'Hong Kong', 'Hongkong'],
    ['886', 'Taiwan', 'Taiwan'], ['81', 'Japan', 'Japan'], ['82', 'South Korea', 'Südkorea'], ['84', 'Vietnam', 'Vietnam'],
    ['66', 'Thailand', 'Thailand'], ['62', 'Indonesia', 'Indonesien'], ['60', 'Malaysia', 'Malaysia'], ['63', 'Philippines', 'Philippinen'],
    ['65', 'Singapore', 'Singapur'], ['61', 'Australia', 'Australien'], ['64', 'New Zealand', 'Neuseeland'], ['1', 'United States', 'Vereinigte Staaten'],
    ['1', 'Canada', 'Kanada'], ['52', 'Mexico', 'Mexiko'], ['55', 'Brazil', 'Brasilien'], ['54', 'Argentina', 'Argentinien'],
    ['57', 'Colombia', 'Kolumbien'], ['56', 'Chile', 'Chile'], ['51', 'Peru', 'Peru'], ['58', 'Venezuela', 'Venezuela'],
  ];
  const TRUNK_ZERO = new Set(['49', '43', '41', '423', '33', '31', '32', '44', '353', '46', '358', '40', '359', '385', '386', '381', '387',
    '389', '380', '90', '995', '374', '994', '98', '964', '963', '961', '962', '972', '971', '966', '20', '212', '213', '234', '233',
    '254', '251', '27', '91', '92', '880', '94', '93', '86', '886', '81', '82', '84', '66', '62', '60', '63', '61', '64', '55', '54']);
  // The phone number of the profile split into its country and its national number without its leading 0 ("151 2345678" after "+49"). A number without
  // a code is in the profile's country. Null when the country is not known.
  const phoneParts = (profile) => {
    const raw = String(profile.phone || '').trim();
    if (!raw) return null;
    const home = norm(profile.country || '');
    const named = (entry) => [entry[1], entry[2]].map(norm).includes(home)
      || (SYNONYMS[home] || []).includes(norm(entry[1]));
    let entry = null;
    let rest = raw;
    if (/^\s*(?:\+|00)/.test(raw)) {
      const digits = raw.replace(/^\s*(?:\+|00)/, '').replace(/\D/g, '');
      const found = DIAL.filter(([code]) => digits.startsWith(code)).sort((a, b) => b[0].length - a[0].length);
      if (!found.length) return null;
      const code = found[0][0];
      entry = found.filter((item) => item[0] === code).find(named) || found[0];
      // The number after the code, as the person wrote it ("+49 (0) 151 234" -> "151 234").
      let left = code.length;
      rest = raw.replace(/^\s*(?:\+|00)/, '').replace(/^[^\d]*/, '');
      while (left > 0 && rest) { if (/\d/.test(rest[0])) left -= 1; rest = rest.slice(1); }
      rest = rest.replace(/^\s*(?:\(0\))?[\s.-]*/, '');
    } else {
      entry = DIAL.find(named) || null;
      if (!entry) return null;
      rest = raw.replace(/^0+/, '');
    }
    const trunk = TRUNK_ZERO.has(entry[0]);
    const national = rest.trim().replace(/\s+/g, ' ').replace(trunk ? /^0+\s*/ : /^$/, '');
    if (!national) return null;
    return { code: entry[0], names: [entry[1], entry[2]], national };
  };
  // What a country-code control is matched with: "Germany +49", "Deutschland (+49)", "+49", "DE +49".
  const phoneCountryValues = (parts) => (parts ? [parts.names[0], parts.names[1], `+${parts.code}`] : []);
  // The English and German name of a country of the profile ("Deutschland" also as "Germany").
  const countryNames = (value) => {
    const wanted = norm(value);
    if (!wanted) return [];
    const entry = DIAL.find((item) => [item[1], item[2]].map(norm).includes(wanted) || (SYNONYMS[wanted] || []).includes(norm(item[1])));
    return entry ? [...new Set([String(value), entry[1], entry[2]])] : [String(value)];
  };

  const allElements = (root, selector, out = []) => {
    root.querySelectorAll(selector).forEach((el) => out.push(el));
    root.querySelectorAll('*').forEach((el) => { if (el.shadowRoot) allElements(el.shadowRoot, selector, out); });
    return out;
  };

  const visible = (el) => {
    if (el.type === 'file') {
      // The control itself can be hidden behind its upload button, but an inactive wizard step is not a field.
      for (let parent = el.parentElement; parent; parent = parent.parentElement) {
        const style = getComputedStyle(parent);
        if (parent.hidden || parent.inert || style.display === 'none' || style.visibility === 'hidden') return false;
      }
      return true;
    }
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    const box = el.getBoundingClientRect();
    return box.width > 1 && box.height > 1;
  };

  const shortText = (node, limit = 140) => {
    const text = (node && (node.innerText || node.textContent) || '').replace(/\s+/g, ' ').trim();
    return text.length <= limit ? text : '';
  };

  const isUploadHint = (text) => {
    const value = norm(text);
    // "Choose a file or drop it here" (SmartRecruiters, 2026-12-18): both upload boxes had only this text, so the CV
    // reader at the top took the CV and the "Resume" box the letter.
    if (/^(?:choose|select) a file(?: or drop it here)?$|^datei (?:auswaehlen|waehlen)(?: oder hierher ziehen)?$/.test(value)) return true;
    return /^(?:attach|anhaengen|upload file|upload options|or|oder|datei hochladen|choose file|browse|max(?:imal)?\.?\s*\d+(?:[.,]\d+)?\s*mb|hier kannst du dateien ziehen und ablegen)$/.test(value)
      || /^(?:drag|drop).*(?:file|datei)|^(?:file|datei).*(?:drag|drop)/.test(value);
  };

  const labelTexts = (el) => {
    const texts = [];
    const push = (text) => { const t = (text || '').replace(/\s+/g, ' ').trim(); if (t && !texts.includes(t)) texts.push(t); };
    // Stable order: ARIA reference, explicit label, wrapping label, ARIA label,
    // nearest preceding label, placeholder, then technical name/id.
    (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).forEach((id) => {
      const root = el.getRootNode();
      const node = root.getElementById ? root.getElementById(id) : document.getElementById(id);
      push(shortText(node, 200));
    });
    const root = el.getRootNode();
    if (el.id && root.querySelectorAll) {
      for (const label of root.querySelectorAll('label[for]')) {
        if (label.htmlFor === el.id) push(shortText(label, 1000));
      }
    }
    const wrapping = el.closest && el.closest('label');
    if (wrapping) push(shortText(wrapping, 1000));
    push(el.getAttribute('aria-label'));
    // An upload input labelled only "Attach" sits in a group named by its heading ("Cover Letter", Greenhouse;
    // Real Use Fixes 2): the group's name, when the group holds this one file input.
    if (el.type === 'file') {
      // A container that names the upload in its test id, across shadow roots (SmartRecruiters, 2026-12-18:
      // data-test="easy-apply-container" is the CV reader, "resume-upload-container" the CV's own box).
      for (let node = el, depth = 0; node && depth < 15; depth += 1) {
        node = node.parentNode && node.parentNode.host ? node.parentNode.host : node.parentNode;
        const tag = node && node.getAttribute ? String(node.getAttribute('data-test') || '') : '';
        if (/easy-?apply/i.test(tag)) { push('Easy Apply: Lebenslauf automatisch auslesen'); break; }
        if (/resume|cv-upload|lebenslauf/i.test(tag)) { push('Resume'); break; }
      }
      // perbility / mein-check-in (an employer, 2026-12-18): the file input sits in a canvas outside the form; its place
      // is the element "uploaderPos_<base>" in the table row whose first cell holds the field's name.
      const base = (el.id || '').replace(/_uploader$/, '');
      if (base && base !== el.id) {
        const pos = document.getElementById('uploaderPos_' + base);
        const row = pos && pos.closest('tr');
        const name = row && row.cells && row.cells[0] ? shortText(row.cells[0], 200) : '';
        if (name) push(name.replace(/\s*\*$/, ''));
      }
      // The button right in front of a hidden file input names it ("Upload CV", "Add more documents (optional)";
      // XING Easy Apply, real run 2026-12-18: both inputs got the heading "Your documents" and the CV went nowhere).
      const prev = el.previousElementSibling;
      if (prev && !prev.querySelector('input, select, textarea')) {
        const buttons = [prev.matches('button, [role="button"]') ? prev : null,
          ...prev.querySelectorAll('button, [role="button"]')].filter(Boolean);
        const named = buttons.map((button) => shortText(button, 120))
          .find((text) => text && !isUploadHint(text)
            && /lebenslauf|\bcv\b|resume|anschreiben|cover letter|dokument|document|unterlagen|anlage|zeugnis|datei|file/.test(norm(text)));
        if (named) push(named);
      }
      let group = el.parentElement;
      for (let depth = 0; depth < 6 && group && group !== document.body; depth += 1, group = group.parentElement) {
        if (group.querySelectorAll('input[type="file"]').length > 1) break;
        const named = (group.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)
          .map((id) => shortText(document.getElementById(id), 200)).filter((text) => text && !isUploadHint(text));
        const legend = group.tagName === 'FIELDSET' ? shortText(group.querySelector(':scope > legend'), 200) : '';
        if (named.length || (legend && !isUploadHint(legend))) { push(named[0] || legend); break; }
      }
      // The upload's name stands beside one of its containers ("Anschreiben" next to a drop zone whose own label
      // says only "Upload file"; 2026-12-08): the text of a neighbour without controls, as long as the container
      // holds this one file input.
      if (!texts.some((text) => !isUploadHint(text))) {
        let box = el.parentElement;
        for (let depth = 0; depth < 8 && box && box.parentElement && box !== document.body; depth += 1, box = box.parentElement) {
          const parent = box.parentElement;
          if (parent.querySelectorAll('input[type="file"]').length > 1) break;
          const beside = Array.from(parent.children)
            .filter((child) => child !== box && !child.querySelector('input, select, textarea'))
            .map((child) => shortText(child, 400)).filter((text) => text && !isUploadHint(text));
          if (beside.length) { push(beside[0]); break; }
        }
      }
      // Without such a group: the nearest heading in front of the upload, when no other upload lies between them
      // ("<h3>Cover letter</h3>" above a drop zone).
      if (!texts.some((text) => !isUploadHint(text))) {
        const scope = el.closest('section, fieldset, form') || document.body;
        const before = Array.from(scope.querySelectorAll('h1, h2, h3, h4, h5, h6, input[type="file"]'))
          .filter((item) => item !== el && (item.compareDocumentPosition(el) & 4));
        const last = before[before.length - 1];
        if (last && last.tagName !== 'INPUT') push(shortText(last, 120));
      }
    }
    let node = el.parentElement;
    for (let depth = 0; depth < 2 && node; depth += 1, node = node.parentElement) {
      if (node.querySelectorAll('input:not([type="hidden"]), select, textarea').length > 1) break;
      const preceding = Array.from(node.querySelectorAll('label, legend, h1, h2, h3, h4, h5, h6'))
        .filter((candidate) => candidate !== wrapping && !candidate.contains(el) && (candidate.compareDocumentPosition(el) & 4))
        .map((candidate) => shortText(candidate, 200)).filter(Boolean).reverse();
      const useful = preceding.find((text) => !isUploadHint(text));
      if (useful) { push(useful); break; }
    }
    push(el.getAttribute('placeholder'));
    push(technicalText(el));
    const useful = texts.filter((text) => !isUploadHint(text));
    if (useful.length) return useful;
    if (el.type === 'file') return texts.slice(0, 1);
    return [];
  };

  const adjustBareNameFields = (fields) => {
    if (!fields.some((field) => field.key === 'first_name')) return fields;
    for (const field of fields) {
      if (field.key === 'full_name' && /^(?:ihr |dein )?name$/.test(norm(field.label))) field.key = 'last_name';
    }
    return fields;
  };

  const uploadLimits = (el) => {
    let node = el;
    for (let depth = 0; depth < 5 && node.parentElement; depth += 1) {
      node = node.parentElement;
      if (node.querySelectorAll('input[type="file"]').length > 1) break;
      const text = norm(node.innerText || node.textContent || '');
      if (text.length > 700) break;
      const count = /(?:bis zu|maximal|max\.?|hoechstens|up to)\s*(\d+)\s*(?:zusaetzliche |weitere |additional )?(?:dateien|dokumente|files|documents|anhaenge)/.exec(text);
      const size = /(\d+(?:[.,]\d+)?)\s*mb/.exec(text);
      if (count || size) return { maxFiles: count ? Number(count[1]) : null, maxMb: size ? Number(size[1].replace(',', '.')) : null };
    }
    return { maxFiles: null, maxMb: null };
  };

  const technicalText = (el) => [el.getAttribute('name'), el.id, el.getAttribute('data-testid'), el.getAttribute('data-name')]
    .filter(Boolean).join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_\-.\[\]]+/g, ' ');

  const matchRules = (rules, text) => {
    const value = norm(text);
    if (!value) return null;
    for (const [key, pattern] of rules) if (pattern.test(value)) return key;
    return null;
  };

  // A label that is only a date part ("Tag", "Monat", "Jahr") does not say whose date it is: the birth date, the start
  // date or a date of a CV entry. The small group around the control decides; without a clear group it stays unknown.
  const BARE_DATE_PART = /^(?:tag|monat|jahr)$/;
  const DATE_OWNER = [
    ['birth', /geburt|birth|\bdob\b|geboren/],
    ['start', /eintritt|einstieg|verfuegbar|available|availability|fruehest|starttermin|moeglicher beginn|earliest start/],
  ];
  const DATE_PART_WORDS = /^(?:tag|monat|jahr|day|month|year|tt|mm|jj|jjjj|yyyy|dd|datum|date)$/;
  const dateOwner = (el) => {
    let node = el.parentElement;
    for (let depth = 0; depth < 6 && node && node !== document.body; depth += 1, node = node.parentElement) {
      const controls = Array.from(node.querySelectorAll('input:not([type="hidden"]), select, textarea')).filter(visible);
      if (controls.length > 4) break;
      const texts = [];
      (node.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).forEach((id) => {
        const item = document.getElementById(id);
        if (item) texts.push(shortText(item, 80));
      });
      texts.push(node.getAttribute('aria-label') || '');
      const legend = node.tagName === 'FIELDSET' ? node.querySelector(':scope > legend') : null;
      if (legend) texts.push(shortText(legend, 80));
      // The nearest text in front of the control that holds no control and is not itself a date part.
      const before = Array.from(node.querySelectorAll('label, legend, h1, h2, h3, h4, h5, h6, p, span, strong, b, div'))
        .filter((item) => !item.contains(el) && !item.querySelector('input, select, textarea') && (item.compareDocumentPosition(el) & 4))
        .map((item) => shortText(item, 80)).filter((text) => text && !DATE_PART_WORDS.test(norm(text)));
      if (before.length) texts.push(before[before.length - 1]);
      for (const text of texts.map(norm).filter((text) => text && !DATE_PART_WORDS.test(text))) {
        for (const [owner, pattern] of DATE_OWNER) if (pattern.test(text)) return owner;
        return null; // the group is named, but not as a birth or start date (for example "Beginn" of a CV entry)
      }
    }
    return null;
  };
  // A field about another person: the employee who referred the applicant, a referee, an emergency contact, a
  // supervisor, a relative. Its label is often just "Vorname" or "E-Mail" under a heading such as
  // "Mitarbeiterempfehlung", so the person's own name and address would be written there (seen on a real
  // application, 2026-12-01). Such a field is never filled and never mapped; it stays with the person.
  const OTHER_LABEL = /empfehl|empfohlen|geworben|\breferr|notfall|emergency|next of kin|angehoerig|vorgesetzt|supervisor|fuehrungskraft|line manager|\breferenz(?:en|person|geber|kontakt)|\breferee|\breferences?\b(?! (?:number|no|id|code))|ansprechpartner|kontaktperson|contact person|erziehungsberechtigt|guardian|ehepartner|spouse|buerge|\b(?:mutter|vater|mother|father)\b|des mitarbeiters|der mitarbeiterin|of the employee|employee s name/;
  const OTHER_HEADING = /empfehl|empfohlen|geworben|\breferr|notfall|emergency|next of kin|\breferenz(?:en|person|geber|kontakt)|\breferee|^references?$|mitarbeiter(?:in|innen| innen)? werben/;
  let headingCache = null; // the page's headings, read once per pass (describe clears it)
  const otherPerson = (el, labels) => {
    if (labels.some((text) => OTHER_LABEL.test(norm(text)))) return true;
    // A small group around the field (a fieldset, a row, a card): its legend, its name or any text in front of the field.
    let node = el.parentElement;
    for (let depth = 0; depth < 6 && node && node !== document.body; depth += 1, node = node.parentElement) {
      const controls = Array.from(node.querySelectorAll('input:not([type="hidden"]), select, textarea')).filter(visible);
      if (controls.length > 6) break;
      const texts = [node.getAttribute('aria-label') || ''];
      (node.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).forEach((id) => {
        const item = document.getElementById(id);
        if (item) texts.push(shortText(item, 120));
      });
      const legend = node.tagName === 'FIELDSET' ? node.querySelector(':scope > legend') : null;
      if (legend) texts.push(shortText(legend, 120));
      Array.from(node.querySelectorAll('label, legend, h1, h2, h3, h4, h5, h6, p, span, strong, b'))
        .filter((item) => !item.contains(el) && !item.querySelector('input, select, textarea') && (item.compareDocumentPosition(el) & 4))
        .forEach((item) => texts.push(shortText(item, 120)));
      if (texts.some((text) => OTHER_LABEL.test(norm(text)))) return true;
    }
    // The nearest heading in front of the field names the section.
    let heading = null;
    if (!headingCache) headingCache = allElements(document, 'h1, h2, h3, h4, h5, h6, legend, [role="heading"]');
    for (const item of headingCache) {
      if (!(item.compareDocumentPosition(el) & 4)) break;
      if (visible(item) && shortText(item, 120)) heading = item;
    }
    return Boolean(heading && OTHER_HEADING.test(norm(shortText(heading, 120))));
  };
  const resolveDatePart = (el, labels, key) => {
    const match = /^(?:birth|start)_(day|month|year)$/.exec(key || '');
    if (!match) return key;
    const source = labels.map(norm).find((text) => matchRules(RULES, text)) || '';
    // "Geburtstag" on one text field asks for the whole date; only a dropdown or a two-character field is the day.
    if (source === 'geburtstag') return el.tagName !== 'SELECT' && !(el.maxLength > 0 && el.maxLength <= 2) ? 'birth_date' : key;
    if (!BARE_DATE_PART.test(source)) return key;
    const owner = dateOwner(el);
    return owner ? `${owner}_${match[1]}` : null;
  };

  const classify = (el, labels) => {
    const auto = (el.getAttribute('autocomplete') || '').toLowerCase().split(/\s+/).pop();
    if (AUTOCOMPLETE[auto]) return AUTOCOMPLETE[auto];
    if (el.type === 'email') return matchRules(RULES, labels.join(' ')) === 'email_repeat' ? 'email_repeat' : 'email';
    if (el.type === 'tel') return 'phone';
    for (const text of labels) { const key = matchRules(RULES, text); if (key) return resolveDatePart(el, labels, key); }
    return resolveDatePart(el, [technicalText(el)], matchRules(RULES, technicalText(el)));
  };

  // Extended form filling: the German portal rules, then the hints of the portal adapter (portals.js fieldHints).
  // The portal's own field names are the surer sign, so the hints come first.
  const extendedKey = (el, labels, options) => {
    for (const hint of options.hints || []) {
      if (hint.name && hint.name.test(el.getAttribute('name') || '')) return hint.key;
      if (hint.label && labels.some((text) => hint.label.test(norm(text)))) return hint.key;
    }
    if (options.rules) for (const text of labels) { const key = matchRules(options.rules, text); if (key) return key; }
    return null;
  };

  const classifyFile = (el, labels) => {
    for (const text of labels.concat([technicalText(el)])) { const key = matchRules(FILE_RULES, text); if (key) return key; }
    return null;
  };

  let counter = 0;
  const registry = new Map();
  const idFor = (el) => {
    if (!el.dataset.jfId) { counter += 1; el.dataset.jfId = `jf${counter}`; }
    registry.set(el.dataset.jfId, el);
    return el.dataset.jfId;
  };

  const isRequired = (el, labels) => el.required || el.getAttribute('aria-required') === 'true' || labels.some((t) => /\*\s*$|\(pflicht|pflichtfeld|required/i.test(t));

  // Some portals (including the University of Ulm) hide the real file input
  // inside a closed web component. The page exposes only an "Upload files"
  // button, so an extension cannot attach files through the DOM. Report such
  // controls explicitly as manual fields instead of silently omitting them.
  const manualUploadFields = (existing, options = {}) => {
    const fields = [];
    const uploadWords = /\bupload files?\b|\bdatei(?:en)? hochladen\b|\bdokument(?:e)? hochladen\b/i;
    for (const button of allElements(document, 'button, [role="button"]')) {
      if (!visible(button) || button.disabled) continue;
      const buttonText = [shortText(button, 120), button.getAttribute('aria-label'), button.getAttribute('title')]
        .filter(Boolean).join(' ');
      if (!uploadWords.test(buttonText)) continue;
      // Extended form filling: a drop zone around its own file input is that input (softgarden), not a second field.
      if (options.rules && button.querySelector('input[type="file"]')) continue;
      let node = button.parentElement;
      let candidate = '';
      let container = null;
      for (let depth = 0; depth < 5 && node; depth += 1, node = node.parentElement) {
        // A normal file input in the same control is already handled above.
        if (node.querySelector('input[type="file"]')) { container = null; break; }
        const lines = (node.innerText || node.textContent || '').split(/[\r\n]+/)
          .map((line) => line.replace(/\s+/g, ' ').trim()).filter(Boolean);
        candidate = lines.find((line) => !uploadWords.test(line) && matchRules(FILE_RULES, line)) || '';
        if (candidate) { container = node; break; }
      }
      if (!container && !button.closest('form')) continue;
      const rawLabel = candidate || shortText(button, 120) || 'Upload files';
      const label = rawLabel.replace(/\s*-\s*(?:no files? attached|\d+ files? attached).*$/i, '').trim();
      const key = matchRules(FILE_RULES, rawLabel);
      if (existing.some((field) => field.kind === 'file' && field.key === key && norm(field.label) === norm(label))) continue;
      const context = container ? (container.innerText || container.textContent || '') : rawLabel;
      const attached = /\b[1-9]\d*\s+files?\s+attached\b/i.test(context);
      fields.push({
        id: idFor(button), label, kind: 'file', key, required: /required|pflicht/i.test(context),
        filled: attached, manualOnly: true, multiple: key !== 'photo', accept: '', maxFiles: null, maxMb: null,
      });
    }
    return fields;
  };

  // options.exclude: controls another part (entries.js) fills; they are left out here.
  // Choices that are the person's alone (Real Use Fixes 2): consent, marketing, keeping the person's data for later
  // jobs, gender, diversity and disability. Never selected, ticked or typed by any part of the extension, whatever the
  // control (select, radio, checkbox, search dropdown); shown as "yours". The question, its description next to it
  // ("we will store your data for up to 2 years ... withdraw your consent") and its options are read.
  const SENSITIVE_TOPICS = [
    ['consent', /consent|einwillig|zustimm|i agree|ich stimme|agree to|i accept|accept the|privacy (?:policy|notice|statement)|datenschutz|data protection|\bgdpr\b|dsgvo|terms (?:and|&) conditions|nutzungsbedingungen|\bagb\b|widerruf|withdraw (?:your |my )?consent/],
    ['data retention', /(?:store|keep|retain|save|hold) (?:my|your) (?:data|information|details|cv|profile|application)|data retention|retention period|aufbewahr|(?:speichern|speicherung|aufbewahrung) (?:meiner|ihrer|deiner|der) (?:daten|unterlagen|bewerbung)|talent ?(?:pool|community|network)|bewerberpool|future (?:job |career )?(?:opportunit|openings|vacanc|positions|roles)|stay in (?:touch|the know|contact)|keep in touch|in kontakt bleiben|kuenftige (?:stellen|positionen|vakanzen|stellenangebote)|zukuenftige (?:stellen|positionen|stellenangebote|vakanzen)/],
    ['marketing', /newsletter|marketing (?:e-?mails?|communications?|messages|purposes|information)|werbezwecke|marketingzwecke|\bwerbung\b|job alerts?|(?:receive|erhalten) (?:news|updates|offers|angebote|informationen)/],
    ['gender', /gender|geschlecht|pronoun|pronomen|\bmale\b|\bfemale\b|maennlich|weiblich|non-?binary|nicht-?binaer|sexual orientation|sexuelle orientierung|\blgbt|transgender/],
    ['diversity', /divers(?:e|ity|itaet)?\b|ethnic|ethnizitaet|\brace\b|racial|veteran|religio|konfession|hispanic|latino|inclusive workplace|inclusion|equal (?:employment|opportunit)|\beeo\b|chancengleich|self-?identif|self-?describe|identify as|most accurately describe/],
    ['disability', /disab|behinder|schwerbehind|handicap|accommodation (?:need|request)/],
  ];
  const sensitiveCache = new WeakMap();
  const isTwin = (item) => item.getAttribute('aria-hidden') === 'true' || item.classList.contains('requiredInput')
    || ['hidden', 'search'].includes((item.type || '').toLowerCase());
  // The question's own wrapper: the highest ancestor that holds no other control (radios of the same group excepted).
  const questionText = (el) => {
    let text = labelTexts(el).join(' ');
    (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean).forEach((id) => { text += ` ${shortText(document.getElementById(id), 1500)}`; });
    let node = el.parentElement;
    let wrapper = null;
    for (let depth = 0; depth < 7 && node && !node.matches('form, body'); depth += 1, node = node.parentElement) {
      const others = Array.from(node.querySelectorAll('input, select, textarea')).filter((item) => item !== el && !isTwin(item)
        && !(el.type === 'radio' && item.type === 'radio' && item.name === el.name));
      if (others.length) break;
      wrapper = node;
    }
    if (wrapper) text += ` ${String(wrapper.textContent || '').replace(/\s+/g, ' ').slice(0, 2000)}`;
    if (el.tagName === 'SELECT') text += ` ${Array.from(el.options).map((option) => option.text).join(' ')}`;
    return text;
  };
  const sensitiveTopic = (el) => {
    if (!el || el.type === 'file') return '';
    if (sensitiveCache.has(el)) return sensitiveCache.get(el);
    const text = norm(questionText(el));
    // The salutation ("Anrede: Herr, Frau, Divers") is the form of address the person set in the profile, not a
    // gender question: it stays a profile field (decision for Farzad, Real Use Fixes 2 report).
    const own = norm(labelTexts(el).join(' '));
    const salutation = /\banrede\b|salutation|form of address/;
    if (salutation.test(own) || (el.type === 'radio' && salutation.test(text))) { sensitiveCache.set(el, ''); return ''; }
    const found = (SENSITIVE_TOPICS.find(([, pattern]) => pattern.test(text)) || [''])[0];
    sensitiveCache.set(el, found);
    return found;
  };
  // A choice control (or a text field the profile rules would fill with a gender or disability answer).
  const isChoice = (el) => el.tagName === 'SELECT' || ['radio', 'checkbox'].includes((el.type || '').toLowerCase())
    || el.getAttribute('role') === 'combobox' || Boolean(el.getAttribute('aria-autocomplete'));
  const sensitiveChoice = (el) => (el && isChoice(el) ? sensitiveTopic(el) : '');
  // A short text field about gender, diversity or disability ("Pronouns", "Geschlecht"); not a text area (an essay).
  const sensitiveText = (el) => {
    if (!el || el.tagName !== 'INPUT' || isChoice(el)) return '';
    const label = labelTexts(el).join(' ');
    if (label.split(/\s+/).length > 6 || /\banrede\b|salutation/.test(norm(label))) return '';
    return (SENSITIVE_TOPICS.slice(3).find(([, pattern]) => pattern.test(norm(label))) || [''])[0];
  };
  const sensitiveField = (el) => sensitiveChoice(el) || sensitiveText(el);
  const SENSITIVE_NOTE = (topic) => `${topic[0].toUpperCase()}${topic.slice(1)}: your own choice. jobfilter never answers it`;

  // "How did you hear about us?" (Real Use Fixes 2): the option that names the platform of the package's source, a job
  // board option first ("Job Board - LinkedIn", not "Social Media - LinkedIn"); a platform the list lacks takes a "job
  // board, other" option; the company's career site takes a career site option. Nothing else: never a guess.
  const BOARD_WORDS = /job ?board|jobboerse|stellenboerse|job ?portal|jobportal|stellenportal|online-?boerse|job ?site|job ?platform|jobsuchmaschine|job search engine/;
  const SOCIAL_WORDS = /social|soziale|media|medien|referral|empfehlung|mitarbeiter|employee|word of mouth|event|messe|blog/;
  const SOURCE_NAMES = {
    linkedin: ['linkedin'], xing: ['xing'], indeed: ['indeed'], stepstone: ['stepstone', 'step stone'],
    'bundesagentur fuer arbeit': ['bundesagentur', 'arbeitsagentur', 'agentur fuer arbeit', 'jobboerse der ba', 'ba jobboerse'],
  };
  const CAREER_SITE = /karriereseite|karriere-?website|karriereportal|karriere-?homepage|career ?(?:site|page|website|portal)|careers? (?:site|page|website)|company (?:website|site|homepage)|unternehmens-?(?:website|webseite|homepage)|website des unternehmens|firmen-?(?:website|webseite|homepage)|(?:our|unsere) (?:website|homepage|webseite)/;
  const sourceChoice = (texts, source) => {
    const options = texts.map(norm);
    const key = norm(source);
    if (!key) return -1;
    if (key === 'karriereseite des unternehmens') {
      // The company's own site, also as a bare "Website" or "<Company> Website" on the company's own form.
      const own = (text) => CAREER_SITE.test(text) || (/(?:^|\s)(?:website|webseite|homepage|internetseite)$|^internet$/.test(text)
        && !BOARD_WORDS.test(text) && !SOCIAL_WORDS.test(text) && !Object.values(SOURCE_NAMES).flat().some((name) => text.includes(name)));
      return options.findIndex(own);
    }
    const names = SOURCE_NAMES[key] || [key];
    const named = options.map((text) => names.some((name) => text.includes(name)));
    const tries = [
      (text, index) => named[index] && BOARD_WORDS.test(text),
      (text, index) => named[index] && names.includes(text),
      (text, index) => named[index] && !SOCIAL_WORDS.test(text),
      (text) => BOARD_WORDS.test(text) && /other|sonstig|andere|weitere/.test(text),
    ];
    for (const test of tries) { const index = options.findIndex(test); if (index >= 0) return index; }
    return -1;
  };

  // "Which language(s) can you write and speak fluently?" (Real Use Fixes 2): the languages of the CV data and the
  // profile, in English and German, at the level the question asks: "fluently" means C1 and above or native; any other
  // wording B1 and above. Never a language above its stated level.
  const LANGUAGE_NAMES = [
    ['German', 'Deutsch'], ['English', 'Englisch'], ['French', 'Französisch'], ['Spanish', 'Spanisch'], ['Italian', 'Italienisch'],
    ['Portuguese', 'Portugiesisch'], ['Dutch', 'Niederländisch'], ['Polish', 'Polnisch'], ['Russian', 'Russisch'], ['Ukrainian', 'Ukrainisch'],
    ['Turkish', 'Türkisch'], ['Arabic', 'Arabisch'], ['Persian', 'Persisch', 'Farsi'], ['Chinese', 'Chinesisch', 'Mandarin Chinese', 'Mandarin'],
    ['Japanese', 'Japanisch'], ['Korean', 'Koreanisch'], ['Hindi', 'Hindi'], ['Urdu', 'Urdu'], ['Bengali', 'Bengalisch'], ['Greek', 'Griechisch'],
    ['Czech', 'Tschechisch'], ['Slovak', 'Slowakisch'], ['Hungarian', 'Ungarisch'], ['Romanian', 'Rumänisch'], ['Bulgarian', 'Bulgarisch'],
    ['Croatian', 'Kroatisch'], ['Serbian', 'Serbisch'], ['Slovenian', 'Slowenisch'], ['Swedish', 'Schwedisch'], ['Danish', 'Dänisch'],
    ['Norwegian', 'Norwegisch'], ['Finnish', 'Finnisch'], ['Hebrew', 'Hebräisch'], ['Vietnamese', 'Vietnamesisch'], ['Thai', 'Thailändisch'],
    ['Indonesian', 'Indonesisch', 'Indonesian/Malay'], ['Kurdish', 'Kurdisch'], ['Albanian', 'Albanisch'], ['Tagalog', 'Tagalog'],
  ];
  const levelRank = (level) => {
    const value = norm(level);
    const cefr = /\b([abc])\s?([12])\b/.exec(value);
    if (cefr) return { a: 0, b: 2, c: 4 }[cefr[1]] + Number(cefr[2]);
    if (/mutter|native|erstsprache|first language/.test(value)) return 7;
    if (/verhandlungssicher|fliessend|fluent|business|proficient/.test(value)) return 5;
    if (/gut|good|intermediate|conversational/.test(value)) return 3;
    return 0;
  };
  const spokenLanguages = (profile, cv, label) => {
    const fluent = /fluent|fliessend|verhandlungssicher|proficien/.test(norm(label));
    const lowest = fluent ? 5 : 3;
    const stated = [...((cv && cv.languages) || []).map((item) => [item.language, item.level]),
      ['Deutsch', profile.german_level], ['Englisch', profile.english_level]];
    const out = [];
    for (const [language, level] of stated) {
      if (!language || levelRank(level) < lowest) continue;
      const names = LANGUAGE_NAMES.find((row) => row.map(norm).includes(norm(language))) || [String(language)];
      if (!out.some((row) => row[0] === names[0])) out.push(names);
    }
    return out;
  };

  // The wrapper of one search dropdown (its chips live there, next to the input): the highest ancestor that holds no
  // other input, below a form, fieldset or section.
  const choiceScope = (el) => {
    let scope = el.parentElement;
    let node = scope;
    for (let depth = 0; depth < 6 && node && !node.matches('form, fieldset, section, body'); depth += 1, node = node.parentElement) {
      const inputs = Array.from(node.querySelectorAll('input:not([type="hidden"]), select, textarea'))
        .filter((item) => item !== el && item.getAttribute('aria-hidden') !== 'true' && !item.classList.contains('requiredInput'));
      if (inputs.length) break;
      scope = node;
    }
    return scope;
  };

  // A phone number with its own country control (Greenhouse: "Country" above "Phone" in one fieldset; "Vorwahl" next
  // to "Telefon"): the control gets the key phone_country and the phone field knows it, so only the national number is
  // typed (Real Use Fixes 2). The control is the one other field in the smallest container around the phone field.
  // A choice the page or the person made already: for a select a choice after its first option (a placeholder or a
  // default such as "Bitte wählen"), as setValue has it; for other controls a value.
  const chosenAlready = (field) => {
    const el = registry.get(field.id);
    return el && el.tagName === 'SELECT' ? el.selectedIndex > 0 : Boolean(field.filled);
  };

  const linkPhoneCountry = (fields) => {
    const phones = fields.filter((field) => field.key === 'phone' && field.kind === 'text');
    for (const phone of phones) {
      const el = registry.get(phone.id);
      let node = el && el.parentElement;
      for (let depth = 0; depth < 6 && node && node.tagName !== 'FORM' && node !== document.body; depth += 1, node = node.parentElement) {
        const others = fields.filter((field) => field !== phone && registry.get(field.id) && node.contains(registry.get(field.id)));
        if (!others.length) continue;
        const other = others[0];
        const choice = other.kind === 'select' || other.custom || other.combobox;
        const named = other.key === 'phone_country' || /country|\bland\b|code|vorwahl|dial|prefix/.test(norm(other.label))
          || (other.options || []).some((text) => /\+\s?\d{1,4}\b/.test(text));
        if (others.length === 1 && named && (choice || other.key === 'phone_country')) {
          other.key = 'phone_country';
          phone.countryControl = other.id;
        }
        break;
      }
    }
    const controls = fields.filter((field) => field.key === 'phone_country');
    if (phones.length === 1 && controls.length === 1 && !phones[0].countryControl) phones[0].countryControl = controls[0].id;
  };

  // A site's own search ("Jobtitel, Stichwort", "Ort / PLZ", "Jobs finden" in the header) is never part of the
  // application (Held-letter fix, 2026-12-11: the postcode was typed into a job search's "Ort / PLZ"). From the field
  // up, as long as the box holds no application part (file, e-mail, text area, password) and at most five inputs:
  // a job-search mark on any box; a search mark on a form, header or nav; or a keyword box with a search button.
  const SEARCH_BUTTON = /\b(?:suche|suchen|search|finden|find)\b/;
  const SEARCH_MARK = /(?:^|[^a-z])(?:jobs?|stellen)?(?:search|suche|finder)/;
  const JOB_SEARCH_MARK = /jobs?[-_ ]?(?:search|suche|finder)|stellen[-_ ]?(?:suche|search|finder)/;
  const KEYWORD_BOX = /stichwort|jobtitel|suchbegriff|keyword|query|(?:^|[^a-z])(?:jobs?|stellen)?(?:search|suche)/;
  const APPLICATION_MARK = /bewerb|apply|application|candidate|kandidat/;
  const NOT_TYPED = ['hidden', 'submit', 'button', 'reset', 'image', 'checkbox', 'radio'];
  const marksOf = (node) => norm(['action', 'id', 'class', 'name', 'aria-label']
    .map((name) => node.getAttribute(name)).filter(Boolean).join(' '));
  const siteSearch = (el) => {
    if (el.closest('[role="search"], search')) return true;
    for (let box = el.parentElement; box && box !== document.body && box !== document.documentElement; box = box.parentElement) {
      if (box.querySelector('input[type="file"], input[type="email"], input[type="password"], textarea')) return false;
      const inputs = Array.from(box.querySelectorAll('input, select'))
        .filter((input) => !NOT_TYPED.includes((input.type || '').toLowerCase()));
      if (inputs.length > 5) return false;
      const marks = marksOf(box);
      if (APPLICATION_MARK.test(marks)) return false;
      if (JOB_SEARCH_MARK.test(marks)) return true;
      if (!box.matches('form, header, nav')) continue;
      if (SEARCH_MARK.test(marks)) return true;
      const keyword = inputs.some((input) => input.name === 'q' || KEYWORD_BOX.test(norm([input.name, input.id,
        input.getAttribute('placeholder'), input.getAttribute('aria-label')].filter(Boolean).join(' '))));
      const buttons = norm(Array.from(box.querySelectorAll('button, input[type="submit"], input[type="button"]'))
        .map((button) => button.textContent || button.value || button.getAttribute('aria-label') || '').join(' '));
      if (keyword && (SEARCH_BUTTON.test(buttons) || box.closest('header, nav'))) return true;
    }
    return false;
  };

  const describe = (options = {}) => {
    headingCache = null;
    const fields = [];
    const radios = new Map();
    const excluded = options.exclude || new Set();
    for (const el of allElements(document, 'input, textarea, select')) {
      if (excluded.has(el)) continue;
      const type = (el.type || el.tagName).toLowerCase();
      if (['hidden', 'submit', 'button', 'reset', 'image', 'password', 'search', 'range', 'color'].includes(type)) continue;
      if (el.disabled || el.readOnly || !visible(el)) continue;
      if (siteSearch(el)) continue;
      // React dropdowns (Greenhouse and others) add an invisible "required" twin input next to the
      // real control. It has no label and must never be treated as a question.
      if (type !== 'file' && (el.getAttribute('aria-hidden') === 'true' || el.classList.contains('requiredInput')
        || (el.tabIndex === -1 && Number(getComputedStyle(el).opacity) === 0))) continue;
      const labels = labelTexts(el);
      const label = labels[0] || technicalText(el) || '';
      if (type === 'radio') {
        const name = el.name || idFor(el);
        if (!radios.has(name)) radios.set(name, []);
        radios.get(name).push({ el, label });
        continue;
      }
      // Extended form filling also reads the German marker "(erforderlich)" (Personio).
      const required = isRequired(el, labels) || Boolean(options.rules && labels.some((text) => /\berforderlich\b/i.test(text)));
      const base = { id: idFor(el), label, required, filled: false };
      if (type === 'checkbox') {
        const topic = sensitiveTopic(el);
        fields.push({ ...base, kind: 'checkbox', key: topic ? 'sensitive' : null, filled: el.checked, ...(topic ? { sensitive: topic } : {}) });
        continue;
      }
      if (type === 'file') {
        const generic = options.fileRules && labels.length && GENERIC_UPLOAD.test(norm(labels[0]));
        const fileKey = (generic && matchRules(FILE_RULES, technicalText(el))) || classifyFile(el, labels)
          || (options.fileRules ? matchRules(options.fileRules, labels.concat([technicalText(el)]).join(' ')) : null);
        // Form agent (setting form_agent): an upload the rules do not know takes the file key of its stored mapping.
        const hit = !fileKey && options.mapped ? options.mapped(el, { kind: 'file', label: labels[0] || '' }) : null;
        fields.push({ ...base, kind: 'file', key: fileKey || (hit && hit.key) || null, ...uploadLimits(el), manualOnly: false, multiple: el.multiple, accept: el.getAttribute('accept') || '', filled: el.files.length > 0, selectedFiles: Array.from(el.files, (file) => file.name),
          autoFilled: el.dataset.jfManaged === '1', autoFiles: String(el.dataset.jfFiles || '').split('|').filter(Boolean),
          ...(hit ? { mapped: hit.by, mapIdentity: hit.identity } : {}) });
        continue;
      }
      const other = otherPerson(el, labels);
      let key = other ? 'other_person' : (classify(el, labels) || extendedKey(el, labels, options));
      // Gender and disability are the person's own answer in any control; a choice about consent, data retention,
      // marketing or diversity too (Real Use Fixes 2).
      // A short text field about gender, diversity or disability ("Pronouns", "Geschlecht") is the person's too; a text
      // area (an essay about diversity in a team) is an ordinary question.
      const topic = key === 'salutation' ? '' : (sensitiveChoice(el) || (['gender', 'disability'].includes(key) ? key : '') || sensitiveText(el));
      if (topic) key = 'sensitive';
      if (key === 'skip') continue;
      // A text field "Vorwahl" is an area code ("0151"), not the country's code: left alone as before.
      if (key === 'phone_country' && el.tagName !== 'SELECT' && el.getAttribute('role') !== 'combobox'
        && !/laender|landes|internation|country|dial|phone code/.test(norm(labels.join(' ')))) continue;
      // "Wohnsitz" is a country in a dropdown and a town in a text field.
      if (key === 'residence') key = el.tagName === 'SELECT' || el.getAttribute('role') === 'combobox' ? 'country' : 'city';
      const field = {
        ...base, kind: el.tagName === 'SELECT' ? 'select' : (el.tagName === 'TEXTAREA' ? 'textarea' : 'text'),
        key, inputType: type, maxLength: el.maxLength > 0 ? el.maxLength : null, filled: !!el.value,
        placeholder: el.getAttribute('placeholder') || '', pattern: el.getAttribute('pattern') || '',
        pageLang: options.pageLang || document.documentElement.lang || '',
      };
      // Form agent (setting form_agent): a field the rules do not know takes the key of its stored mapping. The
      // checks below still apply (a dropdown takes only the keys of choices).
      if (!field.key && options.mapped) {
        const hit = options.mapped(el, { ...field, custom: el.getAttribute('role') === 'combobox' || Boolean(el.getAttribute('aria-autocomplete')) || /suchen|aus der liste|search|select from/.test(norm(labels.join(' '))) });
        if (hit) Object.assign(field, { key: hit.key, mapped: hit.by, mapIdentity: hit.identity });
      }
      if (field.kind === 'select' && !['salutation', 'academic_title', 'country', 'phone_country', 'spoken_languages', 'nationality', 'work_authorisation_text', 'german_level', 'english_level', 'disability', 'source', 'birth_day', 'birth_month', 'birth_year', 'start_day', 'start_month', 'start_year'].includes(field.key)
        && !(options.rules && PERSON_ONLY.has(field.key))) field.key = null;
      if (other) field.key = 'other_person';
      if (topic) Object.assign(field, { key: 'sensitive', sensitive: topic });
      if (field.kind === 'select') {
        field.optionCount = el.options.length;
        field.options = Array.from(el.options).map((o) => o.text.trim()).filter(Boolean).slice(0, 60);
        if (!field.key && options.rules) field.key = languageOfOptions(labels, field.options);
      }
      if (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-autocomplete') || /suchen|aus der liste|search|select from/.test(norm(labels.join(' ')))) field.custom = true;
      // A dropdown without a profile rule is a choice: never a place for free text from Claude.
      if (el.getAttribute('role') === 'combobox' && (!field.key || field.key === 'sensitive')) { field.kind = 'select'; field.combobox = true; field.options = []; }
      if (field.key === 'cover_letter_text' && field.kind !== 'textarea') field.key = null;
      // The site's own text in the box (the page's default, not typed by the person, not written by us) is replaced by
      // the letter's text (Forms fix, HQ 2026-12-12); anything the person typed stays.
      if (field.key === 'cover_letter_text' && el.value.trim() && el.value === el.defaultValue) {
        Object.assign(field, { filled: false, siteDefault: true });
      }
      fields.push(field);
    }
    for (const [name, group] of radios) {
      const first = group[0].el;
      const box = first.closest('fieldset, [role="radiogroup"], [role="group"]') || first.parentElement?.parentElement;
      const legend = box && (box.querySelector('legend') || box.querySelector('label:not(:has(input)), [class*="label" i]'));
      const label = (legend && shortText(legend, 160)) || first.getAttribute('aria-label') || name;
      const id = idFor(first);
      first.dataset.jfGroup = name;
      const key = matchRules(RULES, label) || matchRules(RULES, name.replace(/[_\-.\[\]]+/g, ' '));
      // Form agent (setting form_agent): a choice the rules do not know takes the key of its stored mapping.
      const hit = !key && options.mapped ? options.mapped(first, { kind: 'radio', label, options: group.map((g) => g.label) }) : null;
      const topic = key === 'salutation' ? '' : (sensitiveTopic(first) || (['gender', 'disability'].includes(key) ? key : '')
        || (group.some((g) => SENSITIVE_TOPICS.some(([, pattern]) => pattern.test(norm(g.label)))) ? 'gender' : ''));
      fields.push({ id, label, kind: 'radio', key: topic ? 'sensitive' : (key || (hit && hit.key) || null), required: group.some((g) => g.el.required), options: group.map((g) => g.label), filled: group.some((g) => g.el.checked),
        ...(hit && !topic ? { mapped: hit.by, mapIdentity: hit.identity } : {}), ...(topic ? { sensitive: topic } : {}) });
    }
    linkPhoneCountry(fields);
    // "Straße" and right after it "Nr." (or "No.", "Hnr."): the house number (Held-letter fix, 2026-12-11).
    fields.forEach((field, index) => {
      const before = fields[index - 1];
      if (!field.key && field.kind === 'text' && /^(?:nr|no|hnr|hausnr|haus-nr)\.?$/.test(norm(field.label))
        && before && ['street', 'address_street', 'street_full'].includes(before.key)) {
        field.key = 'house_number';
        if (before.key === 'street_full' && !/strasse.*(haus|nr)|street.*(number|no\b)/.test(norm(before.label))) before.key = 'street';
      }
    });
    // One "street" field without a house-number field means the form wants both in one line.
    const keys = new Set(fields.map((f) => f.key));
    for (const field of fields) {
      if (field.key === 'street' && !keys.has('house_number')) field.key = 'street_full';
      if (field.key === 'address_street') field.key = keys.has('house_number') ? 'street' : 'street_full';
      if (field.key === 'address_full' && (keys.has('postal_code') || keys.has('postal_city') || keys.has('city'))) field.key = keys.has('house_number') ? 'street' : 'street_full';
    }
    const files = fields.filter((f) => f.kind === 'file');
    if (files.length === 1 && !files[0].key) files[0].key = 'cv';
    fields.push(...manualUploadFields(fields, options));
    return adjustBareNameFields(fields);
  };

  const fire = (el, names) => names.forEach((name) => el.dispatchEvent(new Event(name, { bubbles: true, composed: true })));

  const setText = (el, value) => {
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    el.focus({ preventScroll: true });
    setter.call(el, value);
    fire(el, ['input', 'change']);
    el.dispatchEvent(new FocusEvent('blur', { bubbles: true }));
    if (el.value === value || (el.maxLength > 0 && el.value === value.slice(0, el.maxLength))) return true;
    // Phone widgets reformat the number ("+49 176 …" becomes "0176 …"); the same digits count as success.
    const digits = (text) => String(text || '').replace(/\D/g, '');
    const wanted = digits(value);
    const got = digits(el.value);
    return /^[+\d\s()/.-]{6,}$/.test(String(value)) && wanted.length >= 6 && got.length >= 6 && wanted.endsWith(got.slice(-6));
  };

  const candidates = (value) => {
    if (Array.isArray(value)) return value.map(norm).filter(Boolean);
    const key = norm(value);
    return SYNONYMS[key] || [key];
  };

  const parseProfileDate = (value) => {
    const match = /^(\d{1,2})[.\/-](\d{1,2})[.\/-](\d{4})$/.exec(String(value || '').trim());
    if (!match) return null;
    const day = Number(match[1]); const month = Number(match[2]); const year = Number(match[3]);
    const date = new Date(Date.UTC(year, month - 1, day));
    return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day
      ? { day, month, year } : null;
  };

  const monthNames = (month) => {
    const de = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'];
    const en = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    return [String(month), String(month).padStart(2, '0'), de[month - 1], en[month - 1], de[month - 1].slice(0, 3), en[month - 1].slice(0, 3)];
  };

  const dateComponent = (key, value) => {
    const parsed = parseProfileDate(value);
    if (!parsed) return '';
    if (key.endsWith('_day')) return [String(parsed.day), String(parsed.day).padStart(2, '0')];
    if (key.endsWith('_month')) return monthNames(parsed.month);
    if (key.endsWith('_year')) return [String(parsed.year)];
    return '';
  };

  // The one spelling of a date part for a text field: the second (two digits) of a day or month, the year as it is.
  const textDatePart = (value) => (Array.isArray(value) ? value[value.length > 1 ? 1 : 0] || '' : value);

  const formatProfileDate = (value, field = {}) => {
    const parsed = parseProfileDate(value);
    if (!parsed) return value || '';
    const dd = String(parsed.day).padStart(2, '0'); const mm = String(parsed.month).padStart(2, '0'); const yyyy = String(parsed.year);
    const hint = `${field.placeholder || ''} ${field.pattern || ''}`.toLowerCase();
    if (field.inputType === 'date' || /yyyy\s*[-/]\s*mm\s*[-/]\s*dd|jjjj\s*[-/]\s*mm\s*[-/]\s*tt/.test(hint)) return `${yyyy}-${mm}-${dd}`;
    if (/mm\s*\/\s*dd\s*\/\s*yyyy|mm\s*\/\s*dd\s*\/\s*jjjj/.test(hint)) return `${mm}/${dd}/${yyyy}`;
    if (/dd\s*\/\s*mm\s*\/\s*yyyy|tt\s*\/\s*mm\s*\/\s*jjjj/.test(hint)) return `${dd}/${mm}/${yyyy}`;
    if (/dd\s*\.\s*mm\s*\.\s*yyyy|tt\s*\.\s*mm\s*\.\s*jjjj/.test(hint)) return `${dd}.${mm}.${yyyy}`;
    return /^de(?:-|$)/i.test(field.pageLang || '') ? `${dd}.${mm}.${yyyy}` : `${dd}/${mm}/${yyyy}`;
  };

  const formatSalary = (value, field = {}) => {
    const text = String(value || '').trim();
    const label = `${field.label || ''} ${field.placeholder || ''}`;
    if (/currency|waehrung|mit waehrung|text|betrag und/i.test(label)) return text;
    let amount = (text.match(/[\d.,]+/) || [''])[0];
    const decimal = amount.match(/[.,](\d{2})$/);
    if (decimal && /[.,].*[.,]/.test(amount)) amount = amount.slice(0, -3);
    return (amount.match(/\d/g) || []).join('');
  };

  const isPastProfileDate = (value) => {
    const parsed = parseProfileDate(value);
    if (!parsed) return false;
    const today = new Date();
    return new Date(parsed.year, parsed.month - 1, parsed.day) < new Date(today.getFullYear(), today.getMonth(), today.getDate());
  };

  const bestOption = (labels, value) => {
    const wanted = candidates(value);
    const normalized = labels.map(norm);
    for (const want of wanted) { const i = normalized.indexOf(want); if (i >= 0) return i; }
    for (const want of wanted) {
      if (['no', 'yes', 'nein', 'ja'].includes(want)) {
        const i = normalized.findIndex((label) => label === want || label.startsWith(`${want},`) || label.startsWith(`${want} `));
        if (i >= 0) return i;
      }
      if (/^[abc][12]$/i.test(want)) {
        const i = normalized.findIndex((label) => new RegExp(`(^|[^a-z0-9])${want}([^a-z0-9]|$)`, 'i').test(label));
        if (i >= 0) return i;
      }
      if (want.length < 4) continue;
      const i = normalized.findIndex((label) => label.startsWith(want) || label.includes(` ${want}`));
      if (i >= 0) return i;
    }
    return -1;
  };

  const setSelect = (el, value) => {
    const options = Array.from(el.options);
    let index = bestOption(options.map((o) => o.text), value);
    if (index < 0) index = bestOption(options.map((o) => o.value), value);
    if (index < 0) return false;
    el.focus({ preventScroll: true });
    el.selectedIndex = index;
    fire(el, ['input', 'change']);
    return true;
  };

  const radioGroup = (first) => allElements(document, 'input[type="radio"]').filter((el) => (el.name || el.dataset.jfId) === (first.dataset.jfGroup || first.name));

  const setRadio = (first, value) => {
    const group = radioGroup(first);
    const index = bestOption(group.map((el) => labelTexts(el)[0] || el.value), value);
    if (index < 0) return false;
    group[index].click();
    return group[index].checked;
  };

  const toDateInput = (value) => {
    const match = /^(\d{1,2})[.\/-](\d{1,2})[.\/-](\d{4})$/.exec(value.trim());
    return match ? `${match[3]}-${match[2].padStart(2, '0')}-${match[1].padStart(2, '0')}` : value;
  };

  const mark = (el, ok) => { el.style.outline = ok ? '2px solid #2e9e5b' : '2px solid #e08a00'; el.style.outlineOffset = '1px'; };

  const setValue = (id, value, force = false) => {
    const el = registry.get(id) || document.querySelector(`[data-jf-id="${id}"]`);
    if (!el || !el.isConnected) return 'gone';
    if (value === undefined || value === null || value === '') return 'no_value';
    const type = (el.type || '').toLowerCase();
    if (type === 'checkbox' || type === 'file') return 'manual';
    if (sensitiveField(el)) return 'yours';
    let ok;
    if (type === 'radio') { if (!force && radioGroup(el).some((r) => r.checked)) return 'kept'; ok = setRadio(el, value); }
    else if (el.tagName === 'SELECT') {
      if (el.selectedIndex > 0) {
        const current = el.options[el.selectedIndex];
        if (bestOption([current.text, current.value], value) >= 0) return 'kept';
        if (!force) return 'kept';
      }
      ok = setSelect(el, value);
    }
    else { if (!force && el.value) return 'kept'; ok = setText(el, type === 'date' ? toDateInput(value) : value); }
    mark(el, ok);
    return ok ? 'filled' : 'no_match';
  };

  const currentLabel = (id) => {
    const el = registry.get(id) || document.querySelector(`[data-jf-id="${id}"]`);
    if (!el || !el.isConnected) return '';
    return labelTexts(el)[0] || technicalText(el);
  };

  // Check and write in one page call so a wizard cannot change the field between them.
  const setAnswer = (id, expectedLabel, value) => {
    const label = currentLabel(id);
    if (!label || norm(label) !== norm(expectedLabel)) return { status: 'page_changed', label };
    return { status: setValue(id, value, false), label };
  };

  const setFiles = (id, files) => {
    const el = registry.get(id) || document.querySelector(`[data-jf-id="${id}"]`);
    if (!el || !el.isConnected) return 'gone';
    if (!files.length) return 'no_value';
    const transfer = new DataTransfer();
    const accept = (el.getAttribute('accept') || '').toLowerCase();
    for (const file of el.multiple ? files : files.slice(0, 1)) {
      const extension = `.${file.name.split('.').pop().toLowerCase()}`;
      if (accept && !accept.includes(extension) && !accept.includes(file.type) && !/\*\/\*|application\/\*/.test(accept)) return 'wrong_type';
      const bytes = Uint8Array.from(atob(file.base64), (c) => c.charCodeAt(0));
      transfer.items.add(new File([bytes], file.name, { type: file.type, lastModified: Date.now() }));
    }
    const names = Array.from(transfer.files).map((file) => file.name);
    el.files = transfer.files;
    el.dataset.jfManaged = '1';
    el.dataset.jfFiles = names.join('|');
    // Native and React widgets normally listen for change. Drop-zone wrappers may instead listen
    // for a drop event; dispatching both is harmless and does not submit the form.
    fire(el, ['change', 'input']);
    let replacement = document.getElementById(el.id) || document.querySelector(`[name="${CSS.escape(el.name || '')}"]`);
    const nativeKept = el.files.length > 0 || Boolean(replacement && replacement.files && replacement.files.length);
    const zone = !nativeKept && el.closest('[class*="drop" i], [data-testid*="drop" i], [role="button"]');
    if (zone) {
      try { zone.dispatchEvent(new DragEvent('drop', { bubbles:true, composed:true, dataTransfer:transfer })); }
      catch (error) { /* older pages do not construct DragEvent with DataTransfer */ }
    }
    replacement = document.getElementById(el.id) || document.querySelector(`[name="${CSS.escape(el.name || '')}"]`);
    const widgetText = (el.closest('label, [class*="upload" i], [class*="file" i], div')?.textContent || '').toLowerCase();
    const ok = el.files.length > 0 || Boolean(replacement && replacement.files && replacement.files.length)
      || names.some((name) => widgetText.includes(name.toLowerCase()));
    mark(el.offsetParent ? el : (el.closest('label, div') || el), ok);
    return ok ? 'filled' : 'no_match';
  };

  // "Musterweg 12a" with no house number of its own: street "Musterweg", number "12a", for a form that asks for both;
  // a number the profile has twice ("Beispielweg 7" and "7") is written once (Held-letter fix, 2026-12-11).
  const splitStreet = (street, number) => {
    const text = String(street || '').trim();
    const own = String(number || '').trim();
    const match = /^(.*\D)\s+(\d+\s*[a-zA-Z]?(?:\s*[-\/]\s*\d+\s*[a-zA-Z]?)?)$/.exec(text);
    const tail = match ? match[2].replace(/\s+/g, '') : '';
    if (match && (!own || tail === own.replace(/\s+/g, ''))) return { street: match[1].trim().replace(/,$/, ''), number: own || tail };
    return { street: text, number: own };
  };

  const valueFor = (key, profile, extra) => {
    const p = profile;
    const lang = extra.pageLang || document.documentElement.lang || '';
    const address = splitStreet(p.street, p.house_number);
    const streetFull = [address.street, address.number].filter(Boolean).join(' ');
    const postalCity = [p.postal_code, p.city].filter(Boolean).join(' ');
    const map = {
      ...p,
      street: address.street,
      house_number: address.number,
      phone: String(p.phone || '').replace(/\s+/g, ''),
      email_repeat: p.email,
      full_name: [p.first_name, p.last_name].filter(Boolean).join(' '),
      street_full: streetFull,
      postal_city: postalCity,
      address_full: [streetFull, postalCity].filter(Boolean).join(', '),
      cover_letter_text: extra.letter_text || '',
      source: extra.source === 'Karriereseite des Unternehmens' && !/^de/i.test(lang)
        ? 'Company website' : (extra.source || ''),
      // Extended form filling only: the current work station and the latest education end of the CV data.
      current_title: (extra.cvCurrent || {}).title || '',
      current_employer: (extra.cvCurrent || {}).employer || '',
      graduation_date: extra.cvGraduation || '',
    };
    if (/^(?:birth|start)_(?:day|month|year)$/.test(key || '')) {
      return dateComponent(key, key.startsWith('birth_') ? p.birth_date : p.start_date);
    }
    return map[key] || '';
  };

  const currentValue = (el) => {
    const type = (el.type || '').toLowerCase();
    if (el.getAttribute('role') === 'combobox') {
      // The chosen option of a React dropdown is shown next to the (then empty) search input.
      let node = el.parentElement;
      for (let depth = 0; depth < 5 && node; depth += 1, node = node.parentElement) {
        const chosen = node.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value__label"]');
        if (chosen) return (chosen.textContent || '').trim();
      }
    }
    if (type === 'radio') { const hit = radioGroup(el).find((r) => r.checked); return hit ? (labelTexts(hit)[0] || hit.value || '') : ''; }
    if (el.tagName === 'SELECT') {
      const option = el.options[el.selectedIndex];
      return option && (el.selectedIndex > 0 || el.value !== '') ? option.text.trim() : '';
    }
    return el.value || '';
  };

  // Extended form filling: a phone input next to its own country code control ("+49" on a button, "Deutschland (+49)"
  // in a select). The code shown is read; a full number with its code typed after it would be wrong.
  const shownPhoneCode = (el) => {
    let node = el.parentElement;
    for (let depth = 0; depth < 3 && node; depth += 1, node = node.parentElement) {
      // Only the number and its own code control: a container with more fields is no phone widget.
      if (node.querySelectorAll('input:not([type="hidden"]), select, textarea').length > 2) break;
      for (const other of node.querySelectorAll('select, button, [role="combobox"], [role="button"], input:not([type="hidden"])')) {
        if (other === el || other.contains(el) || !visible(other)) continue;
        const text = (other.tagName === 'SELECT' ? ((other.options[other.selectedIndex] || {}).text || '')
          : (other.tagName === 'INPUT' ? other.value : (other.textContent || ''))).trim();
        const code = /\+\s?(\d{1,4})\)?$/.exec(text);
        // Only a code ("+49", "DE +49", "Germany (+49)"), never a whole number next to it.
        if (code && !/\d/.test(text.slice(0, code.index))) return code[1];
      }
    }
    return '';
  };
  const phoneForCode = (field, value) => {
    const el = registry.get(field.id);
    const wanted = String(value || '');
    if (!el || !/^\+/.test(wanted)) return null;
    const code = shownPhoneCode(el);
    if (!code) return null;
    const digits = wanted.replace(/\D/g, '');
    if (digits.startsWith(code)) return { value: digits.slice(code.length) };
    return { status: 'manual', value: `The page shows the country code +${code}: choose the code of ${wanted} yourself, then type the number` };
  };

  // Extended form filling: a language-level dropdown with words ("Gut", "Fließend", "Verhandlungssicher") gets the
  // highest option that is not above the profile level, as the CV entries do (entries.js). Never above it.
  const LEVELS = ['', 'A1', 'A2', 'B1', 'B2', 'C1', 'C2', 'Muttersprache'];
  const levelChoice = (field, profile, entries) => {
    if (!['german_level', 'english_level'].includes(field.key) || field.status !== 'no_match' || !['select', 'radio'].includes(field.kind)) return;
    const el = registry.get(field.id);
    if (!el || !el.isConnected) return;
    const stated = String(profile[field.key] || '').trim();
    const level = /^[abc][12]$/i.test(stated) ? stated.toUpperCase() : LEVELS[entries.optionOrdinal(stated)] || '';
    if (!level) return;
    if (field.kind === 'select') {
      const index = entries.pickOption(Array.from(el.options).map((option) => option.text), 'proficiency', { level }, 'language');
      if (index < 0) return;
      el.focus({ preventScroll: true });
      el.selectedIndex = index;
      fire(el, ['input', 'change']);
      mark(el, true);
      Object.assign(field, { status: 'filled', value: el.options[index].text.trim() });
      return;
    }
    const group = radioGroup(el);
    const index = entries.pickOption(group.map((radio) => labelTexts(radio)[0] || radio.value), 'proficiency', { level }, 'language');
    if (index < 0) return;
    group[index].click();
    if (group[index].checked) Object.assign(field, { status: 'filled', value: labelTexts(group[index])[0] || group[index].value });
  };

  // The current work station of the CV data: of the entries marked current, the one that started last.
  const started = (entry) => { const match = /^(?:(\d{1,2})\/)?(\d{4})$/.exec(String(entry.start || '')); return match ? Number(match[2]) * 12 + Number(match[1] || 1) : 0; };
  const currentStation = (cv) => {
    const current = ((cv && cv.work) || []).filter((entry) => entry.current).sort((a, b) => started(b) - started(a));
    return current.length ? { title: current[0].title || '', employer: current[0].employer || '' } : {};
  };
  // The end of the latest education of the CV data (the expected end while a degree runs).
  const latestGraduation = (cv) => {
    const ends = ((cv && cv.education) || []).map((entry) => String(entry.end || '')).filter(Boolean);
    return ends.sort((a, b) => started({ start: b }) - started({ start: a }))[0] || '';
  };

  // Never collected (Tracker and Answers chat): health, ID and bank numbers, passwords. Consent, data retention,
  // marketing, gender, diversity and disability are caught by sensitiveField, fields about another person (referrer,
  // referee, emergency contact) by otherPerson.
  const NEVER_COLLECT = /gesundheitlich|gesundheitszustand|gesundheitsdaten|health (?:condition|issue|status|problem|restriction|data)|medical (?:condition|history|issue|information)|krankheit|erkrank|chronisch|chronic|allergi|schwanger|pregnan|personalausweis|ausweisnummer|ausweis nr|reisepass|passport|identity card|id card|id number|national id|steuer ?id|steuernummer|steueridentifikation|tax id|tax number|sozialversicherung|social security|\bssn\b|rentenversicherungsnummer|krankenkasse|krankenversicherung|health insurance|\biban\b|\bbic\b|\bswift\b|kontonummer|bankverbindung|bank account|account number|bankleitzahl|\bblz\b|kreditkarte|credit card|passwor|kennwort/;
  const DATE_PART = /^(?:tag|monat|jahr|day|month|year|tt|mm|jjjj|yyyy)$/;
  const NEVER_KEYS = new Set(['sensitive', 'other_person', 'referrer']);
  const legendOf = (el) => {
    const box = el.closest && el.closest('fieldset, [role="radiogroup"], [role="group"]');
    const legend = box && (box.querySelector('legend') || box.querySelector('label:not(:has(input, select, textarea)), [class*="label" i]'));
    return legend ? shortText(legend, 200) : '';
  };
  // A group of checkboxes (one question, several options): same name, or one fieldset or group with more than one box.
  const checkboxGroup = (el) => {
    const named = el.name ? allElements(document, 'input[type="checkbox"]').filter((item) => item.name === el.name) : [];
    if (named.length > 1) return named;
    const box = el.closest && el.closest('fieldset, [role="group"]');
    const inside = box ? Array.from(box.querySelectorAll('input[type="checkbox"]')) : [];
    return inside.length > 1 ? inside : [el];
  };
  const neverCollect = (el, labels) => {
    const type = (el.type || '').toLowerCase();
    if (['password', 'file', 'hidden', 'submit', 'button', 'reset', 'image', 'search', 'range', 'color'].includes(type)) return true;
    if (sensitiveField(el) || (type === 'checkbox' && sensitiveTopic(el)) || otherPerson(el, labels)) return true;
    return NEVER_COLLECT.test(norm([...labels, technicalText(el)].join(' ')));
  };
  // The question an answer belongs to: a radio or checkbox group by its legend, a date part by the date's legend.
  const itemFor = (el, known = {}) => {
    const type = (el.type || '').toLowerCase();
    const labels = labelTexts(el);
    let label = known.label || labels[0] || technicalText(el) || '';
    let kind = known.kind || (el.tagName === 'SELECT' ? 'select' : el.tagName === 'TEXTAREA' ? 'textarea' : 'text');
    let options = known.options || [];
    if (type === 'radio') {
      kind = 'radio';
      label = known.label || legendOf(el) || el.getAttribute('aria-label') || el.name || label;
      options = radioGroup(el).map((item) => labelTexts(item)[0] || item.value || '');
    } else if (type === 'checkbox') {
      kind = 'checkbox';
      const group = checkboxGroup(el);
      if (group.length > 1) {
        label = legendOf(el) || label;
        options = group.map((item) => labelTexts(item)[0] || item.value || '');
      } else label = labels[0] || label;
    } else if (el.tagName === 'SELECT' && !options.length) {
      options = Array.from(el.options).map((option) => option.text.trim()).filter(Boolean).slice(0, 60);
    }
    if (DATE_PART.test(norm(label)) && legendOf(el)) label = `${legendOf(el)} (${label})`;
    let key = known.key;
    if (key === undefined) { try { key = otherPerson(el, labels) ? 'other_person' : (classify(el, labels) || ''); } catch (error) { key = ''; } }
    return { label, kind, key: key || '', options };
  };
  const collectedValue = (el, item) => {
    if (item.kind === 'checkbox') {
      const group = checkboxGroup(el);
      if (group.length > 1) return group.filter((box) => box.checked).map((box) => labelTexts(box)[0] || box.value || '').join('; ');
      return el.checked ? 'Ja' : 'Nein';
    }
    return String(currentValue(el));
  };

  // Reports what is in one watched question: once now, on change, on leaving the field, and one second after typing
  // stops. It only reads; it never changes a value. ``source`` says who filled the first value (the profile rules).
  const watch = (el, item, pkg, page, source = '') => {
    const members = item.kind === 'checkbox' ? checkboxGroup(el) : (item.kind === 'radio' ? radioGroup(el) : [el]);
    if (!members.length || members.some((member) => member.dataset.jfObserved === pkg)) return false;
    members.forEach((member) => { member.dataset.jfObserved = pkg; });
    let timer = null;
    let last = null;
    let first = true;
    const send = () => {
      clearTimeout(timer);
      const value = collectedValue(el, item).slice(0, 2000);
      if (value === last) return;
      last = value;
      const field = { label: item.label, kind: item.kind, key: item.key || '', options: (item.options || []).slice(0, 60), value };
      if (first && source && value) field.source = source;
      first = false;
      try {
        chrome.runtime.sendMessage({ type: 'jf-observe', id: pkg, page, field });
      } catch (error) { /* the extension was reloaded */ }
    };
    const later = () => { clearTimeout(timer); timer = setTimeout(send, 1000); };
    for (const target of members) {
      target.addEventListener('input', later);
      target.addEventListener('change', send);
      target.addEventListener('blur', send);
    }
    send();
    return true;
  };

  // Every field the person answers is watched, also one the fill did not list: a field that appears after a choice,
  // a question a script adds later, a step of the form without a new page (Tracker and Answers chat). One listener per
  // frame; it starts watching a field at the first input, change or leaving of it.
  let catchAll = null;
  const startCatchAll = (pkg, page) => {
    catchAll = { pkg, page };
    if (window.__jfCatchAll) return;
    window.__jfCatchAll = true;
    const handler = (event) => {
      const el = event.composedPath ? event.composedPath()[0] : event.target;
      if (!catchAll || !el || !el.matches || !el.matches('input, textarea, select')) return;
      if (el.dataset.jfObserved === catchAll.pkg) return;
      const labels = labelTexts(el);
      if (neverCollect(el, labels)) return;
      const item = itemFor(el);
      if (NEVER_KEYS.has(item.key) || (item.label.match(/\p{L}/gu) || []).length < 4) return;
      watch(el, item, catchAll.pkg, catchAll.page);
    };
    for (const type of ['input', 'change', 'focusout']) document.addEventListener(type, handler, true);
  };

  const observe = (list, pkg, page) => {
    let count = 0;
    for (const item of list || []) {
      const el = registry.get(item.id) || document.querySelector(`[data-jf-id="${item.id}"]`);
      if (!el || !el.isConnected || el.dataset.jfObserved === pkg) continue;
      if (NEVER_KEYS.has(item.key) || neverCollect(el, labelTexts(el))) continue;
      const own = ['checkbox'].includes(item.kind) || DATE_PART.test(norm(item.label))
        ? itemFor(el, { key: item.key || '' })
        : { label: item.label, kind: item.kind, key: item.key || '', options: item.options || [] };
      if (watch(el, own, pkg, page, item.source || '')) count += 1;
    }
    startCatchAll(pkg, page);
    return count;
  };

  // Form agent: what it wrote itself is marked, so a correction in the panel can take back that value and no other.
  const ownWrite = (field) => {
    const el = field.mapped && registry.get(field.id);
    if (el && el.type !== 'radio') el.dataset.jfAgentValue = String(el.value || '');
  };

  // Form agent (setting form_agent): what the person's profile says to a knock-out question, shown next to it in the
  // panel and written only when the person clicks "Use this".
  const knockoutAnswer = (field, topic, profile, extra) => {
    const key = field.key && field.key !== 'hourly_rate' ? field.key : (window.__jfAgent.TOPIC_KEY[topic] || '');
    let value = key ? valueFor(key, profile, extra) : '';
    if (Array.isArray(value)) value = '';
    if (key === 'salary') value = formatSalary(value, field);
    return String(value || '');
  };

  // Fills text, select and radio fields. Never ticks a checkbox, never clicks a button, never submits.
  const fillFields = (profile, extra = {}, options = {}) => describe(options).map((field) => {
      // Consent, data retention, marketing, gender, diversity, disability: the person's own choice, in any control.
      if (field.key === 'sensitive') return { ...field, status: field.filled ? 'kept' : 'yours', value: SENSITIVE_NOTE(field.sensitive) };
      if (field.kind === 'checkbox' || field.kind === 'file') return { ...field, status: field.filled ? 'kept' : 'manual' };
      // Form agent (setting form_agent): a knock-out question waits for the person; nothing is written into it.
      const topic = options.hold ? options.hold(field) : '';
      if (topic) {
        if (field.filled) return { ...field, status: 'kept', topic };
        window.__jfAgent.markKnockout(field);
        return { ...field, status: 'knockout', topic, value: knockoutAnswer(field, topic, profile, extra) };
      }
      if (!field.key) return { ...field, status: field.filled ? 'kept' : 'unknown' };
      // The letter as text (a cover-letter box or a message to the employer): never while the letter is held or has
      // sentences marked by the fact check (Forms fix, HQ 2026-12-12); a site's default text is replaced.
      if (field.key === 'cover_letter_text') {
        if (field.filled) return { ...field, status: 'kept' };
        if (extra.letter_hold || extra.letter_marked) {
          return { ...field, status: 'manual', value: extra.letter_hold
            ? 'The letter is held: choose in the jobfilter window first; the text was not written'
            : 'The letter has sentences marked by the fact check: check them in the jobfilter window; the text was not written' };
        }
        const text = valueFor('cover_letter_text', profile, extra);
        if (!text) return { ...field, status: 'no_value', value: '' };
        const status = setValue(field.id, text, Boolean(field.siteDefault));
        if (status === 'filled') ownWrite(field);
        return { ...field, status, value: text };
      }
      // Extended form filling: recognised, but the person's own answer (never written).
      if (PERSON_ONLY.has(field.key)) return { ...field, status: field.filled ? 'kept' : 'yours', value: field.key === 'other_person' ? 'About another person (a referrer, a referee, a contact): fill it yourself or leave it empty' : '' };
      if (field.key === 'spoken_languages') {
        const wanted = spokenLanguages(profile, extra.form && extra.form.cv, field.label);
        if (chosenAlready(field)) return { ...field, status: 'kept' };
        if (!wanted.length) return { ...field, status: 'no_value', value: '' };
        const el = registry.get(field.id);
        if (el && el.tagName === 'SELECT' && el.multiple) {
          const chosen = [];
          for (const option of el.options) {
            const hit = wanted.find((names) => names.map(norm).includes(norm(option.text)));
            if (hit) { option.selected = true; chosen.push(option.text.trim()); }
          }
          if (chosen.length) { fire(el, ['input', 'change']); mark(el, true); }
          return { ...field, status: chosen.length === wanted.length ? 'filled' : (chosen.length ? 'filled' : 'no_match'), value: chosen.join(', ') };
        }
        // A search dropdown of several choices (Greenhouse "[]"): one chip per language, by controls.js (extended).
        const several = /\[\]$/.test((el && (el.id || el.name)) || '') || /\(s\)|all that apply|languages|sprachen/.test(norm(field.label));
        if ((field.custom || field.combobox) && several) {
          return { ...field, status: 'pick', value: wanted.map((names) => names[0]).join(', '), multiValues: wanted };
        }
        return { ...field, status: 'manual', value: wanted.map((names) => names[0]).join(', ') };
      }
      if (field.key === 'source' && extra.source && !field.mapped) {
        if (chosenAlready(field)) return { ...field, status: 'kept' };
        const el = registry.get(field.id);
        if (el && el.tagName === 'SELECT') {
          // Always the first real option (Farzad, 2026-12-18): no search for the closest one.
          const index = Array.from(el.options).findIndex((option) => option.value !== '' && !option.disabled
            && !/^(?:bitte|please|select|choose|auswahl|w(?:ae|ä)hlen|--|-)/i.test(option.text.trim()) && option.text.trim());
          if (index < 0) return { ...field, status: 'no_match', value: extra.source };
          el.focus({ preventScroll: true });
          el.selectedIndex = index;
          fire(el, ['input', 'change']);
          mark(el, true);
          return { ...field, status: 'filled', value: el.options[index].text.trim() };
        }
        if (field.custom || field.combobox) {
          const names = SOURCE_NAMES[norm(extra.source)] || [extra.source];
          const typed = [''];   // the first option of the list (Farzad, 2026-12-18)
          return { ...field, status: 'pick', value: extra.source, sourcePick: typed };
        }
      }
      if (field.key === 'phone_country') {
        const values = phoneCountryValues(phoneParts(profile));
        if (chosenAlready(field)) return { ...field, status: 'kept' };
        if (!values.length) return { ...field, status: 'no_value', value: '' };
        const el = registry.get(field.id);
        if (el && el.tagName === 'SELECT') return { ...field, status: setValue(field.id, values), value: values[0] };
        // A search dropdown: chosen by controls.js (extended); without it the person picks the shown value.
        if (field.custom || field.combobox) return { ...field, status: 'pick', value: `${values[0]} ${values[2]}`, pickValues: values };
        return { ...field, status: setValue(field.id, values[2]), value: values[2] };
      }
      if (field.custom) {
        let value = valueFor(field.key, profile, extra);
        if (Array.isArray(value) && field.kind === 'text') value = textDatePart(value);
        if (field.filled || field.kind !== 'text') return { ...field, status: field.filled ? 'kept' : 'manual', value };
        const status = setValue(field.id, value);
        if (status === 'filled') ownWrite(field);
        // A country is typed as the person wrote it; the list may know it only in English ("Germany").
        const pickValues = ['country', 'nationality'].includes(field.key) ? countryNames(value) : [value];
        return { ...field, status: status === 'filled' ? 'pick' : status, value, pickValues };
      }
      if (field.key === 'notice_period') return { ...field, status: field.filled ? 'kept' : 'manual', value: '' };
      let value = valueFor(field.key, profile, extra);
      // The form has its own country control for this phone field: the national number only ("0151 2345678"). When the
      // control already shows another country (a default or the person's choice), the number stays with the person.
      const parts = field.key === 'phone' && field.countryControl ? phoneParts(profile) : null;
      if (parts) {
        // A control nobody chose yet is set from the profile (before or after this field): it will match.
        const control = registry.get(field.countryControl);
        const set = control && (control.tagName === 'SELECT' ? control.selectedIndex > 0 : Boolean(currentValue(control)));
        const shown = set ? currentValue(control) || '' : '';
        const code = /\+\s?(\d{1,4})\b/.exec(shown);
        const same = !shown || (code ? code[1] === parts.code : parts.names.map(norm).some((name) => norm(shown).startsWith(name)));
        if (!same && !field.filled) {
          return { ...field, status: 'manual', value: `The page shows the country code ${code ? `+${code[1]}` : shown}: choose `
            + `${parts.names[0]} (+${parts.code}) yourself, then type ${parts.national}` };
        }
        value = parts.national;
      }
      if (field.key === 'country' && field.kind === 'select' && value) value = countryNames(value);
      if (field.key === 'start_date' && isPastProfileDate(profile.start_date)) value = '';
      if ((field.key || '').startsWith('start_') && field.key !== 'start_date' && isPastProfileDate(profile.start_date)) value = '';
      if (field.key === 'start_date' && field.kind === 'select') return { ...field, status: field.filled ? 'kept' : 'manual', value: '' };
      if (field.key === 'birth_date' || field.key === 'start_date') value = formatProfileDate(value, field);
      // A day, month or year typed into a text field: one value, two digits for a day or month ("03"), never the
      // list of spellings a dropdown is matched with ("3,03,März,March").
      if (Array.isArray(value) && field.kind === 'text') value = textDatePart(value);
      if (field.key === 'salary') value = formatSalary(value, field);
      // Extended form filling: the end of the latest education of the CV data (MM/JJJJ); a date field needs a day.
      if (field.key === 'graduation_date' && value) {
        const [month, year] = /^(\d{2})\/(\d{4})$/.test(value) ? value.split('/') : ['', value];
        if (field.inputType === 'date' || !month) return { ...field, status: field.filled ? 'kept' : 'manual', value: `${value}: choose the exact date yourself` };
        if (field.inputType === 'month') value = `${year}-${month}`;
      }
      // Extended form filling: a portal-specific change of the value (portals.js), e.g. a phone number without its country code.
      const changed = options.adjust && !parts ? options.adjust(field, value) : null;
      if (changed && changed.status) return { ...field, status: field.filled ? 'kept' : changed.status, value: changed.value };
      if (changed) value = changed.value;
      // A portal may preselect B2. The user's explicit English level is C1, so
      // this one verified profile field must correct a lower default. A field of the form agent is never forced.
      const force = field.key === 'english_level' && !field.mapped;
      let status = setValue(field.id, value, force);
      if (status === 'filled') ownWrite(field);

      return { ...field, status, value };
    });

  const elementOf = (field) => registry.get(field.id) || null;
  // Fields in page order; notes (kind "note", no control) come last.
  const inPageOrder = (fields) => fields.map((field, index) => ({ field, index, el: elementOf(field) })).sort((a, b) => {
    if (!a.el || !b.el || !a.el.isConnected || !b.el.isConnected) return (a.el ? 0 : 1) - (b.el ? 0 : 1) || a.index - b.index;
    if (a.el === b.el) return a.index - b.index;
    return a.el.compareDocumentPosition(b.el) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
  }).map((item) => item.field);

  // Extended form filling (setting extended_form_filling, data.json "form"): entries.js fills the repeating
  // CV entries (work experience, education, languages, skills) from the CV data; the profile rules fill the rest.
  // options (from portals.js): exclude (an account wall), hints (the portal adapter's field hints), pageLang.
  const fillExtended = async (profile, extra, options = {}) => {
    const entries = window.__jfEntries;
    const cv = (extra.form && extra.form.cv) || null;
    // Form agent (setting form_agent): the stored mapping of the fields the rules do not know (extension/agent.js).
    const agent = extra.form && extra.form.agent && window.__jfAgent ? window.__jfAgent : null;
    const map = agent && extra.form.agent.map;
    const plan = entries.plan(cv, map ? (el) => agent.entryHint(map, el) : null);
    const walled = options.exclude || new Set(); // an account wall (portals.js): never filled
    for (const cards of Object.values(plan.byKind)) for (const card of cards) card.fields = card.fields.filter((field) => !walled.has(field.el));
    const more = { ...extra, pageLang: options.pageLang || '', cvCurrent: currentStation(cv), cvGraduation: latestGraduation(cv) };
    const profileFields = fillFields(profile, more, {
      exclude: new Set([...plan.claimed, ...walled]), rules: EXTENDED_RULES, fileRules: EXTENDED_FILE_RULES, hints: options.hints || [], pageLang: options.pageLang || '',
      adjust: (field, value) => (field.key === 'phone' ? phoneForCode(field, value) : null),
      mapped: map ? (el, field) => agent.profileKey(map, el, field) : null,
      hold: agent ? (field) => agent.knockout(field) : null,
    });
    for (const field of profileFields) {
      levelChoice(field, profile, entries);
      // The current job and the graduation come from the CV data: facts, never a question for Claude or the answer bank.
      if (['current_title', 'current_employer', 'graduation_date'].includes(field.key)) field.source = 'cv';
    }
    const controls = window.__jfControls;
    for (const field of profileFields) {
      // A typed value in a search box counts only once its suggestion is chosen.
      if (field.status !== 'pick' || !controls || !field.value) continue;
      const el = registry.get(field.id);
      if (!el || el.tagName !== 'INPUT') continue;
      if (field.multiValues) {
        const scope = choiceScope(el);
        const { added, missing } = await controls.multi(el, field.multiValues, scope);
        delete field.multiValues;
        Object.assign(field, added.length ? { status: 'filled', value: added.join(', ') + (missing.length ? `; not in the list: ${missing.join(', ')}` : '') }
          : { status: 'no_match', value: missing.join(', ') });
        continue;
      }
      if (field.sourcePick) {
        const source = field.value;
        const result = await controls.pickBy(el, field.sourcePick, (texts) => texts.findIndex((text) =>
          text && !/^(?:bitte|please|select|choose|auswahl|w(?:ae|ä)hlen|--|-)/i.test(String(text).trim())));
        delete field.sourcePick;
        Object.assign(field, result.status === 'filled' ? { status: 'filled', value: result.value } : { status: 'no_match', value: source });
        continue;
      }
      const result = await controls.pick(el, field.pickValues || [field.value]);
      delete field.pickValues;
      if (result.status === 'filled') Object.assign(field, { status: 'filled', value: result.value });
      else if (result.status === 'no_match') Object.assign(field, { status: 'no_match' });
    }
    // On Lever and on a page with a CAPTCHA widget no box is ticked, with the agent on or off (HQ 2026-11-30: general
    // once the agent is on by default, Release). agent.js is always injected; it holds the check.
    const risk = window.__jfAgent && window.__jfAgent.captchaRisk ? window.__jfAgent.captchaRisk() : false;
    const entryFields = await entries.fill(plan, { profile, cvError: (extra.form && extra.form.cv_error) || '',
      noTicks: Boolean(risk) });
    return inPageOrder([...profileFields, ...entryFields]);
  };

  window.__jfFiller = {
    version: 1,
    observe,
    scan: () => ({ url: location.href, title: document.title, top: window.top === window, fields: describe() }),
    // Standard: profile fields only (synchronous). With data.json "form" (extended): also CV entries (a Promise).
    fill: (profile, extra = {}) => {
      if (!(extra.form && extra.form.extended && window.__jfEntries)) return fillFields(profile, extra);
      return window.__jfPortals ? window.__jfPortals.run(profile, extra, fillExtended) : fillExtended(profile, extra);
    },
    setValue,
    setAnswer,
    currentLabel,
    setFiles,
    describe,
    // Extended form filling, read-only: the fields with the keys the extended rules give (portals.js recognise).
    describeExtended: (options = {}) => describe({ ...options, rules: EXTENDED_RULES, fileRules: EXTENDED_FILE_RULES }),
    matchOption: (labels, value) => bestOption(labels, value),
    sensitive: (id) => sensitiveChoice(registry.get(id) || document.querySelector(`[data-jf-id="${id}"]`)),
    classifyLabel: (label) => matchRules(RULES, label),
    classifyFileLabel: (label) => matchRules(FILE_RULES, label),
    adjustBareNameFields,
    parseProfileDate,
    formatProfileDate,
    formatSalary,
    isPastProfileDate,
    // Shared with entries.js, controls.js and portals.js (extended form filling).
    internals: {
      norm, allElements, visible, shortText, labelTexts, technicalText, matchRules, RULES, SYNONYMS, isRequired, idFor,
      registry, fire, setText, setSelect, bestOption, candidates, mark, monthNames, inPageOrder, EXTENDED_RULES, shownPhoneCode,
      currentValue, sensitiveChoice, sensitiveTopic,
    },
  };
})();
