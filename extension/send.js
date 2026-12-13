// The daily run's send (Track B, Farzad's decision 2026-12-12): the only place where the extension presses a
// button. background.js calls sendForm() for one package after the person's yes for it, relayed by the jobfilter
// window. It presses the form's own send button once, only when nothing is left for her (no unticked box, no
// CAPTCHA, no login, no empty required field), and reports what the page then shows. It never ticks, types or solves.
// ---- Send after the person's yes (daily run) --------------------------------------------------------------
// Runs in each frame: the form with the most filled fields, whether anything is left for the person, and its own
// send button. Nothing is ticked, typed or solved here.
function jfSendProbe(press) {
  const visible = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const label = (el) => ((el.labels && el.labels[0] && el.labels[0].innerText) || el.getAttribute('aria-label') || el.closest('label')?.innerText || el.parentElement?.innerText || '').slice(0, 200);
  const forms = Array.from(document.forms);
  const score = (form) => Array.from(form.elements).filter((el) => (el.value && el.type !== 'hidden' && el.type !== 'submit' && el.type !== 'button') || (el.type === 'file' && el.files && el.files.length)).length;
  const form = forms.sort((a, b) => score(b) - score(a))[0];
  if (!form || !score(form)) return { score: 0 };
  const left = [];
  if (document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile')) left.push('CAPTCHA');
  for (const el of form.elements) {
    if (!visible(el) && el.type !== 'file') continue;
    if (el.type === 'password') left.push('login');
    else if (el.type === 'checkbox' && !el.checked && (el.required || /datenschutz|einwillig|zustimm|consent|privacy|agb|terms|akzeptier|bestaetig|best\u00e4tig/i.test(label(el)))) left.push('a box to tick: ' + label(el).trim().slice(0, 80));
    else if (el.required && el.type !== 'checkbox' && el.type !== 'radio' && ((el.type === 'file' && !(el.files && el.files.length)) || (el.type !== 'file' && !String(el.value || '').trim()))) left.push('empty required field: ' + label(el).trim().slice(0, 80));
  }
  const buttons = Array.from(form.querySelectorAll('button, input[type="submit"]')).filter((el) => visible(el)
    && (el.type === 'submit' || (el.tagName === 'BUTTON' && !el.getAttribute('type'))));
  const named = buttons.filter((el) => /absenden|abschicken|senden|bewerbung|bewerben|submit|send|apply/i.test(el.innerText || el.value || ''));
  const button = (named.length ? named : buttons).slice(-1)[0];
  if (!button) left.push('no send button found');
  if (press && !left.length) button.click();
  return { score: score(form), left, button: button ? String(button.innerText || button.value || '').trim().slice(0, 60) : '' };
}

const CONFIRMED = /vielen dank f(?:ü|ue)r (?:ihre|deine) bewerbung|(?:ihre|deine) bewerbung (?:ist |wurde )?(?:erfolgreich )?(?:eingegangen|versendet|versandt|(?:ü|ue)bermittelt|abgeschickt|gesendet)|bewerbung erfolgreich|wir haben (?:ihre|deine) bewerbung erhalten|thank you for (?:your application|applying)|(?:your )?application (?:has been |was )?(?:successfully )?(?:submitted|received|sent)/i;

async function sendForm(tabId) {
  let probes = [];
  try {
    probes = await JFCore.inPage({ tabId, allFrames: true }, jfSendProbe, [false]);
  } catch (error) { return { ok: false, reason: 'the form page could not be read: ' + String(error.message || error).slice(0, 120) }; }
  const best = probes.filter((item) => item && item.result && item.result.score).sort((a, b) => b.result.score - a.result.score)[0];
  if (!best) return { ok: false, reason: 'no filled form on the page' };
  if (best.result.left.length) return { ok: false, reason: 'left for you: ' + best.result.left.join('; ') };
  try {
    await JFCore.inPage({ tabId, frameIds: [best.frameId] }, jfSendProbe, [true]);
  } catch (error) { /* the page may navigate away while the click is handled */ }
  for (let i = 0; i < 30; i += 1) {
    await sleep(1000);
    try {
      const texts = await JFCore.inPage({ tabId, allFrames: true }, () => (document.body ? document.body.innerText : '').slice(0, 20000), []);
      for (const item of texts) {
        const match = CONFIRMED.exec(String(item && item.result || ''));
        if (match) return { ok: true, confirmation: match[0], button: best.result.button };
      }
    } catch (error) { /* navigating */ }
  }
  return { ok: false, reason: `pressed "${best.result.button}", but the page showed no confirmation within 30 s` };
}
