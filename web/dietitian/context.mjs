// Pure projections. Never pass the raw bundle, settings, images or credentials to a provider.
export const goals = {
  fat_loss: ['Lose fat', 'Keep regular meals. Pair protein with fibre to help you feel satisfied.'],
  maintenance: ['Maintain weight', 'Keep portions consistent and let hunger guide small changes.'],
  performance: ['Improve performance', 'Include carbohydrates before training and protein afterwards for recovery.'],
  muscle_gain: ['Build muscle', 'Spread protein across meals to support muscle recovery.'],
  recomposition: ['Build muscle and lose fat', 'Keep protein in each meal and fuel strength sessions with carbohydrates.'],
  health: ['Eat healthier', 'Aim for half a plate of fruit and vegetables for variety and fibre.']
};
export const restriction = /allerg|avoid|intoleran|vegan|vegetarian|halal|kosher|gluten|coeliac|celiac|can[’']?t (?:eat|have)|cannot (?:eat|have)|without|don[’']?t eat|free of|\w+[- ]free\b|no (?:soy|dairy|meat|egg|nuts|tofu|rice)/i;
const list = v => Array.isArray(v) ? v : [];
export const privateText = /api.?key|password|token|secret|bearer\s+|sk-[\w-]{10,}|AIza[\w-]{25,}|[a-z\d_-]{36,}|@|\d{7,}/i;
const clean = v => typeof v === 'string' && !privateText.test(v) ? v.trim().slice(0, 240) || null : null;
const number = v => (typeof v === 'number' || (typeof v === 'string' && v.trim())) &&
  Number.isFinite(+v) && +v >= 0 ? +v : null;
const positive = v => number(v) || null;
export function readProfile(raw) {
  let p;
  try { p = JSON.parse(raw); } catch { return null; }
  if (p?.version !== 1 || typeof p.goal !== 'string' || !Object.hasOwn(goals, p.goal)) return null;
  const out = {goal:p.goal, days:list(p.days).filter(d => typeof d === 'string' && /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$/.test(d))};
  for (const k of ['name','places','diet','allergies','preferences','cooking','experience','equipment','activities'])
    out[k] = clean(p[k]);
  for (const k of ['breakfast','lunch','dinner'])
    out[k] = /^([01]\d|2[0-3]):[0-5]\d$/.test(p[k]) ? p[k] : null;
  for (const k of ['age','weight_kg','height_cm','minutes']) out[k] = positive(p[k]);
  for (const k of ['weekly_sgd','meal_sgd']) out[k] = number(p[k]);
  return out;
}

export function buildContext({profile, bundle, day, time, history=[], memory=[], targets, future={}}) {
  const p = readProfile(profile);
  const s = bundle?.settings || {};
  const dated = rows => list(rows).filter(x => /^\d{4}-\d\d-\d\d$/.test(x?.day) && x.day <= day)
    .sort((a,b) => a.day.localeCompare(b.day));
  const weights = dated(bundle?.weighins).filter(x => positive(x.kg)).slice(-28)
    .map(x => ({day:x.day, kg:+x.kg}));
  const body = {
    age:p?.age ?? positive(s.age), height_cm:p?.height_cm ?? positive(s.height_cm),
    weight_kg:weights.at(-1)?.kg ?? p?.weight_kg ?? positive(s.weight_kg)
  };
  const training = dated(bundle?.activities).slice(-14).map(x =>
    ({day:x.day, type:clean(x.type), minutes:positive(x.minutes),
      ...(positive(x.sets) && positive(x.reps) ? {sets:positive(x.sets),reps:positive(x.reps),kg:positive(x.kg)} : {})}));
  const activity = dated(bundle?.fitbit).slice(-14).map(x =>
    ({day:x.day, steps:number(x.steps), active_kcal:number(x.active_kcal)}));
  const fields = ['kcal','protein','carbs','fat','fibre','kcal_low','kcal_high'];
  const meals = dated(bundle?.meals).filter(m => !list(m.tags).includes('not-food'))
    .sort((a,b) => a.day.localeCompare(b.day) || String(a.eaten_at).localeCompare(String(b.eaten_at)))
    .map(m => {
      const counted = ['done','needs_info'].includes(m.status) && number(m.kcal) != null;
      return {day:m.day, eaten_at:clean(m.eaten_at), slot:clean(m.slot), title:clean(m.title), status:clean(m.status), counted,
        tags:list(m.tags).map(clean).filter(Boolean).slice(0,8),
        ...Object.fromEntries(fields.map(k => [k,counted ? number(m[k]) : null]))};
    });
  const today = meals.filter(m => m.day === day);
  const counted = today.filter(m => m.counted);
  const intake = {entries:today.length, logged:counted.length, pending:today.filter(m => m.status === 'pending').length,
    uncertain:today.some(m => !m.counted || m.status === 'needs_info')};
  for (const k of fields) {
    intake[k] = counted.length && counted.every(m => m[k] != null)
      ? Math.round(counted.reduce((total,m) => total + m[k], 0)) : null;
  }
  const daily = {
    kcal:positive(targets ? targets.kcal : s.kcal_target),
    protein:positive(targets ? targets.protein : s.protein_target_g),
    source:targets ? 'consultation' : 'log'
  };
  // Unknown totals stay unknown. Never treat a partial log as a complete day.
  const gap = key => daily[key] && intake[key]!=null && !intake.uncertain ? Math.max(0,daily[key]-intake[key]) : null;
  const remaining = {kcal:gap('kcal'),protein:gap('protein')};
  return {day,time,profile:p,body,weights,activity,training,meals:meals.slice(-40),intake,targets:daily,remaining,
    memory:list(memory).map(clean).filter(Boolean).slice(-12),
    // Keep explicit restrictions available even after the last dozen chat turns.
    restrictions:list(history).filter(x=>x?.role==='user' && clean(x.text) && restriction.test(x.text))
      .map(x=>x.text.slice(0,600)),
    history:list(history).filter(x => ['user','assistant'].includes(x?.role) && clean(x.text))
      .slice(-12).map(x => ({role:x.role,text:x.text.slice(0,800), ...(x.action ? {proposal:x.action.type,state:x.done ? clean(x.status) : 'unconfirmed'} : {})})),
    future:Object.fromEntries(['mealPlans','workouts','inventory','events'].map(k => [k,list(future?.[k]).map(clean).filter(Boolean).slice(0,20)]))};
}

