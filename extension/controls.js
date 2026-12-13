// jobfilter: special controls for the extended form filling (setting extended_form_filling).
// Search dropdowns that re-render while typing, listbox buttons, multi-select chips (skills), month and year
// calendar pickers, and file uploads in drop zones or hidden inputs with a check that the file name appears.
// It clicks only the control itself, its options and a calendar launcher next to it; never a submit, save,
// consent or delete control. Local only: no network. Needs filler.js first.
(() => {
  if (window.__jfControls && window.__jfControls.version === 1) return;
  const I = window.__jfFiller && window.__jfFiller.internals;
  if (!I) return;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clean = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  const words = (text) => I.norm(text).replace(/[^\p{L}\p{N}\s/&.+#'-]/gu, ' ').replace(/\s+/g, ' ').trim();
  const OPTION = '[role="option"], [role="menuitemradio"], [role="treeitem"], [role="listbox"] li, [role="listbox"] label';
  const NEVER = /submit|apply|bewerb|\bsend|senden|\bsave\b|speicher|continue|\bweiter\b|\bnext\b|delete|remove|loesch|entfern|upload|consent|agree|zustimm|accept|akzept/;

  const shown = (el) => {
    if (!el || !el.isConnected) return false;
    if (el.closest('[hidden], [aria-hidden="true"]')) return false;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    const box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0;
  };
  const optionText = (el) => clean(el.textContent);
  // The value a React dropdown shows next to its emptied search input after a choice (Greenhouse, react-select).
  const chosenNear = (el) => {
    let node = el.parentElement;
    for (let depth = 0; depth < 5 && node; depth += 1, node = node.parentElement) {
      const chosen = node.querySelector('[class*="single-value" i], [class*="singleValue"]');
      if (chosen) return clean(chosen.textContent);
    }
    return '';
  };
  const visibleOptions = () => I.allElements(document, OPTION).filter(shown).filter((el) => optionText(el));

  const listsOf = (el) => {
    const root = el.getRootNode();
    return [el.getAttribute('aria-controls'), el.getAttribute('aria-owns')].filter(Boolean).join(' ').split(/\s+/).filter(Boolean)
      .map((id) => (root.getElementById ? root.getElementById(id) : document.getElementById(id))).filter(Boolean);
  };

  // The options that belong to this control: its own listbox, else options that appeared or changed after typing,
  // else options next to it. Global catalogs that stayed the same are never used.
  const optionsFor = (el, before) => {
    const lists = listsOf(el);
    if (lists.length) return lists.flatMap((list) => I.allElements(list, OPTION).filter(shown).filter((item) => optionText(item)));
    const now = visibleOptions();
    const fresh = now.filter((item) => !before.has(item) || before.get(item) !== optionText(item));
    if (fresh.length) return fresh;
    // A static list right next to the control: only inside the control's own small wrapper, never a section,
    // a form or a page-wide popup layer (other catalogs live there).
    let node = el.parentElement;
    for (let depth = 0; depth < 3 && node && !node.matches('section, form, fieldset, body, main, [role="dialog"]'); depth += 1, node = node.parentElement) {
      if (Array.from(node.querySelectorAll('input, select, textarea')).some((item) => item !== el && !item.closest(OPTION))) break;
      const near = now.filter((item) => node.contains(item));
      if (near.length) return near;
    }
    return [];
  };
  const snapshot = () => new Map(visibleOptions().map((item) => [item, optionText(item)]));

  // Strong matches only: equal, or the option starts with the value ("Python (Programming Language)").
  const bestMatch = (options, candidates) => {
    const wanted = candidates.map(words).filter(Boolean);
    let best = null; let score = 0;
    for (const option of options) {
      const text = words(optionText(option));
      for (const want of wanted) {
        let s = 0;
        if (text === want) s = 3;
        else if (want.length >= 3 && (text.startsWith(`${want} `) || text.startsWith(`${want},`) || text.startsWith(`${want} (`) || text.startsWith(`${want} -`))) s = 2;
        if (s > score) { best = option; score = s; }
      }
    }
    return best;
  };

  const press = (el, key) => {
    for (const type of ['keydown', 'keyup']) el.dispatchEvent(new KeyboardEvent(type, { key, bubbles: true, composed: true }));
  };
  const typeInto = (el, text) => {
    el.focus({ preventScroll: true });
    el.dispatchEvent(new FocusEvent('focus', { bubbles: false }));
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(el, text);
    I.fire(el, ['input']);
    el.dispatchEvent(new KeyboardEvent('keyup', { key: text.slice(-1) || 'a', bubbles: true, composed: true }));
  };
  const clearInput = (el) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(el, '');
    I.fire(el, ['input', 'change']);
    press(el, 'Escape');
  };
  const choose = (option) => {
    const box = option.matches('input') ? option : option.querySelector('input[type="checkbox"], input[type="radio"]');
    if (box) { if (!box.checked) box.click(); return; }
    for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
      const Event = type.startsWith('pointer') && window.PointerEvent ? PointerEvent : MouseEvent;
      option.dispatchEvent(new Event(type, { bubbles: true, composed: true, cancelable: true }));
    }
    option.click();
  };

  // Options of a re-rendering list: wait until they appear and stay the same for one more look.
  const waitOptions = async (el, before, limit = 700) => {
    let options = []; let last = '';
    for (let waited = 0; waited < limit + 600; waited += 80) {
      await sleep(80);
      options = optionsFor(el, before);
      const key = options.map(optionText).join('|');
      if (options.length && key === last) break;
      if (!options.length && waited >= limit) break; // nothing opened
      last = key;
    }
    return options;
  };

  // Consent, data retention, marketing, gender, diversity, disability: never chosen here (Real Use Fixes 2).
  const refused = (el) => (I.sensitiveChoice && I.sensitiveChoice(el) ? { status: 'yours', value: '' } : null);

  // A search dropdown: type each candidate until an option matches, then click it and check the result.
  const pick = async (el, candidates, check = null) => {
    if (refused(el)) return refused(el);
    const tried = [];
    let opened = false;
    for (const candidate of [...new Set(candidates.filter(Boolean))].slice(0, 3)) {
      const before = snapshot();
      typeInto(el, candidate);
      let options = await waitOptions(el, before);
      if (!options.length && !opened && !tried.length && /prompt|search|combobox/i.test(`${el.getAttribute('role')} ${el.getAttribute('data-automation-id')}`)) {
        press(el, 'Enter'); // Workday prompts search on Enter (a synthetic key never submits a form)
        options = await waitOptions(el, before);
      }
      opened = opened || options.length > 0 || listsOf(el).length > 0;
      tried.push(candidate);
      if (!opened) break; // the box has no list at all: typing more terms will not help
      const option = bestMatch(options, [candidate, ...candidates]);
      if (!option) continue;
      const text = optionText(option);
      choose(option);
      for (let waited = 0; waited < 900; waited += 60) {
        await sleep(60);
        if (check ? check(text) : words(el.value) === words(text) || words(chosenNear(el)) === words(text)
          || (el.isConnected && words(el.value).startsWith(words(candidate)) && !shown(option))) {
          return { status: 'filled', value: text };
        }
      }
      return { status: 'reverted', value: `${text} (the page did not keep it)` };
    }
    if (el.isConnected && el.value) clearInput(el);
    return { status: 'no_match', value: tried.join(' / ') };
  };

  // A search dropdown whose option is chosen by a rule, not by its text ("How did you hear about us?", Real Use Fixes
  // 2): each typed text filters the list ('' opens the whole list); chooseIndex picks among the option texts or -1.
  const pickBy = async (el, typedList, chooseIndex) => {
    if (refused(el)) return refused(el);
    for (const typed of typedList.slice(0, 4)) {
      const before = snapshot();
      if (typed) typeInto(el, typed);
      else {
        if (el.value) clearInput(el);
        el.focus({ preventScroll: true });
        el.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, composed: true }));
      }
      const options = await waitOptions(el, before);
      if (!options.length) continue;
      const index = chooseIndex(options.map(optionText));
      if (index < 0) continue;
      const text = optionText(options[index]);
      choose(options[index]);
      for (let waited = 0; waited < 900; waited += 60) {
        await sleep(60);
        if (words(el.value) === words(text) || words(chosenNear(el)) === words(text)) return { status: 'filled', value: text };
      }
      return { status: 'reverted', value: `${text} (the page did not keep it)` };
    }
    if (el.isConnected && el.value) clearInput(el);
    press(el, 'Escape');
    return { status: 'no_match', value: '' };
  };

  // A button that opens a listbox ("Select One" with role=option entries).
  const openAndPick = async (button, chooseIndex) => {
    if (refused(button)) return refused(button);
    const label = words(`${clean(button.textContent)} ${button.getAttribute('aria-label') || ''}`);
    if (NEVER.test(label) || (button.tagName === 'BUTTON' && button.type !== 'button' && button.closest('form'))) return { status: 'manual', value: '' };
    const before = snapshot();
    button.click();
    const options = await waitOptions(button, before, 800);
    if (!options.length) { press(button, 'Escape'); return { status: 'manual', value: 'no options opened' }; }
    const index = chooseIndex(options.map(optionText));
    if (index < 0) { press(button, 'Escape'); if (shown(options[0])) button.click(); return { status: 'no_match', value: '' }; }
    const text = optionText(options[index]);
    choose(options[index]);
    for (let waited = 0; waited < 800; waited += 100) {
      await sleep(100);
      if (words(button.textContent).includes(words(text)) || words(button.getAttribute('aria-label') || '').includes(words(text))) return { status: 'filled', value: text };
    }
    return { status: 'reverted', value: `${text} (the page did not keep it)` };
  };

  // A multi-select (Workday skills, Greenhouse languages): one value after another; each must show up as a chip. A value
  // may be a list of names of the same thing (["German", "Deutsch"]): the first is reported.
  const multi = async (el, values, scope) => {
    if (refused(el)) return { added: [], missing: values.map((item) => (Array.isArray(item) ? item[0] : item)) };
    const area = scope || el.closest('section, fieldset, [role="group"]') || el.parentElement;
    const chipText = () => words(Array.from(area.querySelectorAll('*')).filter((node) => !node.children.length || node.matches('[data-automation-id*="selected" i], [class*="chip" i], [class*="tag" i]'))
      .filter((node) => !node.closest(OPTION) && !node.closest('[role="listbox"]')).map((node) => node.textContent).join(' | '));
    const added = []; const missing = [];
    let input = el;
    const chipped = (name) => new RegExp(`(?:^|[ |])${words(name).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?:$|[ |(])`).test(chipText());
    for (const item of values.slice(0, 15)) {
      const names = Array.isArray(item) ? item : [item];
      const value = names[0];
      if (names.some(chipped)) { added.push(value); continue; }
      if (!input.isConnected) input = area.querySelector('input[role="combobox"], input[type="text"], input:not([type])') || input;
      const result = await pick(input, names, (text) => chipText().includes(words(text)));
      (result.status === 'filled' ? added : missing).push(value);
      if (missing.length >= 6 && !added.length) break; // the catalog knows none of the skills
      if (!input.isConnected) input = area.querySelector('input[role="combobox"], input[type="text"], input:not([type])') || input;
    }
    return { added, missing };
  };

  // Calendar launcher next to a date input that refuses typed text: year button, then month button.
  const MONTHS = [['january', 'januar', 'jan'], ['february', 'februar', 'feb'], ['march', 'maerz', 'mar', 'mrz'], ['april', 'apr'],
    ['may', 'mai'], ['june', 'juni', 'jun'], ['july', 'juli', 'jul'], ['august', 'aug'], ['september', 'sep', 'sept'],
    ['october', 'oktober', 'oct', 'okt'], ['november', 'nov'], ['december', 'dezember', 'dec', 'dez']];
  const calendar = async (el, month, year) => {
    let launcher = null;
    let node = el.parentElement;
    for (let depth = 0; depth < 3 && node && !launcher; depth += 1, node = node.parentElement) {
      launcher = Array.from(node.querySelectorAll('button, [role="button"]')).find((item) => shown(item)
        && /calendar|kalender|date ?picker|datum|choose date|📅/i.test(`${item.getAttribute('aria-label') || ''} ${item.getAttribute('title') || ''} ${item.textContent}`)
        && !(item.tagName === 'BUTTON' && item.type !== 'button' && item.closest('form')));
    }
    if (!launcher) return { status: 'manual', value: 'no calendar found' };
    const known = new Set(I.allElements(document, 'button, [role="button"], [role="gridcell"]'));
    launcher.click();
    let fresh = [];
    for (let waited = 0; waited < 900 && !fresh.length; waited += 100) {
      await sleep(100);
      fresh = I.allElements(document, 'button, [role="button"], [role="gridcell"]').filter((item) => !known.has(item) && shown(item));
    }
    const yearButton = fresh.find((item) => clean(item.textContent) === String(year));
    const names = MONTHS[month - 1];
    const monthButton = () => I.allElements(document, 'button, [role="button"], [role="gridcell"]').filter(shown)
      .find((item) => !known.has(item) && (names.includes(words(item.textContent)) || clean(item.textContent) === String(month).padStart(2, '0')));
    if (!yearButton || !monthButton()) { press(launcher, 'Escape'); return { status: 'manual', value: `${String(month).padStart(2, '0')}/${year}: the calendar does not offer it` }; }
    yearButton.click();
    await sleep(80);
    monthButton() && monthButton().click();
    const wanted = `${String(month).padStart(2, '0')}/${year}`;
    for (let waited = 0; waited < 600; waited += 100) {
      await sleep(100);
      if (clean(el.value).replace(/\s/g, '') === wanted || clean(el.value).includes(String(year))) return { status: 'filled', value: clean(el.value) };
    }
    return { status: 'reverted', value: `${wanted} (the page did not keep it)` };
  };

  // Upload with a check: the file name must appear on the page, or a visible native input must hold the file.
  // scope: the part of the page the input was in, for pages that swap the input for the stored file (join.com).
  const nameShown = (el, names, scope) => {
    const seen = (node) => {
      const text = (node.textContent || '').toLowerCase();
      return names.some((name) => text.includes(name.toLowerCase()) || text.includes(name.replace(/\.[a-z0-9]+$/i, '').toLowerCase()));
    };
    let node = el.isConnected ? el.parentElement : null;
    for (let depth = 0; depth < 6 && node; depth += 1, node = node.parentElement) {
      if (seen(node)) return true;
      if (node.matches('section, form, fieldset, [role="dialog"]')) break;
    }
    return Boolean(!el.isConnected && scope && scope.isConnected && seen(scope));
  };
  const dropZoneOf = (el) => el.closest('[class*="drop" i], [data-automation-id*="drop" i], [data-testid*="drop" i], [id*="drop" i]');
  const attach = async (id, files) => {
    const el = I.registry.get(id) || document.querySelector(`[data-jf-id="${id}"]`);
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
    const scope = el.closest('section, form, fieldset, [role="dialog"], main') || el.parentElement;
    el.files = transfer.files;
    el.dataset.jfManaged = '1';
    el.dataset.jfFiles = names.join('|');
    I.fire(el, ['input', 'change']);
    await sleep(250);
    if (nameShown(el, names, scope)) { if (el.isConnected) I.mark(el.offsetParent ? el : (el.closest('label, div') || el), true); return 'filled'; }
    const zone = dropZoneOf(el);
    if (zone) {
      for (const type of ['dragenter', 'dragover', 'drop']) {
        try { zone.dispatchEvent(new DragEvent(type, { bubbles: true, composed: true, cancelable: true, dataTransfer: transfer })); } catch (error) { /* old engines */ }
      }
      await sleep(300);
      if (nameShown(el, names)) { I.mark(zone, true); return 'filled'; }
    }
    // A visible native file input shows the chosen file itself.
    const visibleNative = shown(el) && el.files && el.files.length && Number(getComputedStyle(el).opacity) > 0.1;
    I.mark(el.offsetParent ? el : (el.closest('label, div') || el), Boolean(visibleNative));
    return visibleNative ? 'filled' : 'unconfirmed';
  };

  window.__jfControls = { version: 1, pick, pickBy, openAndPick, multi, calendar, attach, bestMatch, words };
})();
