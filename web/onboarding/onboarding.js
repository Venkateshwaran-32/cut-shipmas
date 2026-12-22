'use strict';

const storageKey = 'cut.profile.v1';
const form = document.querySelector('#profile');
const fields = form.elements;
const panels = [...form.querySelectorAll('section')];
const next = document.querySelector('#next');
const back = document.querySelector('#back');
const error = document.querySelector('#error');
const notice = document.querySelector('.notice');
const steps = [
  ['Goal', 'What’s your main goal?', 'Pick one focus for your meals and workouts. You can change it anytime.'],
  ['About you', 'What’s your routine?', 'Share the basics and when you like to eat. All details here are optional.'],
  ['Food', 'What’s on the menu?', 'Set a food budget and share what works for you. Leave anything undecided blank.'],
  ['Training', 'How do you train?', 'Pick the days that usually work, even if you won’t train on all of them. You can skip this step.'],
  ['Review', 'Look good?', 'Check your details before saving your profile on this device.']
];

const goals = [
  ['fat_loss', 'Lose fat', 'Keep strength while losing weight', '#ffe2d7', 'M3 5l7 7 4-4 7 9m-7 0h7v-7'],
  ['muscle_gain', 'Build muscle', 'Focus on strength and muscle growth', '#e0efb4', 'M6 5v14m-3-11v8m15-11v14m3-11v8M6 12h12'],
  ['maintenance', 'Maintain weight', 'Keep your current weight steady', '#dcf0ec', 'M4 9h16M4 15h16'],
  ['recomposition', 'Change body composition', 'Build muscle and reduce body fat', '#ede6fc', 'M4 10a8 8 0 0 1 14-3l2 3m0-6v6h-6M20 14a8 8 0 0 1-14 3l-2-3m0 6v-6h6'],
  ['performance', 'Improve performance', 'Fuel training and recovery', '#fff0c5', 'M14 2L4 14h7l-1 8 10-13h-7z'],
  ['health', 'Eat healthier', 'Build everyday habits that last', '#f9dedf', 'M12 21 4 13C-3 5 7 0 12 7c5-7 15-2 8 6z']
];
const days = ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'];
let step = 0;
let saved = false;

for (const [value, title, description, tint, path] of goals) {
  const label = document.createElement('label');
  label.className = 'choice';
  // Only the fixed artwork and copy above are inserted as markup.
  label.innerHTML = '<input required type="radio" name="goal" value="' + value + '">' +
    '<svg aria-hidden="true" viewBox="0 0 24 24" style="background:' + tint + '"><path d="' + path + '"/></svg>' +
    '<span><b>' + title + '</b><small>' + description + '</small></span>';
  document.querySelector('#goals').append(label);
}
for (const day of days) {
  const label = document.createElement('label');
  label.innerHTML = '<input type="checkbox" name="days" value="' + day + '"><span>' + day + '</span>';
  document.querySelector('#days').append(label);
}

function readProfile() {
  const data = new FormData(form);
  const profile = {version: 1};
  for (const input of form.querySelectorAll('[name]')) {
    const key = input.name;
    if (key === 'days') profile.days = data.getAll(key);
    else if (!input.disabled) {
      const value = data.get(key)?.trim();
      profile[key] = !value ? null : input.type === 'number' ? Number(value) : value;
    } else profile[key] = null;
  }
  return profile;
}

function toggleTraining() {
  const group = document.querySelector('#training');
  group.hidden = fields.experience.value === 'none';
  group.querySelectorAll('input').forEach(input => input.disabled = group.hidden);
}
fields.experience.addEventListener('change', toggleTraining);

// Only the editable dietary guidance belongs in the v1 profile.
const diet = fields.diet;
const dietStatus = document.querySelector('#diet-status');
const shortcuts = document.querySelectorAll('#health-options button');

function syncDiet() {
  const lines = diet.value.split('\n');
  for (const button of shortcuts) {
    button.setAttribute('aria-pressed', String(lines.includes(button.querySelector('span').textContent)));
  }
  dietStatus.textContent = '';
}

for (const button of shortcuts) {
  const suggestion = button.querySelector('span').textContent;
  button.addEventListener('click', () => {
    const lines = diet.value.split('\n');
    if (lines.includes(suggestion)) {
      lines.splice(lines.indexOf(suggestion), 1);
    } else {
      if (lines.at(-1) === '') lines.pop();
      lines.push(suggestion);
    }
    const value = lines.join('\n');
    if (value.length > diet.maxLength) {
      dietStatus.textContent = 'Couldn’t add that preference. Shorten your dietary requirements and try again.';
      return;
    }
    diet.value = value;
    syncDiet();
  });
}
diet.addEventListener('input', syncDiet);