// National Academies 2023, DRI for Energy, Table 5-16. Age in years, cm, kg.
const equations = {
  M:[[753.07,-10.83,6.50,14.10],[581.47,-10.83,8.30,14.94],[1004.82,-10.83,6.52,15.91],[-517.88,-10.83,15.61,19.11]],
  F:[[584.90,-7.01,5.72,11.71],[575.77,-7.01,6.60,12.14],[710.25,-7.01,6.54,12.34],[511.83,-7.01,9.07,12.56]]
};
export const clinical = /pregnan|breastfeed|lactat|kidney|renal|dialysis|eating disorder|anorexi|bulimi|diabet|medical diet|protein restrict|low.protein/i;
export function estimate({body,profile,memory}, {sex,activity,athlete,eligible}) {
  const {age,height_cm:h,weight_kg:w} = body;
  if (eligible !== true || !['M','F'].includes(sex) || ![0,1,2,3].includes(activity) ||
      !Number.isInteger(age) || age < 19 || age > 100 || h < 120 || h > 240 || w < 35 || w > 250 ||
      w/(h/100)**2 < 18.5 || clinical.test([profile?.diet,profile?.preferences,...memory].join(' '))) return null;
  const [base,a,b,c] = equations[sex][activity];
  const kcal = Math.round((base+a*age+b*h+c*w)/10)*10;
  const factor = athlete ? 1.2 : 0.8;
  if (kcal < 1500 || kcal > 5000) return null;
  return {kcal, protein:Math.round(w*factor), formula:
    `${base} − ${-a} × ${age} + ${b} × ${h} + ${c} × ${w} ≈ ${kcal} kcal/day for maintenance. Protein ≈ ${w} kg × ${factor} g/kg (${athlete ? 'lower end for athletes' : 'adult RDA'}).`};
}

export function consultation(ctx) {
  const p = ctx.profile || {};
  const [goal, focus] = goals[p.goal] || ['Choose your goal', 'Start with a regular meal routine to make eating well easier.'];
  const times = ['breakfast','lunch','dinner'].filter(k => p[k]).map(k => k+' '+p[k]);
  const summary = [goal,p.places,...times,p.weekly_sgd != null && 'S$'+p.weekly_sgd+'/week',
    p.meal_sgd != null && 'S$'+p.meal_sgd+'/meal',p.days?.length && 'Available '+p.days.join(', '),
    p.activities,...ctx.memory,p.diet,p.allergies && 'Allergies: '+p.allergies,p.preferences].filter(Boolean).join(' · ');
  const missing = Object.keys(ctx.body).filter(k => !ctx.body[k]).map(k => k.split('_')[0]);
  return {summary, priorities:[focus,
    p.allergies && !/^(none|no|nil|no allergies)$/i.test(p.allergies) || p.diet ? 'Check ingredients and shared equipment before ordering to respect your food requirements.'
      : 'Pair whole grains with a protein you enjoy for a more filling meal.',
    p.meal_sgd != null ? (p.meal_sgd === 0 ? 'Start with food on hand to avoid extra spending.' :
      'Check the base price and sides before ordering to stay within S$'+p.meal_sgd+'.')
      : times.length ? 'Plan around '+times[0]+' so a busy day doesn’t push your meal aside.'
      : 'Keep a familiar snack handy for days when meals run late.'],
    questions:[!p.goal && 'What would you like to work towards?', !p.allergies && 'Any allergies I should know about?',
      missing.length && 'Can you add your '+missing.join(', ')+' for a daily estimate?'].filter(Boolean)};
}
