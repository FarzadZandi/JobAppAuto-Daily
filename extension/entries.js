// jobfilter: repeating CV entries for the extended form filling (setting extended_form_filling).
// Fills the work-experience, education, language and skill entries that exist on the page from the CV data
// (Job App Docs/lebenslauf_daten.yaml, exported as data.json "form.cv"). Existing values are never overwritten.
// Clicks only an "Add" button that adds an empty entry row inside an entry section (strict rules in addButton);
// never a submit, save, consent, upload or delete control. Local only: no network. Needs filler.js first.
(() => {
  if (window.__jfEntries && window.__jfEntries.version === 1) return;
  const I = window.__jfFiller && window.__jfFiller.internals;
  if (!I) return;

  const clean = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  // Normalised words of a label: umlauts folded, symbols such as * ✱ ☷ ? removed.
  const words = (text) => I.norm(text).replace(/[^\p{L}\p{N}\s/&.+#'-]/gu, ' ').replace(/\s+/g, ' ').trim();
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const KINDS = ['work', 'education', 'language', 'skill'];
  const inDialog = (el) => Boolean(el.closest('[role="dialog"], dialog, [aria-modal="true"]'));
  const KIND_LABEL = { work: 'Work experience', education: 'Education', language: 'Languages', skill: 'Skills' };

  // ---- Section of a control: a heading or a technical name of an ancestor ----------------------------------
  const KIND_TECH = [
    ['work', /\bwork ?experiences?\b|\bwork ?history\b|\bemployment\b|\bexperiences?\b|\bberufserfahrung|\bjob ?history\b/],
    ['education', /\beducations?\b|\beducational\b|\bacademic\b|\bausbildung|\bbildung/],
    ['language', /\blanguages?\b|\bsprachen?\b|\bsprachkenntnisse\b/],
    ['skill', /\bskills?\b|\bkenntnisse\b/],
  ];
  const TAIL = '(?: \\d+)?(?: optional| freiwillig| required| pflicht)?$';
  const KIND_HEADINGS = [
    ['work', new RegExp(`^(?:(?:relevant |previous |professional |prior )?(?:work )?experiences?|employment(?: history)?|work history|career history|berufserfahrung(?:en)?|beruflicher werdegang|berufliche (?:erfahrung|stationen|taetigkeiten)|praxiserfahrung|arbeitserfahrung|werdegang|bisherige taetigkeiten|taetigkeiten|praktika)${TAIL}`)],
    ['education', new RegExp(`^(?:education(?:al background)?|academic (?:background|history)|schooling|degrees?|qualifications?|ausbildung(?: und studium)?|bildungsweg|bildung|schulbildung|schul- und hochschulbildung|hochschulbildung|studium|akademische ausbildung|schulische ausbildung|abschluesse)${TAIL}`)],
    ['language', new RegExp(`^(?:languages?|language (?:skills|proficiency)|sprachen|sprachkenntnisse|fremdsprachen(?:kenntnisse)?)${TAIL}`)],
    ['skill', new RegExp(`^(?:skills?|technical skills|key skills|core skills|kenntnisse|it-kenntnisse|edv-kenntnisse|faehigkeiten|kompetenzen|fachkenntnisse|fachliche kompetenzen)${TAIL}`)],
  ];
  const CONTROLS = 'input, select, textarea, button[aria-haspopup="listbox"], [role="combobox"]:not(input), [role="checkbox"]:not(input)';

  const techOf = (node) => [node.getAttribute && node.getAttribute('data-automation-id'), node.id,
    typeof node.className === 'string' ? node.className : '', node.getAttribute && node.getAttribute('name'),
    node.getAttribute && node.getAttribute('data-testid')]
    .filter(Boolean).join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_\-.\[\]]+/g, ' ');

  const textWithout = (node) => {
    if (!node) return '';
    const copy = node.cloneNode(true);
    copy.querySelectorAll('input, select, textarea, option, button, [role="button"], [role="listbox"], [role="option"], script, style, svg, template')
      .forEach((item) => item.remove());
    return clean(copy.textContent);
  };

  const directHeading = (node) => {
    if (!node || !node.querySelector) return '';
    if (node.tagName === 'FIELDSET') { const legend = node.querySelector(':scope > legend'); if (legend) return clean(legend.textContent); }
    const labelled = node.getAttribute('aria-labelledby');
    if (labelled && /^(?:SECTION|FIELDSET|DIV|FORM|UL|OL)$/.test(node.tagName)) {
      const root = node.getRootNode();
      const text = labelled.split(/\s+/).map((id) => root.getElementById ? root.getElementById(id) : null)
        .filter(Boolean).map((item) => clean(item.textContent)).join(' ');
      if (text) return text;
    }
    if (['region', 'group', 'list'].includes(node.getAttribute('role')) && node.getAttribute('aria-label')) return clean(node.getAttribute('aria-label'));
    const heading = node.querySelector(':scope > h1, :scope > h2, :scope > h3, :scope > h4, :scope > h5, :scope > [role="heading"], :scope > header > h2, :scope > header > h3, :scope > legend');
    if (heading) return clean(heading.textContent);
    // Styled headings (Workday themes): a short first child that is exactly a section name.
    const first = Array.from(node.children).find((child) => /^(?:DIV|SPAN|P|STRONG|LABEL)$/.test(child.tagName) && !child.querySelector(CONTROLS));
    const text = first ? clean(first.textContent) : '';
    return text.length <= 40 && KIND_HEADINGS.some(([, pattern]) => pattern.test(words(text))) ? text : '';
  };

  const kindOfText = (text, table) => { const value = words(text); for (const [kind, pattern] of table) if (pattern.test(value)) return kind; return ''; };

  // The nearest ancestor that names an entry section, or the control's own technical name.
  const sectionOf = (el) => {
    const own = kindOfText(techOf(el), KIND_TECH);
    let node = el.parentElement;
    for (let depth = 0; depth < 14 && node && node !== document.body && node !== document.documentElement; depth += 1, node = node.parentElement) {
      const heading = directHeading(node);
      const byHeading = heading && kindOfText(heading, KIND_HEADINGS);
      if (byHeading) return { kind: byHeading, element: node };
      const byTech = kindOfText(techOf(node), KIND_TECH);
      if (byTech) return { kind: byTech, element: node };
    }
    return own ? { kind: own, element: el.parentElement || el } : { kind: '', element: null };
  };

  // ---- Control description ------------------------------------------------------------------------------
  const ownLabel = (el) => {
    const texts = [];
    const push = (text) => { const value = clean(text); if (value && !texts.includes(value)) texts.push(value); };
    const root = el.getRootNode();
    (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)
      .forEach((id) => push(textWithout(root.getElementById ? root.getElementById(id) : null)));
    if (el.id && root.querySelectorAll) for (const label of root.querySelectorAll('label[for]')) if (label.htmlFor === el.id) push(textWithout(label));
    const wrapping = el.closest('label');
    if (wrapping) push(textWithout(wrapping));
    push(el.getAttribute('aria-label'));
    if (el.getAttribute('role') === 'checkbox' && el.tagName !== 'INPUT') push(el.textContent);
    if (!texts.length) {
      // A control without a label element: the text in front of it in a small container of its own.
      let node = el.parentElement;
      for (let depth = 0; depth < 4 && node; depth += 1, node = node.parentElement) {
        if (Array.from(node.querySelectorAll(CONTROLS)).filter((item) => item !== el && !item.contains(el) && I.visible(item)).length) break;
        const text = textWithout(node);
        if (text && text.length <= 80) { push(text); break; }
      }
    }
    push(el.getAttribute('placeholder'));
    return texts;
  };

  // Heading of a small group around the control (a date group "From" with Month and Year inputs).
  const groupLabel = (el) => {
    let node = el.parentElement;
    for (let depth = 0; depth < 4 && node; depth += 1, node = node.parentElement) {
      const count = Array.from(node.querySelectorAll('input, select, textarea, button[aria-haspopup="listbox"]')).filter((item) => I.visible(item)).length;
      if (count > 3) break;
      const lead = Array.from(node.children).find((child) => !child.contains(el) && /^(?:STRONG|LABEL|SPAN|LEGEND|DIV|P|H3|H4|H5|B)$/.test(child.tagName)
        && !child.querySelector(CONTROLS) && clean(child.textContent).length <= 40 && (child.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING));
      const text = (lead && clean(lead.textContent)) || (node.tagName === 'FIELDSET' && node.querySelector(':scope > legend') && clean(node.querySelector(':scope > legend').textContent)) || '';
      if (text) return { text, tech: techOf(node) };
      const tech = techOf(node);
      if (/start ?date|end ?date|from ?date|to ?date|date ?from|date ?to|last ?year ?attended|first ?year ?attended/i.test(tech)) return { text: '', tech };
    }
    return { text: '', tech: '' };
  };

  const kindOfControl = (el) => {
    const tag = el.tagName;
    const type = (el.type || '').toLowerCase();
    if (tag === 'SELECT') return 'select';
    if (tag === 'TEXTAREA') return 'textarea';
    if (tag === 'INPUT') {
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (el.getAttribute('role') === 'combobox' || el.getAttribute('aria-autocomplete') === 'list' || type === 'search'
        || /search ?box|prompt|multiselect|typeahead|autocomplete/i.test(techOf(el))
        || /type to add|search|suchen|tippen/i.test(el.getAttribute('placeholder') || '')) return 'combobox';
      return 'text';
    }
    if (el.getAttribute('role') === 'checkbox') return 'checkbox';
    return 'listbox';
  };

  const currentValue = (el, kind) => {
    if (kind === 'checkbox') return el.tagName === 'INPUT' ? el.checked : el.getAttribute('aria-checked') === 'true';
    if (kind === 'select') {
      const option = el.options[el.selectedIndex];
      return option && !isPlaceholder(option.text, option.value) ? clean(option.text) : '';
    }
    if (kind === 'listbox') { const text = clean(el.textContent); return isPlaceholder(text, '') ? '' : text; }
    return clean(el.value);
  };

  const isPlaceholder = (text, value = '') => !clean(text) || (value === '' && /^(?:-+|—|select|select one|select an option|please select|choose|choose one|make a selection|bitte (?:aus)?waehlen|auswaehlen|waehlen|keine auswahl|--.*--|— .* —|year|jahr|month|monat|day|tag|select location|select\.\.\.)$/.test(words(text) || '-'))
    || /^(?:— )?make a selection(?: —)?$|^select (?:one|an option)$|^bitte waehlen$/.test(words(text));

  const optionTexts = (el, kind) => {
    if (kind === 'select') return Array.from(el.options).map((option) => clean(option.text));
    if (kind === 'listbox') return String(el.getAttribute('data-options') || '').split('|').map(clean).filter(Boolean);
    return [];
  };

  const describeControl = (el) => {
    const kind = kindOfControl(el);
    const labels = ownLabel(el);
    const group = groupLabel(el);
    return {
      el, kind, labels, label: labels[0] || I.technicalText(el) || '', group,
      tech: [I.technicalText(el), techOf(el)].join(' '), placeholder: el.getAttribute('placeholder') || '',
      maxLength: el.maxLength > 0 ? el.maxLength : null, inputType: (el.type || '').toLowerCase(),
      options: optionTexts(el, kind), value: currentValue(el, kind),
      required: I.isRequired(el, labels),
    };
  };

  // ---- Entry keys ---------------------------------------------------------------------------------------
  const CONSENT = /consent|agree|einwillig|zustimm|datenschutz|privacy|terms|bedingungen|bestaetig|confirm|accept|akzept|captcha|newsletter/;
  const CURRENT = /currently (?:work|employed|working|studying|attending|enrolled)|current(?:ly)? (?:employer|position|job|role)|i (?:currently )?work here|still (?:work|employed)|bis heute|aktuell (?:beschaeftigt|taetig|hier)|derzeit (?:beschaeftigt|taetig)|aktuelle (?:stelle|position|taetigkeit)|noch (?:taetig|beschaeftigt)|\bongoing\b|\bpresent\b/;
  const FLUENT = /\bfluent\b|fliessend/;
  const START = /\bfrom\b|\bstart|\bbegin|\bvon\b|\bbeginn|\bab\b|\bsince\b|\bseit\b|\bfirst year\b/;
  const END = /\bto\b|\bend\b|\bend date|\buntil\b|\bbis\b|\bende\b|\bfinish|\blast year\b|\bgraduat|\babschlussdatum|\bexpected\b/;

  const datePart = (d) => {
    const hint = words([d.placeholder, d.labels.join(' ')].join(' '));
    const tech = words(d.tech);
    if (d.inputType === 'date') return 'date';
    if (d.inputType === 'month') return 'month_input';
    if (d.maxLength === 7 || /\bmm ?[/.-] ?(?:yyyy|jjjj|yy)\b|month ?\/ ?year|monat ?\/ ?jahr/.test(hint)) return 'month_year';
    if (/\b(?:dd|tt) ?[/.-] ?mm ?[/.-] ?(?:yyyy|jjjj)\b|\bmm ?\/ ?dd ?\/ ?yyyy\b|\byyyy ?- ?mm ?- ?dd\b/.test(hint)) return 'date';
    if (d.kind === 'select' && d.options.filter((text) => /^(?:0?[1-9]|1[0-2]|jan|feb|mar|apr|ma[iy]|jun|jul|aug|sep|o[ck]t|nov|de[cz])/i.test(words(text))).length >= 12) return 'month';
    if (d.kind === 'select' && d.options.filter((text) => /^(?:19|20)\d{2}$/.test(clean(text))).length >= 3) return 'year';
    if (d.maxLength === 2 || /\bmonth\b|\bmm\b|\bmonat\b/.test(hint)) return 'month';
    if (d.maxLength === 4 || /\byear\b|\byyyy\b|\bjjjj\b|\bjahr\b/.test(hint)) return 'year';
    if (/\bday\b|\btag\b|\bdd\b|\btt\b/.test(hint)) return 'day';
    if (/month ?input|section ?month/.test(tech)) return 'month';
    if (/year ?input|section ?year/.test(tech)) return 'year';
    if (/\bdate\b|datum|\bfrom\b|\bto\b|\bvon\b|\bbis\b/.test(`${hint} ${tech}`)) return 'month_year';
    return '';
  };

  const dateRole = (d) => {
    const own = words(d.labels.join(' '));
    const group = words(d.group.text);
    const tech = words(`${d.tech} ${d.group.tech}`);
    for (const text of [own, group]) {
      if (/\bend\b|\bto\b|\buntil\b|\bbis\b|\bende\b|\blast year\b|\bexpected\b|\bgraduation\b|\babschlussdatum\b/.test(text)) return 'end';
      if (START.test(text)) return 'start';
    }
    if (/end ?date|date ?to|last ?year|to ?date|\bend\b/.test(tech)) return 'end';
    if (/start ?date|date ?from|first ?year|from ?date|\bstart\b/.test(tech)) return 'start';
    return '';
  };

  const looksLikeDate = (d) => {
    const text = words([d.labels.join(' '), d.group.text, d.placeholder].join(' '));
    return d.inputType === 'date' || d.inputType === 'month' || /\bmonth\b|\byear\b|\bmonat\b|\bjahr\b|\bmm\b|\byyyy\b|\bjjjj\b|\bday\b|\bdate\b|datum|zeitraum/.test(text)
      || /^(?:from|to|von|bis|start|end|beginn|ende|start date|end date|startdatum|enddatum)$/.test(words(d.labels[0] || ''))
      || /date ?section|start ?date|end ?date|month ?input|year ?input/.test(words(d.tech));
  };

  // Which datum of a CV entry a control asks for. Returns '' when it is not an entry field.
  const entryKey = (kind, d) => {
    // A question about the languages the person speaks ("Which language(s) can you speak fluently?") is one choice
    // field of the profile rules, not a CV language entry (Real Use Fixes 2).
    if (I.matchRules(I.RULES, d.labels.join(' ')) === 'spoken_languages') return '';
    const label = words(d.labels.join(' '));
    const all = words([d.labels.join(' '), d.group.text, d.placeholder, d.tech].join(' '));
    if (d.kind === 'checkbox') {
      if (CONSENT.test(label)) return '';
      if ((kind === 'work' || kind === 'education') && CURRENT.test(label || all)) return 'current';
      if (kind === 'language' && FLUENT.test(label)) return 'fluent';
      return '';
    }
    if (CONSENT.test(label)) return '';
    if (kind === 'work' || kind === 'education') {
      if (/\bdescription\b|responsibilit|\bduties\b|\btasks\b|achievements|beschreibung|aufgaben|verantwortung|role summary/.test(label)) return kind === 'work' ? 'description' : 'details';
      if (looksLikeDate(d)) {
        const part = datePart(d);
        return part ? `date:${dateRole(d) || '?'}:${part}` : '';
      }
      if (/\bcountry\b|\bland\b/.test(label)) return 'country';
      if (/\bstate\b|\bprovince\b|bundesland|\bregion\b/.test(label)) return 'state';
      if (/\blocation\b|\bcity\b|\bort\b|\bstadt\b|\bstandort\b|arbeitsort|\btown\b|\bplace\b|wohnort|studienort/.test(label)) return 'location';
    }
    if (kind === 'work') {
      if (/\bcompany\b|\bemployer\b|organi[sz]ation|\bfirm\b|arbeitgeber|unternehmen|\bfirma\b|\bbetrieb\b/.test(label)) return 'company';
      if (/job ?title|position title|\btitle\b|\brole\b|\bposition\b|berufsbezeichnung|stellenbezeichnung|\bbezeichnung\b|jobtitel|\btitel\b|\bfunktion\b|\btaetigkeit\b/.test(label)) return 'job_title';
      if (/\bcompany\b|\bemployer\b/.test(all)) return 'company';
      if (/job ?title/.test(all)) return 'job_title';
      return '';
    }
    if (kind === 'education') {
      if (/other (?:school|institution|university)|(?:school|institution|university) (?:name )?(?:if )?other|andere (?:hochschule|schule|einrichtung|universitaet)|sonstige (?:hochschule|schule|einrichtung)/.test(label)) return 'school_other';
      if (/field of study|\bmajor\b|discipline|area of study|\bsubject\b|studiengang|studienfach|fachrichtung|studienrichtung|\bfach\b|\bcourse\b|specialization/.test(label)) return 'field';
      if (/\bgpa\b|\bgrade\b|\bnote\b|abschlussnote|overall result|\bresult\b|\bscore\b|durchschnitt/.test(label)) return 'grade';
      if (/\bdegree\b|abschluss|qualification|level of education|bildungsabschluss|\babschlussart\b/.test(label)) return 'degree';
      if (/\bschool\b|universit|institution|college|hochschule|\bschule\b|bildungseinrichtung|einrichtung|akademie/.test(label)) return 'school';
      if (/field ?of ?study|studiengang/.test(all)) return 'field';
      if (/\bschool\b|institution/.test(all)) return 'school';
      if (/\bdegree\b/.test(all)) return 'degree';
      return '';
    }
    if (kind === 'language') {
      if (/overall|proficiency|\blevel\b|niveau|kenntnisstand|fluency|\bkenntnisse\b|reading|writing|speaking|comprehension|\blesen\b|\bschreiben\b|\bsprechen\b|verstehen|beherrsch/.test(label)) return 'proficiency';
      if (/language|sprache/.test(label) || /language ?input|language ?select/.test(words(d.tech))) return 'language';
      return '';
    }
    if (kind === 'skill') {
      if (/\byears?\b|\bjahre?\b|last used|zuletzt|\blevel\b|niveau/.test(label)) return '';
      if (/skill|kenntnis|kompetenz|faehigkeit|technolog|\btools?\b/.test(label) || /skill/.test(words(d.tech))) return 'skill';
      return '';
    }
    return '';
  };

  // Labels that name a work or education datum without any section around them ("Company name").
  const kindFromLabel = (d) => {
    const label = words(d.labels[0] || '');
    if (/^(?:current |previous |most recent )?(?:company(?: name)?|employer(?: name)?|job title|position title|arbeitgeber|berufsbezeichnung)$/.test(label)) return 'work';
    if (/^(?:school(?: or (?:university|institution))?|university|institution|degree(?: type)?|field of study|major|hochschule|studiengang|abschluss)$/.test(label)) return 'education';
    return '';
  };

  // ---- Cards: one repeated entry each ---------------------------------------------------------------------
  const ANCHORS = { work: ['company', 'job_title'], education: ['school', 'degree', 'field'], language: ['language'], skill: ['skill'] };

  const groupCards = (kind, fields) => {
    const anchorKey = ANCHORS[kind].find((key) => fields.some((field) => field.entryKey === key));
    if (!anchorKey) return [{ element: null, fields }];
    const anchors = fields.filter((field) => field.entryKey === anchorKey);
    // Highest ancestor of each anchor that holds no other anchor of the same key.
    const cardElements = anchors.map((anchor) => {
      let node = anchor.el;
      while (node.parentElement && node.parentElement !== document.body
        && !anchors.some((other) => other !== anchor && node.parentElement.contains(other.el))) node = node.parentElement;
      return node;
    });
    const wrapped = cardElements.every((element, index) => fields.some((field) => field !== anchors[index] && element.contains(field.el)));
    const cards = anchors.map((anchor, index) => ({ element: wrapped ? cardElements[index] : null, anchor, fields: [] }));
    for (const field of fields) {
      let card = wrapped ? cards.find((item) => item.element.contains(field.el)) : null;
      if (!card) {
        // Flat layout: a field belongs to the nearest anchor before it.
        const before = cards.filter((item) => item.anchor.el === field.el || (item.anchor.el.compareDocumentPosition(field.el) & Node.DOCUMENT_POSITION_FOLLOWING));
        card = before[before.length - 1] || cards[0];
      }
      card.fields.push(field);
    }
    return cards;
  };

  // Dates without a role ("Month", "Year" twice): the first group is the start, the second the end.
  const resolveDates = (card) => {
    const unknown = card.fields.filter((field) => /^date:\?:/.test(field.entryKey));
    if (!unknown.length) return;
    const parts = new Map();
    for (const field of unknown) {
      const part = field.entryKey.split(':')[2];
      const seen = parts.get(part) || 0;
      const known = card.fields.filter((other) => other.entryKey === `date:start:${part}`).length;
      field.entryKey = `date:${seen + known === 0 ? 'start' : 'end'}:${part}`;
      parts.set(part, seen + 1);
    }
  };

  // ---- CV values -------------------------------------------------------------------------------------------
  const MONTHS_DE = ['januar', 'februar', 'maerz', 'april', 'mai', 'juni', 'juli', 'august', 'september', 'oktober', 'november', 'dezember'];
  const MONTHS_EN = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
  const parseMonthYear = (value) => {
    const match = /^(?:(\d{2})\/)?(\d{4})$/.exec(clean(value));
    return match ? { month: match[1] ? Number(match[1]) : 0, year: Number(match[2]) } : null;
  };

  const LANGUAGE_NAMES = {
    deutsch: ['german', 'deutsch'], englisch: ['english', 'englisch'], franzoesisch: ['french', 'franzoesisch', 'francais'],
    spanisch: ['spanish', 'spanisch', 'espanol'], italienisch: ['italian', 'italienisch'], portugiesisch: ['portuguese', 'portugiesisch'],
    niederlaendisch: ['dutch', 'niederlaendisch'], polnisch: ['polish', 'polnisch'], russisch: ['russian', 'russisch'],
    ukrainisch: ['ukrainian', 'ukrainisch'], tuerkisch: ['turkish', 'tuerkisch'], arabisch: ['arabic', 'arabisch'],
    persisch: ['persian', 'farsi', 'persisch'], farsi: ['persian', 'farsi', 'persisch'], chinesisch: ['chinese', 'chinese mandarin', 'mandarin', 'chinesisch'],
    mandarin: ['chinese mandarin', 'mandarin', 'chinese'], japanisch: ['japanese', 'japanisch'], koreanisch: ['korean', 'koreanisch'],
    hindi: ['hindi'], griechisch: ['greek', 'griechisch'], rumaenisch: ['romanian', 'rumaenisch'], kroatisch: ['croatian', 'kroatisch'],
    serbisch: ['serbian', 'serbisch'], tschechisch: ['czech', 'tschechisch'], ungarisch: ['hungarian', 'ungarisch'],
    schwedisch: ['swedish', 'schwedisch'], daenisch: ['danish', 'daenisch'], norwegisch: ['norwegian', 'norwegisch'],
    finnisch: ['finnish', 'finnisch'], hebraeisch: ['hebrew', 'hebraeisch'], urdu: ['urdu'], bengalisch: ['bengali', 'bengalisch'],
    vietnamesisch: ['vietnamese', 'vietnamesisch'], kurdisch: ['kurdish', 'kurdisch'], albanisch: ['albanian', 'albanisch'],
  };
  const FIELDS = {
    informatik: ['computer science', 'informatik', 'computer and information science', 'computing'],
    'angewandte informatik': ['computer science', 'applied computer science', 'informatik'],
    wirtschaftsinformatik: ['information systems', 'business informatics', 'management information systems', 'wirtschaftsinformatik'],
    'data science': ['data science', 'data science and analytics'],
    'kuenstliche intelligenz': ['artificial intelligence', 'kuenstliche intelligenz'], 'maschinelles lernen': ['machine learning'],
    betriebswirtschaftslehre: ['business administration', 'business', 'betriebswirtschaftslehre'], bwl: ['business administration', 'business'],
    volkswirtschaftslehre: ['economics', 'volkswirtschaftslehre'], vwl: ['economics'], wirtschaftswissenschaften: ['economics', 'business'],
    mathematik: ['mathematics', 'math', 'mathematik'], statistik: ['statistics', 'statistik'], physik: ['physics', 'physik'],
    chemie: ['chemistry', 'chemie'], biologie: ['biology', 'biologie'], elektrotechnik: ['electrical engineering', 'elektrotechnik'],
    maschinenbau: ['mechanical engineering', 'maschinenbau'], wirtschaftsingenieurwesen: ['industrial engineering', 'industrial engineering and management'],
    psychologie: ['psychology', 'psychologie'], soziologie: ['sociology', 'soziologie'], politikwissenschaft: ['political science'],
    rechtswissenschaft: ['law', 'rechtswissenschaft'], medizin: ['medicine', 'medizin'], management: ['management'],
    'business analytics': ['business analytics', 'analytics'], wirtschaftsmathematik: ['mathematics', 'business mathematics'],
  };
  const DEGREE_WORDS = {
    master: [['master s degree', 'masters degree', 'master degree', 'master s', 'masters', 'master'], ['master of science', 'master of arts', 'msc', 'm sc', 'ms', 'ma', 'm a', 'mba', 'postgraduate', 'graduate degree', 'diplom']],
    bachelor: [['bachelor s degree', 'bachelors degree', 'bachelor degree', 'bachelor s', 'bachelors', 'bachelor'], ['bachelor of science', 'bachelor of arts', 'bachelor of engineering', 'bsc', 'b sc', 'bs', 'ba', 'b a', 'beng', 'undergraduate']],
    doctorate: [['doctorate', 'doctoral degree', 'doctorate degree', 'promotion', 'phd', 'ph d'], ['doctor of philosophy', 'doctoral', 'dr']],
    high_school: [['high school diploma', 'high school', 'abitur', 'secondary school', 'allgemeine hochschulreife'], ['secondary', 'a levels', 'a-levels', 'hochschulreife']],
    vocational: [['vocational', 'apprenticeship', 'ausbildung', 'berufsausbildung'], ['trade school', 'vocational training']],
  };
  const CITIES = {
    muenchen: 'Munich', koeln: 'Cologne', nuernberg: 'Nuremberg', 'frankfurt am main': 'Frankfurt', frankfurt: 'Frankfurt',
    duesseldorf: 'Dusseldorf', hannover: 'Hanover', braunschweig: 'Brunswick', wien: 'Vienna', zuerich: 'Zurich', genf: 'Geneva',
    deutschland: 'Germany', oesterreich: 'Austria', schweiz: 'Switzerland',
  };
  const english = (text) => CITIES[words(text)] || '';
  const DEGREE_NEVER = /\bjunior\b|\bjuris\b|\bmedicine\b|\bmedical\b|\bassociate\b|\bpre ?bachelor/;
  const LEVEL_ORDINAL = { A1: 1, A2: 2, B1: 3, B2: 4, C1: 5, C2: 6, Muttersprache: 7 };
  const optionOrdinal = (text) => {
    const value = words(text);
    const cefr = /(?:^|[^a-z0-9])([abc][12])(?:[^a-z0-9]|$)/.exec(value);
    if (cefr) return LEVEL_ORDINAL[cefr[1].toUpperCase()];
    // German scales: Grundkenntnisse A1-A2, gut B2, sehr gut and fliessend C1, verhandlungssicher C2.
    if (/native|bilingual|mother tongue|muttersprach|erstsprache/.test(value)) return 7;
    if (/verhandlungssicher|\bexpert\b|mastery/.test(value)) return 6;
    if (/full professional|\bproficient\b|\badvanced\b|fortgeschritten|sehr gut|very good|excellent|\bfluent\b|fliessend/.test(value)) return 5;
    if (/professional working|upper intermediate|\bgut\b|\bgood\b/.test(value)) return 4;
    if (/limited working|intermediate|conversational|\bmittel/.test(value)) return 3;
    if (/elementary|\bbasic\b|beginner|grundkenntnisse|anfaenger|minimal|\blimited\b/.test(value)) return 2;
    return 0;
  };

  const fieldOptions = (entry) => {
    const own = words(entry.field);
    const english = words(entry.field_en);
    return [english, own, ...(FIELDS[own] || [])].filter(Boolean);
  };

  // Index of the option that means the wanted value, or -1. Never a placeholder option.
  const pickOption = (options, key, entry, kind) => {
    const normalized = options.map((text) => words(text));
    const usable = (index) => !isPlaceholder(options[index], 'x') && normalized[index];
    const exact = (wanted) => normalized.findIndex((text, index) => usable(index) && wanted.includes(text));
    const partial = (wanted) => normalized.findIndex((text, index) => usable(index) && wanted.some((want) => want.length >= 4 && (text.startsWith(want) || text.includes(` ${want}`) || want.startsWith(text) && text.length >= 4)));
    if (key === 'degree') {
      const level = entry.level;
      if (!level || !DEGREE_WORDS[level]) return -1;
      const [primary, secondary] = DEGREE_WORDS[level];
      const own = words(entry.degree).replace(/\./g, '').replace(/['’]/g, ' ').replace(/\s+/g, ' ').trim();
      const ok = (index) => usable(index) && !(DEGREE_NEVER.test(normalized[index]) && !DEGREE_NEVER.test(own));
      const scored = normalized.map((text, index) => {
        if (!ok(index)) return -1;
        const plain = text.replace(/\./g, '').replace(/['’]/g, ' ').replace(/\s+/g, ' ').trim();
        if (plain === own) return 6;
        if (primary.includes(plain)) return 5;
        if (primary.some((word) => new RegExp(`(?:^| )${word}(?: |$)`).test(plain))) return 4;
        if (secondary.includes(plain)) return 3;
        if (secondary.some((word) => word.length >= 3 && new RegExp(`(?:^| )${word}(?: |$)`).test(plain))) return 2;
        return -1;
      });
      const best = Math.max(...scored);
      return best > 0 ? scored.indexOf(best) : -1;
    }
    if (key === 'field') { const wanted = fieldOptions(entry); const hit = exact(wanted); return hit >= 0 ? hit : partial(wanted); }
    if (key === 'language') {
      const own = words(entry.language);
      const wanted = [own, ...(LANGUAGE_NAMES[own] || [])];
      const hit = exact(wanted);
      return hit >= 0 ? hit : normalized.findIndex((text, index) => usable(index) && wanted.some((want) => text.startsWith(`${want} `) || text === want));
    }
    if (key === 'proficiency') {
      const wanted = LEVEL_ORDINAL[entry.level] || 0;
      if (!wanted) return -1;
      let best = -1; let bestOrdinal = 0; let bestTaste = -1;
      normalized.forEach((text, index) => {
        if (!usable(index)) return;
        const ordinal = optionOrdinal(options[index]);
        // Same level: C1 prefers "Full Professional", C2 and native prefer "Fluent" or "Native".
        const taste = /native|bilingual|muttersprach/.test(text) ? 3 : (/\bfluent\b|fliessend/.test(text) ? (wanted >= 6 ? 2 : 0) : 1);
        if (ordinal && ordinal <= wanted && (ordinal > bestOrdinal || (ordinal === bestOrdinal && taste > bestTaste))) {
          best = index; bestOrdinal = ordinal; bestTaste = taste;
        }
      });
      // Never above the stated level, and not far below it (a native speaker may be "fluent").
      return best >= 0 && (bestOrdinal >= wanted - 1 || (wanted === 7 && bestOrdinal >= 5)) ? best : -1;
    }
    if (key === 'country') return I.bestOption(options, entry.country || '');
    if (key === 'location') return I.bestOption(options, entry.city || '');
    if (key === 'school') { const hit = exact([words(entry.school)]); return hit; }
    if (key === 'skill') return exact([words(entry)]);
    return -1;
  };

  const monthCandidates = (month) => [String(month), String(month).padStart(2, '0'), MONTHS_DE[month - 1], MONTHS_EN[month - 1],
    MONTHS_DE[month - 1].slice(0, 3), MONTHS_EN[month - 1].slice(0, 3), 'maerz'].slice(0, month === 3 ? 7 : 6);

  // The text to write for a key, or { manual: reason } when a person has to decide.
  const textValue = (kind, key, entry, field) => {
    if (kind === 'skill') return typeof entry === 'string' ? entry : '';
    if (key.startsWith('date:')) {
      const [, role, part] = key.split(':');
      if (role === 'end' && entry.current) return { current: true };
      const date = parseMonthYear(role === 'start' ? entry.start : entry.end);
      if (!date) return '';
      const mm = String(date.month).padStart(2, '0'); const yyyy = String(date.year);
      if (part === 'year') return yyyy;
      if (!date.month) return '';
      if (part === 'month') return mm;
      if (part === 'month_input') return `${yyyy}-${mm}`;
      if (part === 'month_year') {
        const hint = words(`${field.placeholder} ${field.labels.join(' ')}`);
        if (/\bmm ?\. ?(?:yyyy|jjjj)\b/.test(hint)) return `${mm}.${yyyy}`;
        if (/\b(?:yyyy|jjjj) ?- ?mm\b/.test(hint)) return `${yyyy}-${mm}`;
        return `${mm}/${yyyy}`;
      }
      return { manual: `${mm}/${yyyy}: the form asks for a day, which the CV data does not have` };
    }
    switch (key) {
      case 'job_title': return entry.title;
      case 'company': return entry.employer;
      case 'location': return [entry.city, entry.country].filter(Boolean).join(', ');
      case 'country': return entry.country;
      case 'description': {
        const bullets = entry.description || [];
        if (!bullets.length) return '';
        const limit = field.maxLength || 4000;
        const joined = [];
        for (const bullet of bullets) {
          const next = field.kind === 'textarea' ? [...joined, `- ${bullet}`].join('\n') : [...joined, bullet].join('; ');
          if (next.length > limit) break;
          joined.push(field.kind === 'textarea' ? `- ${bullet}` : bullet);
        }
        return field.kind === 'textarea' ? joined.join('\n') : joined.join('; ');
      }
      case 'school': case 'school_other': return entry.school;
      case 'degree': return entry.degree;
      case 'field': return entry.field;
      case 'grade':
        if (/\bgpa\b/.test(words(field.labels.join(' ')))) return { manual: `German grade ${entry.grade || '?'}: a GPA is not the same scale` };
        return entry.grade;
      case 'language': return entry.language;
      case 'proficiency': return entry.level;
      default: return '';
    }
  };

  // What to type into a search dropdown for a key, most likely match first.
  const searchTerms = (kind, key, entry) => {
    const german = /^de/i.test(document.documentElement.lang || '');
    const both = (own, others) => (german ? [own, ...others] : [...others, own]).filter(Boolean);
    if (key === 'location') return both(entry.city, [english(entry.city)]).concat(entry.city && entry.country ? [`${entry.city}, ${entry.country}`] : []);
    if (key === 'country') return both(entry.country, [english(entry.country)]);
    if (key === 'school' || key === 'school_other') return [entry.school];
    if (key === 'field') {
      const own = words(entry.field);
      const others = fieldOptions(entry).filter((term) => words(term) !== own);
      // A name that is the same in both languages ("Data Science") goes first; otherwise the page language decides.
      return (FIELDS[own] || [])[0] === own ? [entry.field, ...others] : both(entry.field, others);
    }
    if (key === 'language') { const own = words(entry.language); return both(entry.language, (LANGUAGE_NAMES[own] || []).filter((name) => name !== own)); }
    if (key === 'degree') return DEGREE_WORDS[entry.level] ? [entry.degree, ...DEGREE_WORDS[entry.level][0].slice(0, 2)] : [entry.degree];
    if (key === 'job_title') return [entry.title];
    if (key === 'company') return [entry.employer];
    return [];
  };

  // ---- Matching cards to CV entries ---------------------------------------------------------------------
  const similar = (a, b) => {
    const x = words(a); const y = words(b);
    if (!x || !y) return 0;
    if (x === y) return 1;
    if (x.includes(y) || y.includes(x)) return 0.9;
    const tx = new Set(x.split(' ').filter((t) => t.length > 2)); const ty = new Set(y.split(' ').filter((t) => t.length > 2));
    const both = [...tx].filter((t) => ty.has(t)).length;
    return both / Math.max(1, new Set([...tx, ...ty]).size);
  };
  const identity = (kind, card) => {
    const value = (key) => { const field = card.fields.find((item) => item.entryKey === key); return field ? (typeof field.value === 'string' ? field.value : '') : ''; };
    if (kind === 'work') return { company: value('company'), title: value('job_title') };
    if (kind === 'education') return { school: value('school') || value('school_other'), degree: value('degree') };
    if (kind === 'language') return { language: value('language') };
    return { skill: value('skill') };
  };
  const matches = (kind, id, entry) => {
    if (kind === 'work') return Math.max(id.company ? similar(id.company, entry.employer) : 0, id.title && !id.company ? similar(id.title, entry.title) : 0);
    if (kind === 'education') return id.school && !/^other$/i.test(id.school) ? similar(id.school, entry.school) : 0;
    if (kind === 'language') {
      const own = words(entry.language);
      return [own, ...(LANGUAGE_NAMES[own] || [])].some((name) => words(id.language) === name || words(id.language).startsWith(`${name} `)) ? 1 : 0;
    }
    return similar(id.skill, entry) >= 0.9 ? 1 : 0;
  };
  const hasIdentity = (id) => Object.values(id).some((value) => clean(value) && !/^other$/i.test(clean(value)));

  // ---- Plan -----------------------------------------------------------------------------------------------
  const candidates = () => {
    const seen = new Set();
    const list = [];
    for (const el of I.allElements(document, CONTROLS)) {
      if (seen.has(el)) continue; seen.add(el);
      const type = (el.type || '').toLowerCase();
      if (el.tagName === 'INPUT' && ['hidden', 'submit', 'button', 'reset', 'image', 'password', 'file', 'range', 'color'].includes(type)) continue;
      if (el.disabled || el.readOnly || el.getAttribute('aria-disabled') === 'true' || !I.visible(el)) continue;
      if (el.tagName !== 'INPUT' && el.tagName !== 'SELECT' && el.tagName !== 'TEXTAREA' && el.closest('[role="listbox"], [role="option"]')) continue;
      if (el.getAttribute('aria-hidden') === 'true' || el.classList.contains('requiredInput')) continue;
      list.push(el);
    }
    return list;
  };

  // hints (form agent, setting form_agent): the CV entry part of a control the rules do not know, from the stored
  // mapping (agent.js entryHint); it never overrides a section the page names itself.
  const collect = (elements, hints = null) => {
    const fields = [];
    for (const el of elements) {
      const type = (el.type || '').toLowerCase();
      const section = sectionOf(el);
      const d = describeControl(el);
      let kind = section.kind || kindFromLabel(d);
      let key = kind ? entryKey(kind, d) : '';
      let mapped = null;
      if (!key && hints) {
        const hint = hints(el);
        if (hint && (!kind || hint.kind === kind)) { kind = hint.kind; key = hint.entryKey; mapped = hint; }
      }
      if (!kind || (type === 'search' && kind !== 'skill')) continue;
      if (!key) continue;
      fields.push({ ...d, section: kind, sectionElement: section.element, entryKey: key, ...(mapped ? { mapped: mapped.by, mapIdentity: mapped.identity } : {}) });
    }
    return fields;
  };

  // A card that is an editor dialog, or that names its kind, also takes the controls inside it that have no
  // section of their own ("Location" and "Description" next to "Company Name" in a Workday editor).
  const adopt = (kind, cards, elements, claimed, hints = null) => {
    for (const card of cards) {
      const box = card.element;
      if (!box || !(inDialog(box) || box.matches('[role="dialog"], dialog') || kindOfText(techOf(box), KIND_TECH) === kind || kindOfText(directHeading(box), KIND_HEADINGS) === kind)) continue;
      for (const el of elements) {
        if (claimed.has(el) || !box.contains(el)) continue;
        const d = describeControl(el);
        const own = entryKey(kind, d);
        const hint = !own && hints ? hints(el) : null;
        const key = own || (hint && hint.kind === kind ? hint.entryKey : '');
        if (!key) continue;
        card.fields.push({ ...d, section: kind, sectionElement: box, entryKey: key, ...(!own && hint ? { mapped: hint.by, mapIdentity: hint.identity } : {}) });
        claimed.add(el);
      }
      card.fields.sort((a, b) => (a.el.compareDocumentPosition(b.el) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
    }
  };

  const plan = (cv, hints = null) => {
    const elements = candidates();
    const fields = collect(elements, hints);
    const byKind = {};
    for (const kind of KINDS) {
      const own = fields.filter((field) => field.section === kind);
      // A lone "Language" select without any proficiency control is a site language switch, not an entry.
      if (kind === 'language' && !own.some((field) => ['proficiency', 'fluent'].includes(field.entryKey))) continue;
      if (!own.length) continue;
      byKind[kind] = groupCards(kind, own);
    }
    const claimed = new Set();
    for (const cards of Object.values(byKind)) for (const card of cards) for (const field of card.fields) claimed.add(field.el);
    for (const [kind, cards] of Object.entries(byKind)) { adopt(kind, cards, elements, claimed, hints); cards.forEach(resolveDates); }
    return { cv, byKind, claimed, hints };
  };

  // Entries the section already shows as saved text (a Workday record, a chip): never filled a second time.
  const savedText = (kind, cards) => {
    const containers = new Set();
    for (const card of cards) for (const field of card.fields) if (field.sectionElement) containers.add(field.sectionElement);
    const button = addButtonFor(kind, document);
    if (button) { const own = sectionOf(button).element; if (own) containers.add(own); }
    const outer = [...containers].filter((node) => ![...containers].some((other) => other !== node && other.contains(node)));
    return words(outer.map((node) => textWithout(node)).join(' '));
  };
  const shownAsSaved = (kind, entry, haystack) => {
    if (!haystack) return false;
    const has = (text) => { const value = words(text); return value.length >= 3 && new RegExp(`(?:^| )${value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?: |$)`).test(haystack); };
    if (kind === 'work') return has(entry.employer) && has(entry.title);
    if (kind === 'education') return has(entry.school);
    if (kind === 'language') { const own = words(entry.language); return [own, ...(LANGUAGE_NAMES[own] || [])].some(has); }
    return has(entry);
  };

  const assign = (kind, cards, cv) => {
    const list = (cv && (kind === 'language' ? cv.languages : kind === 'skill' ? cv.skills : cv[kind])) || [];
    const used = new Set();
    const result = cards.map(() => ({ entry: null, foreign: false }));
    cards.forEach((card, index) => {
      const id = identity(kind, card);
      if (!hasIdentity(id)) return;
      let best = -1; let score = 0;
      list.forEach((entry, position) => { const s = matches(kind, id, entry); if (!used.has(position) && s > score) { best = position; score = s; } });
      if (best >= 0 && score >= 0.5) { used.add(best); result[index].entry = list[best]; }
      else result[index].foreign = true;
    });
    const haystack = savedText(kind, cards);
    const saved = new Set();
    list.forEach((entry, position) => { if (!used.has(position) && shownAsSaved(kind, entry, haystack)) { used.add(position); saved.add(position); } });
    let next = 0;
    cards.forEach((card, index) => {
      if (result[index].entry || result[index].foreign) return;
      while (next < list.length && used.has(next)) next += 1;
      if (next < list.length) { used.add(next); result[index].entry = list[next]; next += 1; }
    });
    return { result, missing: list.filter((_, position) => !used.has(position)), saved: saved.size };
  };

  // ---- Writing ----------------------------------------------------------------------------------------------
  const writeText = (field, value) => {
    if (field.value) return words(field.value) === words(value) ? 'kept' : 'differs';
    return I.setText(field.el, value) ? 'filled' : 'no_match';
  };

  const writeChoice = (field, index) => {
    const el = field.el;
    if (index < 0) return field.value ? 'kept_other' : 'no_match';
    const wanted = field.options[index];
    if (field.value) return words(field.value) === words(wanted) ? 'kept' : 'differs';
    if (field.kind === 'select') {
      el.focus({ preventScroll: true });
      el.selectedIndex = index;
      I.fire(el, ['input', 'change']);
      return words(currentValue(el, 'select')) === words(wanted) ? 'filled' : 'no_match';
    }
    return 'manual';
  };

  // On a portal that may show a CAPTCHA when a box is ticked (Lever, a page with a CAPTCHA widget), no box is ticked.
  let noTicks = false;
  const writeCheckbox = async (field, wanted) => {
    const el = field.el;
    const now = currentValue(el, 'checkbox');
    if (now === wanted) return 'kept';
    if (!wanted) return 'differs';
    if (noTicks) return { status: 'yours', value: 'Tick it yourself: this portal may show a CAPTCHA when a box is ticked' };
    if (I.sensitiveChoice && I.sensitiveChoice(el)) return { status: 'yours', value: '' };
    el.click();
    for (let wait = 0; wait < 8 && currentValue(el, 'checkbox') !== true; wait += 1) await sleep(60);
    return currentValue(el, 'checkbox') === true ? 'filled' : 'no_match';
  };

  const fillField = async (kind, field, entry) => {
    const key = field.entryKey;
    // A select without a placeholder shows its first option until someone chooses: that is no answer yet.
    if (field.kind === 'select' && field.el.selectedIndex === 0 && field.blankCard && !field.options.some((text, index) => isPlaceholder(text, field.el.options[index].value))) field.value = '';
    if (key === 'current') return writeCheckbox(field, Boolean(entry.current));
    if (key === 'fluent') return writeCheckbox(field, (LEVEL_ORDINAL[entry.level] || 0) >= 5);
    if (key === 'state' || key === 'details') return field.value ? 'kept' : 'no_value';
    const C = window.__jfControls;
    if (field.kind === 'listbox' && C) {
      if (field.value) return 'kept';
      if (!key.startsWith('date:') && !textValue(kind, key, entry, field)) return 'no_value';
      return C.openAndPick(field.el, (texts) => {
        if (key.startsWith('date:')) {
          const value = textValue(kind, key, entry, field);
          if (!value || typeof value !== 'string') return -1;
          return I.bestOption(texts, key.split(':')[2] === 'month' ? monthCandidates(Number(value)) : [value]);
        }
        if (key === 'school') {
          const hit = pickOption(texts, 'school', entry, kind);
          return hit >= 0 ? hit : texts.findIndex((text) => /^(?:other|others|sonstige|andere|other school|other institution|not listed)$/.test(words(text)));
        }
        return pickOption(texts, key, entry, kind);
      });
    }
    if (field.kind === 'combobox' && C) {
      if (field.value) return 'kept';
      if (kind === 'skill') return 'manual';
      const terms = searchTerms(kind, key, entry);
      if (!terms.length) return 'no_value';
      return C.pick(field.el, terms);
    }
    if (field.kind === 'select' || field.kind === 'listbox') {
      if (key.startsWith('date:')) {
        const value = textValue(kind, key, entry, field);
        if (value && value.current) return field.value ? 'differs' : 'kept';
        if (!value || typeof value !== 'string') return field.value ? 'kept' : 'no_value';
        const part = key.split(':')[2];
        const wanted = part === 'month' ? monthCandidates(Number(value)) : [value];
        return writeChoice(field, I.bestOption(field.options, wanted));
      }
      if (!textValue(kind, key, entry, field)) return field.value ? 'kept' : 'no_value';
      if (key === 'proficiency') return writeChoice(field, pickOption(field.options, 'proficiency', entry, kind));
      if (key === 'school') {
        const hit = pickOption(field.options, 'school', entry, kind);
        if (hit >= 0) return writeChoice(field, hit);
        const other = field.options.findIndex((text) => /^(?:other|others|sonstige|andere|other school|other institution|not listed|nicht aufgefuehrt)$/.test(words(text)));
        return writeChoice(field, other);
      }
      return writeChoice(field, pickOption(field.options, key, entry, kind));
    }
    if (field.kind === 'combobox') {
      const value = textValue(kind, key, entry, field);
      return { status: field.value ? 'kept' : 'manual', value: typeof value === 'string' ? value : '' };
    }
    const value = textValue(kind, key, entry, field);
    if (value && value.current) return field.value ? 'differs' : 'kept';
    if (value && value.manual) return { status: field.value ? 'kept' : 'manual', value: value.manual };
    if (!value) return field.value ? 'kept' : 'no_value';
    if (key === 'skill') return writeText(field, value);
    return writeText(field, value);
  };

  const reportField = (field, extra) => ({
    id: I.idFor(field.el), label: field.label, kind: field.kind === 'listbox' || field.kind === 'combobox' ? 'select' : field.kind,
    key: null, entryKey: field.entryKey, section: field.section, required: field.required,
    filled: field.kind === 'checkbox' ? field.value === true : Boolean(field.value), options: field.options.slice(0, 60),
    source: 'cv', ...(field.mapped ? { mapped: field.mapped, mapIdentity: field.mapIdentity } : {}), ...extra,
  });

  // ---- "Add" buttons --------------------------------------------------------------------------------------
  const ADD = [
    /^(?:\+ ?)?(?:add|add another|add more|add new)(?: (?:another|more|new|a|an))?(?: (?:work experience|experiences?|educations?|languages?|skills?|entry|entries|position|role|school|degree|item|record))?(?: \((?:education|experience|language|skill)s?\))?$/,
    /^(?:\+ ?)?(?:(?:weitere[nrs]?|neue[nrs]?|eine[nrs]?) )?(?:(?:station|eintrag|position|berufserfahrung|ausbildung|bildungsweg|sprachen?|kenntniss?e?|taetigkeit|abschluss|praktikum|erfahrung) )?hinzufuegen$/,
    /^\+$/,
  ];
  const NEVER_CLICK = /submit|apply|bewerb|\bsend|senden|absenden|\bsave\b|speicher|continue|\bweiter\b|\bnext\b|review|delete|remove|loesch|entfern|upload|hochlad|sign|login|log in|anmeld|registr|account|konto|captcha|consent|agree|zustimm|accept|akzept|cancel|abbrech|close|schliess|\bok\b|done|fertig/;

  const addButtonFor = (kind, scope) => {
    const buttons = I.allElements(scope || document, 'button, [role="button"]');
    return buttons.find((button) => {
      if (!I.visible(button) || button.disabled || button.getAttribute('aria-disabled') === 'true') return false;
      if (button.tagName === 'BUTTON' && button.type !== 'button' && button.closest('form')) return false; // would submit
      if (button.closest('a[href]')) return false;
      const text = words(clean(button.textContent) || button.getAttribute('aria-label') || '');
      const extra = words([button.getAttribute('aria-label'), button.getAttribute('title'), clean(button.textContent)].join(' '));
      if (!ADD.some((pattern) => pattern.test(text)) || NEVER_CLICK.test(extra)) return false;
      const own = sectionOf(button);
      const named = KINDS.find((item) => new RegExp(item === 'work' ? 'experience|berufserfahrung|work' : item === 'education' ? 'education|ausbildung|bildung' : item === 'language' ? 'language|sprache' : 'skill|kenntnis').test(`${extra} ${words(techOf(button))}`));
      return (own.kind || named) === kind && (!named || named === kind);
    }) || null;
  };

  const cardsOf = (kind) => plan(null).byKind[kind] || [];
  const fresh = (kind, index, field) => {
    if (field.el.isConnected) return field;
    const card = cardsOf(kind)[index];
    const same = card ? card.fields.filter((item) => item.entryKey === field.entryKey) : [];
    return same.length === 1 ? Object.assign(field, { el: same[0].el, value: same[0].value, options: same[0].options }) : field;
  };

  // Click "Add" until the CV entries have rows: one row per click, each click checked. A row that opens in a
  // dialog (an editor with its own Save) is filled once and left for the person to save.
  const addRows = async (kind, wanted) => {
    const report = { added: 0, editor: false, button: false };
    for (let round = 0; round < Math.min(wanted, 10); round += 1) {
      const button = addButtonFor(kind, document);
      if (!button) break;
      report.button = true;
      if (cardsOf(kind).some((card) => card.fields.some((field) => inDialog(field.el)))) { report.editor = true; break; }
      const before = new Set(cardsOf(kind).flatMap((card) => card.fields.map((field) => field.el)));
      const scope = sectionOf(button).element;
      button.click();
      let fresh = [];
      for (let wait = 0; wait < 15 && !fresh.length; wait += 1) {
        await sleep(100);
        fresh = cardsOf(kind).filter((card) => card.fields.length && card.fields.every((field) => !before.has(field.el)));
      }
      if (fresh.length !== 1) break;
      report.added += 1;
      const card = fresh[0];
      if (card.fields.some((field) => inDialog(field.el)) || (scope && !card.fields.every((field) => scope.contains(field.el)))) { report.editor = true; break; }
    }
    return report;
  };

  // ---- Fill -------------------------------------------------------------------------------------------------
  const verify = async (written) => {
    // Some widgets take a typed value back (date pickers, masked inputs): read every written value again.
    if (!written.length) return;
    await sleep(150);
    for (const { field, value, result, entry } of written) {
      const now = currentValue(field.el, field.kind);
      if (!field.el.isConnected) { result.status = 'gone'; continue; }
      if (field.kind === 'checkbox' ? now === true : words(now) === words(value)) continue;
      result.status = 'reverted'; result.value = `${value} (the page did not keep it)`;
      const date = /^date:(start|end):month_year$/.exec(field.entryKey);
      const parsed = date && entry ? parseMonthYear(date[1] === 'start' ? entry.start : entry.end) : null;
      if (parsed && parsed.month && window.__jfControls) Object.assign(result, await window.__jfControls.calendar(field.el, parsed.month, parsed.year));
    }
  };

  const fill = async (initial, context = {}) => {
    noTicks = Boolean(context.noTicks);
    let current = initial;
    const cv = current.cv;
    const notes = [];
    if (!cv) {
      const kinds = Object.keys(current.byKind);
      if (kinds.length) notes.push({ id: 'jf-note-cv', label: 'CV data for forms', kind: 'note', status: 'cv_missing',
        value: context.cvError || 'No CV data: guide stage 6 writes Job App Docs/lebenslauf_daten.yaml' });
      const fields = [];
      for (const cards of Object.values(current.byKind)) for (const card of cards) for (const field of card.fields)
        fields.push(reportField(field, { status: field.value === '' || field.value === false ? 'no_value' : 'kept', value: '' }));
      return [...fields, ...notes];
    }
    // Rows for CV entries that have none yet: only through a safe "Add" button of that section.
    const known = new Set(Object.values(current.byKind).flatMap((cards) => cards.flatMap((card) => card.fields.map((field) => field.el))));
    const adding = {};
    for (const kind of KINDS) {
      if (kind === 'skill') continue;
      const list = kind === 'language' ? cv.languages : cv[kind];
      if (!list || !list.length) continue;
      const { missing } = assign(kind, current.byKind[kind] || [], cv);
      if (!missing.length || !addButtonFor(kind, document)) continue;
      adding[kind] = await addRows(kind, missing.length);
    }
    if (Object.values(adding).some((item) => item.added)) current = plan(cv, current.hints);
    const results = [];
    const written = [];
    for (const kind of KINDS) {
      const cards = current.byKind[kind] || [];
      if (!cards.length && !adding[kind]) continue;
      const { result, missing } = assign(kind, cards, cv);
      // Languages for empty rows are handed out while filling (see below), not in a fixed order.
      const languagePool = [];
      if (kind === 'language') {
        const pooled = new Set([...missing, ...cards.map((card, index) => (!hasIdentity(identity(kind, card)) ? result[index].entry : null)).filter(Boolean)]);
        languagePool.push(...(cv.languages || []).filter((entry) => pooled.has(entry)));
        missing.splice(0, missing.length);
        cards.forEach((card, index) => { if (!hasIdentity(identity(kind, card))) result[index].entry = null; });
      }
      const refused = new Set();
      if (kind === 'skill' && window.__jfControls) {
        const box = cards.flatMap((card) => card.fields).find((field) => field.kind === 'combobox' && field.entryKey === 'skill');
        if (box) {
          const listed = cards.flatMap((card) => card.fields).filter((field) => field !== box && field.value).map((field) => words(field.value));
          const wanted = (cv.skills || []).filter((skill) => !listed.includes(words(skill)));
          const { added, missing: unknownSkills } = await window.__jfControls.multi(box.el, wanted, box.sectionElement);
          results.push(reportField(box, { status: added.length ? 'filled' : 'no_match', value: added.length
            ? `${added.join(', ')}${unknownSkills.length ? `; not in the portal's list: ${unknownSkills.join(', ')}` : ''}` : `none of the CV skills is in the portal's list`, entryIndex: 0 }));
          for (const card of cards) card.fields = card.fields.filter((field) => field !== box);
        }
      }
      for (const [index, card] of cards.entries()) {
        let { entry } = result[index];
        const { foreign } = result[index];
        const blankCard = !hasIdentity(identity(kind, card));
        // Languages have no order: an empty row takes the next language the portal's list offers; a language the
        // list lacks is tried once per page and then reported (an editor dialog holds only one row).
        const nameField = kind === 'language' && blankCard ? card.fields.find((field) => field.entryKey === 'language') : null;
        if (nameField && nameField.kind === 'listbox' && window.__jfControls && !nameField.value) {
          // A listbox button: open it once and take the first language of the pool that its list offers.
          entry = null;
          let chosen = null;
          const open = languagePool.filter((candidate) => !refused.has(candidate));
          const outcome = await window.__jfControls.openAndPick(nameField.el, (texts) => {
            for (const candidate of open) {
              const hit = pickOption(texts, 'language', candidate, kind);
              if (hit >= 0) { chosen = candidate; return hit; }
            }
            return -1;
          });
          if (chosen && outcome.status === 'filled') {
            entry = chosen; nameField.preset = outcome;
            languagePool.splice(languagePool.indexOf(chosen), 1);
          } else if (outcome.status === 'no_match') open.forEach((candidate) => refused.add(candidate));
        } else if (nameField) {
          entry = null;
          for (const candidate of [...languagePool]) {
            if (refused.has(candidate)) continue;
            fresh(kind, index, nameField);
            const first = await fillField(kind, nameField, candidate);
            const outcome = typeof first === 'string' ? { status: first } : first;
            if (outcome.status === 'no_match' && nameField.kind !== 'text') { refused.add(candidate); continue; }
            entry = candidate;
            nameField.preset = outcome;
            languagePool.splice(languagePool.indexOf(candidate), 1);
            break;
          }
        }
        for (const field of card.fields) {
          const addedRow = !known.has(field.el);
          if (!entry) {
            const has = field.kind === 'checkbox' ? field.value === true : Boolean(field.value);
            results.push(reportField(field, { status: has ? 'kept' : (foreign ? 'other_entry' : 'no_entry'), value: '', entryIndex: index, addedRow }));
            continue;
          }
          field.blankCard = blankCard;
          if (!field.preset) fresh(kind, index, field);
          let outcome = field.preset || await fillField(kind, field, entry);
          delete field.preset;
          if (typeof outcome === 'string') outcome = { status: outcome };
          if (outcome.status === 'kept_other') outcome.status = 'kept';
          const shown = outcome.value !== undefined ? outcome.value : (() => {
            const value = textValue(kind, field.entryKey, entry, field);
            if (value && value.current) return 'current position: no end date';
            return typeof value === 'string' ? value : '';
          })();
          const item = reportField(field, { ...outcome, value: shown, entryIndex: index, addedRow });
          if (outcome.status === 'filled' && !['listbox', 'combobox'].includes(field.kind)) written.push({ field, value: field.kind === 'checkbox' ? true : currentValue(field.el, field.kind), result: item, entry });
          results.push(item);
        }
      }
      const state = adding[kind] || {};
      if (state.editor) {
        notes.push({ id: `jf-note-${kind}-editor`, label: KIND_LABEL[kind], kind: 'note', status: 'save_entry', section: kind,
          value: 'One entry is open in an editor: check it and click its Save button yourself, then fill again for the next entry' });
      }
      if (kind === 'language') missing.push(...languagePool.filter((entry) => !refused.has(entry)));
      if (refused.size) {
        notes.push({ id: 'jf-note-language-list', label: KIND_LABEL[kind], kind: 'note', status: 'add_entries', section: kind,
          value: `Not in the portal's language list: ${[...refused].map((entry) => entry.language).join('; ')}` });
      }
      if (missing.length && kind !== 'skill') {
        const names = missing.map((entry) => (kind === 'work' ? `${entry.title}, ${entry.employer}` : kind === 'education' ? `${entry.degree} ${entry.field || ''}, ${entry.school}` : entry.language).replace(/\s+/g, ' ').trim());
        notes.push({ id: `jf-note-${kind}`, label: KIND_LABEL[kind], kind: 'note', status: 'add_entries', section: kind,
          value: `${missing.length} more ${missing.length === 1 ? 'entry' : 'entries'} to add${state.button && !state.editor ? ' (the Add button added no row)' : (state.button ? '' : ' (no Add button found)')}: ${names.join('; ')}` });
      }
    }
    await verify(written);
    return [...results, ...notes];
  };

  window.__jfEntries = {
    version: 1, plan, fill,
    // For tests and the panel.
    sectionOf: (el) => sectionOf(el).kind, entryKeyOf: (el) => { const section = sectionOf(el); const d = describeControl(el); return entryKey(section.kind || kindFromLabel(d), d); },
    pickOption, optionOrdinal, words,
  };
})();