function review() {
  const p = readProfile();
  const suffix = (value, unit) => value == null ? '' : value + unit;
  const label = field => field.value ? field.selectedOptions[0].textContent : '';
  const parts = [
    [goals.find(g => g[0] === p.goal)?.[1]],
    [p.name, suffix(p.age, ' years'), suffix(p.height_cm, ' cm'), suffix(p.weight_kg, ' kg'),
     p.breakfast && 'Breakfast ' + p.breakfast, p.lunch && 'Lunch ' + p.lunch,
     p.dinner && 'Dinner ' + p.dinner, p.places],
    [p.weekly_sgd != null && 'S$' + p.weekly_sgd + ' weekly', p.meal_sgd != null && 'S$' + p.meal_sgd + ' per meal out',
     p.diet && 'Diet — ' + p.diet, p.allergies && 'Allergies — ' + p.allergies, p.preferences, label(fields.cooking)],
    [label(fields.experience), p.days.join(', '), suffix(p.minutes, ' min'), p.equipment, p.activities]
  ];
  const summary = document.querySelector('#summary');
  summary.replaceChildren();
  parts.forEach((part, i) => {
    const heading = document.createElement('strong');
    heading.textContent = steps[i][0];
    const description = document.createElement('p');
    description.textContent = part.filter(Boolean).join(' · ') || 'Skipped';
    summary.append(heading, description);
  });
}

function show(index, focus = true) {
  step = index;
  panels.forEach((panel, i) => panel.hidden = i !== step);
  const [name, title, hint] = steps[step];
  const heading = document.querySelector('h1');
  heading.textContent = saved ? 'You’re all set.' : title;
  document.querySelector('#hint').textContent = saved ? 'Your profile is saved in this browser. You can update it anytime.' : hint;
  document.querySelector('#stage').textContent = saved ? 'Profile saved' : name + ' · ' + (step + 1) + ' of ' + steps.length;
  document.querySelector('#segments').replaceChildren(...steps.map((_, i) => {
    const bar = document.createElement('span');
    if (i <= step) bar.className = 'filled';
    return bar;
  }));
  const last = step === panels.length - 1;
  error.hidden = true;
  notice.hidden = !last;
  notice.textContent = saved ? 'Only on this browser. No account sync.' :
    'Anyone using this browser profile can see these details. Save only on your own device.';
  back.hidden = !step;
  back.textContent = saved ? 'Delete' : 'Back';
  next.querySelector('span').textContent = saved ? 'Edit profile' : last ? 'Save profile' : step === 3 ? 'Review profile' : 'Continue';
  document.querySelector('#consult')?.remove();
  document.querySelector('#try-demo')?.remove();
  if (step === 0 && location.pathname.includes('/onboarding/')) {
    const demo = document.createElement('a');
    demo.id = 'try-demo';
    demo.href = '../dietitian/demo.html';
    demo.textContent = 'Skip setup and try a demo profile →';
    form.prepend(demo);
  }
  if (last) review();
  if (saved && (location.pathname.includes('/onboarding/') || location.href === 'about:srcdoc')) {
    const link = document.createElement('a');
    link.id = 'consult';
    link.href = '/?consult#ask';
    link.textContent = 'Meet your dietitian →';
    link.style.cssText = 'display:block;text-align:center;background:var(--lime);color:var(--ink);border-radius:40px;padding:15px;font-weight:800;text-decoration:none;margin-top:18px';
    form.append(link);
  }
  if (focus) {
    heading.focus({preventScroll: true});
    window.scrollTo(0, 0);
  }
}

back.addEventListener('click', () => {
  if (!saved) return show(step - 1);
  if (!confirm('Delete your saved Cut profile from this browser?')) return;
  try {
    localStorage.removeItem(storageKey);
  } catch {
    error.hidden = false;
    error.textContent = 'Could not remove the profile. Check your browser storage settings.';
    return;
  }
  form.reset();
  document.querySelector('#health').open = false;
  syncDiet();
  toggleTraining();
  saved = false;
  show(0);
});

form.addEventListener('submit', event => {
  event.preventDefault();
  if (saved) {
    saved = false;
    return show(0);
  }
  for (const input of panels[step].querySelectorAll('input,select')) {
    if (!input.reportValidity()) return;
  }
  if (step < panels.length - 1) return show(step + 1);
  try {
    localStorage.setItem(storageKey, JSON.stringify(readProfile()));
  } catch {
    error.hidden = false;
    error.textContent = 'Could not save. Allow browser storage and try again.';
    return;
  }
  saved = true;
  show(step);
  document.querySelector('#consult')?.click();
});

try {
  const profile = JSON.parse(localStorage.getItem(storageKey));
  if (profile?.version === 1 && goals.some(g => g[0] === profile.goal)) {
    for (const input of form.querySelectorAll('[name]')) {
      if (input.name === 'days') input.checked = Array.isArray(profile.days) && profile.days.includes(input.value);
      else if (input.name === 'goal') input.checked = input.value === profile.goal;
      else input.value = profile[input.name] ?? '';
    }
    toggleTraining();
    saved = true;
  }
} catch { /* A missing or unreadable profile starts a fresh form. */ }
syncDiet();
show(saved ? panels.length - 1 : 0, false);
