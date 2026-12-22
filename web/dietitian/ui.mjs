import {buildContext, consultation, estimate, privateText} from './context.mjs';
import {advice, prompts, answer, compare, actionNames, canRemember} from './coach.mjs';

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [key,value] of Object.entries(attrs || {})) {
    if (key === 'click') node.addEventListener('click',value);
    else node.setAttribute(key,value);
  }
  for (const child of children.flat()) if (child) node.append(child);
  return node;
}
const div = (cls,...kids) => el('div',{class:cls},...kids);
const button = (label,click,cls='ask-btn') => el('button',{type:'button',class:cls,click},label);
const para = text => el('p',null,text);
const paths = {
  up:'M12 20V4m-7 7 7-7 7 7', arrow:'M4 12h16m-7-7 7 7-7 7',
  go:'M5 19 19 5M6 5h13v13', close:'M6 6l12 12M6 18 18 6',
  memory:'M6 4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17l-6-4-6 4z',
  bowl:'M2 11h20q-1 8-10 8t-10-8ZM8 21h8M6 10q0-5 5-4l9-4M9 10q0-3 4-2l8-3',
  cup:'M5 7h14l-2 14H7L5 7ZM4 7h16M12 7l2-5h4M7 12h10M10 16h.2M14 18h.2',
  party:'M3 21 8 7l9 9-14 5ZM7 12l5 5m0-12 1-3m3 6 5-4m-3 8 4-1M5 3h.1M21 18h.1',
  spark:'M10 2q0 9 8 10-8 1-8 10 0-9-8-10 8-1 8-10ZM19 2v6m-3-3h6'
};
function icon(key) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  const p = document.createElementNS(svg.namespaceURI,'path');
  p.setAttribute('d',paths[key]);
  svg.append(p);
  return svg;
}
function tool(key,label,click) {
  const b = button(icon(key),click,'ask-icon');
  b.setAttribute('aria-label',label);
  b.title = label;
  return b;
}
const mascotUrl = new URL('../onboarding/tomato.svg',import.meta.url).href;
const mascot = () => el('img',{src:mascotUrl,alt:'',width:142,height:110});
const storageKey = 'cut.dietitian.preferences.v1';
export function adviceComponent(ctx,ask,review) {
  const a = advice(ctx);
  const next = button(a.question,()=>ask(a.question),'ask-primary');
  next.append(icon('arrow'));
  return el('section',{class:'ask-advice','aria-label':'Dietitian’s advice'},
    div('ask-kicker',icon('spark'),'Dietitian’s advice'),div('ask-art',mascot()),
    el('h2',null,a.title),para(a.detail),div('ask-options',next,review && button('Consultation',review,'ask-review')));
}

export function createDietitian({snapshot,logMeal,provider,handlers={},makeId=()=>crypto.randomUUID?.() ?? `${Date.now()}-${Math.random()}`,onboarding='/web/onboarding/index.html',
  sample=false,storage,demoUrl='/web/dietitian/demo.html',exitUrl='/#ask',logUrl='#log'}) {
  if (sample && !storage) throw Error('Sample mode requires isolated storage');
  function read(key) { try { return (storage ?? window.localStorage).getItem(key); } catch { return null; } }
  function memories() {
    try {
      const saved = JSON.parse(read(storageKey));
      if (Array.isArray(saved)) return saved.filter(canRemember).slice(0,12);
    } catch { /* corrupt storage */ }
    return [];
  }
  function saveMemory(rows) {
    if (rows.length > 12 || rows.some(v => !canRemember(v))) throw Error('Invalid preferences');
    if (rows.length) (storage ?? window.localStorage).setItem(storageKey,JSON.stringify([...new Set(rows)]));
    else (storage ?? window.localStorage).removeItem(storageKey);
  }

  let history=[], busy=false, targets=null, local={events:[],inventory:[]}, thread=0;
  let settings={}, activeRequest, lastProfile=read('cut.profile.v1');
  const root = div('ask-root');
  const main = div('ask-scroll');
  main.setAttribute('aria-live','polite');
  const dialog = el('dialog',{class:'ask-dialog','aria-labelledby':'ask-dialog-title'});
  const field = el('textarea',{rows:1,maxlength:600,placeholder:'Ask or log a meal or workout…','aria-label':'Message Cut'});
  const send = tool('up','Send message',()=>submit(field.value));
  const footer = div('ask-footer',div('ask-input',field,send));
  const header = div('ask-top');
  root.append(header,main,footer,dialog);
  const ctx = () => {
    const state = snapshot();
    return buildContext({...state,profile:read('cut.profile.v1'),memory:memories(),history,targets,
      future:{...state.future,
        inventory:local.inventory.length ? local.inventory : state.future?.inventory,
        events:local.events.concat(Array.isArray(state.future?.events) ? state.future.events : [])}});
  };
  function modal(title,...content) {
    dialog.replaceChildren(div('ask-dialog-head',el('h2',{id:'ask-dialog-title'},title),
      tool('close','Close',()=>dialog.close())),...content);
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop=0;
  }
  const demoLink=()=>el('a',{class:'ask-link',href:demoUrl},'Try a demo profile');
  function sampleLog() {
    const c=ctx();
    modal('Sample log',para('Fictional entries for Kai. Reload to reset.'),
      ...c.training.filter(w=>w.day===c.day).map(w=>div('ask-action',el('strong',null,w.type),
        para(w.sets+' × '+w.reps+(w.kg?' · '+w.kg+' kg':'')))),
      ...c.meals.slice().reverse().map(m=>div('ask-action',el('strong',null,m.title),
        para((m.day===c.day?'Today':'Yesterday')+' · '+(m.kcal==null?'No estimate':m.kcal+' kcal · '+m.protein+' g protein')))));
  }
  function profileLink(label) {
    if (sample) return button('View sample food log',sampleLog);
    return el('a',{class:'ask-btn',href:onboarding},label); }
  function review() {
    const c=ctx(), info=consultation(c);
    const content = [para(info.summary),el('h3',null,'Your three priorities'),
      el('ol',null,info.priorities.map(v=>el('li',null,v))),...info.questions.map(para),
      profileLink(c.profile ? 'Edit profile' : 'Set up profile'), el('h3',null,'Daily targets')];
    const current = [c.targets.kcal && c.targets.kcal+' kcal', c.targets.protein && c.targets.protein+' g protein'].filter(Boolean);
    if (current.length) content.push(para((targets ? 'In this chat · ' : 'From your log · ')+current.join(' · ')));
    if (!c.body.age || !c.body.height_cm || !c.body.weight_kg)
      return modal('Your consultation',...content,para('Age, height and weight are needed to estimate adult maintenance needs.'));
    if (c.body.age < 19) return modal('Your consultation',...content,para('For growing bodies, ask a qualified dietitian about individual needs.'));
    const select = (label,key,options) => {
      const s = el('select',{'aria-label':label},el('option',{value:''},'Choose…'),options.map(([v,l])=>el('option',{value:v},l)));
      s.value=settings[key] ?? '';
      s.onchange=()=>{settings[key]=s.value; update(true);};
      return el('label',null,label,s);
    };
    const check = (label,key) => {
      const box=el('input',{type:'checkbox'});
      box.checked=!!settings[key];
      box.onchange=()=>{settings[key]=box.checked; update(true);};
      return el('label',{class:'ask-check'},box,label);
    };
    const output = div('ask-calc');
    content.push(para('Maintenance estimates the energy needed to keep weight steady. It’s a starting point, even if you want to change weight.'),
      para('Protein supports tissue repair. Select your usual activity across the whole day, including time outside the gym.'),
      select('Sex for the equation','sex',[['F','Female'],['M','Male']]),
      select('Usual daily activity','activity',[[0,'Inactive'],[1,'Low active'],[2,'Active'],[3,'Very active']]),
      check('I train as an athlete','athlete'),
      check('General adult estimates suit me. I’m not pregnant, breastfeeding or following a medical diet.','eligible'),output);
    function update(recalculate=false) {
      output.replaceChildren();
      if (!settings.sex || !settings.activity || !settings.eligible) return;
      const result=estimate(c,{...settings,activity:Number(settings.activity)});
      if (!result) return output.append(para('These inputs need an individual review. Check your profile or talk to a registered dietitian.'));
      const input = (title,v,min,max) => {
        const box = el('input',{type:'number',value:v,min,max,required:'',step:1,inputmode:'numeric'});
        output.append(el('label',null,title,box));
        return box;
      };
      output.append(para(result.formula),el('a',{href:'https://www.ncbi.nlm.nih.gov/books/NBK591021/',target:'_blank',rel:'noreferrer'},'Energy equation · Table 5-16'),
        el('span',null,' · '),el('a',{href:'https://ods.od.nih.gov/factsheets/ExerciseAndAthleticPerformance-HealthProfessional/',target:'_blank',rel:'noreferrer'},'Protein reference'),
        para('These are starting estimates. Activity and individual needs vary. Adjust them for this chat only. Your food log settings stay unchanged.'));
      const initial=recalculate ? result : targets;
      const kcal=input('Calories per day',initial?.kcal ?? result.kcal,Math.max(1500,Math.ceil(result.kcal*.9)),Math.floor(result.kcal*1.1));
      const protein=input('Protein (g/day)',initial?.protein ?? result.protein,Math.round(.8*c.body.weight_kg),Math.round((settings.athlete?2:1.6)*c.body.weight_kg));
      output.append(button('Confirm targets',()=>{
        if (!kcal.reportValidity() || !protein.reportValidity()) return;
        targets={kcal:+kcal.value,protein:+protein.value,source:'consultation'};
        dialog.close(); paint(); notify('Targets updated for this chat.');
      }));
    }
    update();
    content.push(para('General guidance only. A qualified dietitian can help with individual medical needs.'));
    modal('Your consultation',...content);
  }
  function notify(message) {
    const status=div('ask-status',message);
    status.setAttribute('role','status');
    footer.prepend(status);
    setTimeout(()=>status.remove(),3200);
  }
  function memory() {
    const rows=memories();
    const error=el('p',{role:'alert'});
    function persist(next) {
      try { saveMemory(next); memory(); paint(); }
      catch { error.textContent='Use a short food preference without health or contact details. Check browser storage is enabled.'; }
    }
    const editor = (value,i) => {
      const input=el('input',{type:'text',value,maxlength:120,'aria-label':'Preference '+(i+1),placeholder:'e.g. I prefer warm lunches'});
      return div('ask-edit',input,button(value?'Save':'Add',()=>{const updated=rows.slice(); updated[i]=input.value.trim(); persist(updated);}),
        value && button('Delete',()=>persist(rows.filter((_,n)=>n!==i)),'ask-link'));
    };
    modal('Memory & chat',para(sample?'Demo preferences reset on reload.':'Food preferences stay in this browser. Use your profile for allergies. Clear the chat to remove earlier mentions too.'),
      ...rows.map(editor),rows.length<12 && editor('',rows.length),error,
      profileLink('Food & allergy profile'),!sample && demoLink(),el('h3',null,'This conversation'),
      para('Chat, event notes, ingredients and adjusted targets last until reload. Clearing this chat keeps saved preferences and logged meals.'),
      button('Clear chat',()=>{reset();dialog.close();paint();}));
  }
  function reset() {
    thread++; activeRequest?.abort(); busy=false; history=[]; settings={}; targets=null;
    local={events:[],inventory:[]}; field.value=''; resize();
  }
  function actionCard(msg) {
    const a=msg.action;
    const handler = {
      logMeal, compare:async v=>compare(v), preference:async v=>{
        saveMemory([...memories(),v]); return sample?'Saved in demo only.':'Preference saved on this browser.';
      },
      event: async v=>{local.events.push(v); return 'Added to this chat only.';},
      inventory:async v=>{local.inventory=[v]; return 'Ingredients updated in this chat.';},
      ...handlers,
      // Free-text practice replies have no nutrition estimate for the real log.
      ...(!a.entry && a.type==='logMeal' ? {logMeal} : {})
    }[a.type];
    const scope = a.entry ? (sample?' · Demo only':' · Today') : handlers[a.type] ? '' : ({preference:sample?' · Demo only':' · This browser',event:' · This chat',inventory:' · Replace list in chat',logMeal:' · Now'})[a.type] || '';
    const card=div('ask-action',el('strong',null,actionNames[a.type]+scope),para(a.value));
    if (a.detail) card.append(para(a.detail));
    if (msg.status) card.append(para(msg.status));
    if (msg.done && msg.status?.startsWith('✓') && ['logMeal','logWorkout'].includes(a.type)) {
      const gym=a.type==='logWorkout';
      card.append(sample ? button('View sample log',sampleLog,'ask-link') :
        el('a',{class:'ask-link',href:gym?'#gym':logUrl},gym?'View Gym →':'View food log →'));
    }
    if (typeof handler!=='function') card.append(para(a.type==='logMeal' ?
      'Nothing logged. Use Food to add a photo in this version of Cut.' : 'Preview only · Planner not connected. Nothing changed.'));
    else if (!msg.done) {
      const confirm=button(a.entry ? (a.type==='logMeal'?'Add meal':'Add workout') : a.type==='compare'?'Compare':'Confirm',async()=>{
        if (msg.done || busy) return;
        if (msg.day && msg.day!==snapshot().day) {
          msg.done=true; msg.status='The date changed. Send a new message to log for today.'; paint(true); return;
        }
        msg.done=true; msg.status='Working…'; paint(true);
        try {
          const result=await handler(a.value,msg.id,a.entry);
          msg.status='✓ '+(typeof result==='string' && result && !privateText.test(result) ? result : 'Completed');
        } catch { msg.done=false; msg.status='Couldn’t confirm. Check before retrying.'; }
        paint(true);
      });
      confirm.disabled=busy;
      card.append(div('ask-options',confirm,button('Dismiss',()=>{msg.done=true;msg.status='Dismissed';paint();},'ask-link')));
    }
    return card;
  }
  function paint(bottom=false) {
    const c=ctx(), pos=main.scrollTop;
    const head = el('h1',null,'Ask Cut');
    const mode=sample ? el('a',{class:'ask-mode',href:exitUrl},'Exit demo') : div('ask-mode',provider?'AI':'Demo replies');
    header.replaceChildren(head,mode,button('Consultation',review,'ask-link'),tool('memory','Memory & chat',memory));
    main.replaceChildren();
    if (provider && !history.length) main.append(div('ask-disclosure','Sending a message shares this chat, profile and recent nutrition and activity summaries with your connected AI provider.'));
    if (!history.length) {
      if (sample) main.append(div('ask-switch',el('span',null,'Fictional profile · 2 pm'),button('Sample log',sampleLog,'ask-link')));
      else if (!c.profile) main.append(div('ask-switch',demoLink(),el('a',{class:'ask-setup',href:onboarding},'Personalise Cut')));
      if (c.profile?.name) main.append(div('ask-hello','Hi, '+c.profile.name+'.'));
      main.append(adviceComponent(c,submit),div('ask-label','Try asking'));
      for (const [q,key] of prompts(c)) {
        const b=button(div('ask-topic '+key,icon(key)),()=>submit(q),'ask-prompt');
        b.append(el('span',null,q),icon('go'));
        main.append(b);
      }
      if (provider) main.append(div('ask-disclosure','Try “I ate chicken rice” or “I did 10 push-ups”. Review each entry before saving.'));
      if (c.profile && !sample) main.append(demoLink());
    } else {
      const intro=button(el('span',null,advice(c).title),()=>{
        const a=advice(ctx());
        modal('Today’s advice',el('h3',null,a.title),para(a.detail),
          button(a.question,()=>{dialog.close();submit(a.question);}));
      },'ask-overview');
      intro.prepend(icon('spark')); intro.append(icon('arrow')); main.append(intro);
      for (const msg of history) {
        const item=div('ask-'+msg.role,para(msg.text));
        if (msg.role !== 'user') item.prepend(div('ask-author',mascot(),msg.demo?'Cut · Demo':'Cut'));
        if (msg.action) item.append(actionCard(msg));
        for (const draft of msg.drafts || []) item.append(actionCard(draft));
        if (msg === history.at(-1) && !busy) {
          if (msg.retry) item.append(button('Retry',()=>{history.splice(-2);submit(msg.retry);},'ask-btn'));
          else if (msg.follow) item.append(button(msg.follow,()=>submit(msg.follow),'ask-follow'));
        }
        main.append(item);
      }
    }
    if (busy) main.append(div('ask-thinking',icon('spark'),'Thinking…'));
    send.disabled=busy || !field.value.trim();
    main.scrollTop=bottom ? main.scrollHeight : pos;
  }
  async function submit(raw) {
    const q=raw.trim();
    if (!q || busy || q.length>600) return;
    if (privateText.test(q)) return notify('Leave out keys and contact details.');
    const context=ctx(), token=thread;
    history.push({role:'user',text:q}); field.value=''; resize(); busy=true; paint(true);
    const controller=new AbortController(); activeRequest=controller;
    const timer=setTimeout(()=>controller.abort(),25000);
    try {
      if (!provider) await new Promise(resolve=>setTimeout(resolve,330));
      const result=await Promise.race([answer(q,context,provider,controller.signal),
        new Promise((_,reject)=>controller.signal.addEventListener('abort',()=>reject(Error('Timeout')),{once:true}))]);
      if (thread===token) {
        const drafts=(result.drafts || []).map(action=>({id:makeId(),day:context.day,action}));
        history.push({...result,drafts,role:'assistant',demo:!provider,id:makeId()});
      }
    } catch {
      if (thread===token) history.push({role:'assistant',text:'I couldn’t get a reply. Please try again.',retry:q,demo:!provider});
    } finally {
      clearTimeout(timer);
      if (thread===token) { busy=false; history=history.slice(-60); paint(true); }
    }
  }
  function resize() {
    field.style.height='auto'; field.style.height=Math.min(108,field.scrollHeight)+'px';
    send.disabled=busy || !field.value.trim();
  }
  const viewport = window.visualViewport;
  function fitKeyboard() {
    if (!root.isConnected || viewport?.scale !== 1) return;
    const keyboard = document.activeElement === field && viewport.height < window.innerHeight - 100;
    document.body.classList.toggle('ask-keyboard',keyboard);
    document.body.style.setProperty('--ask-height',keyboard ? viewport.height+'px' : '100dvh');
    if (keyboard) main.scrollTop=main.scrollHeight;
  }
  viewport?.addEventListener('resize',fitKeyboard);
  field.addEventListener('blur',fitKeyboard);
  field.addEventListener('focus',fitKeyboard);
  field.oninput=resize;
  field.onkeydown=e=>{if(e.key==='Enter' && !e.shiftKey && !e.isComposing){e.preventDefault();submit(field.value);}};
  let welcomed=false;
  return function show() {
    const changed=lastProfile!==read('cut.profile.v1');
    if (changed) { reset(); dialog.close(); lastProfile=read('cut.profile.v1'); }
    if (!root.isConnected) {
      document.body.classList.remove('ask-keyboard');
      document.body.style.removeProperty('--ask-height');
      requestAnimationFrame(()=>{ main.scrollTop=history.length ? main.scrollHeight : 0; });
    }
    if (!root.isConnected || changed || !history.length && !dialog.open) paint(!!history.length);
    else if (history.length) {
      const title=main.querySelector('.ask-overview span');
      if (title) title.textContent=advice(ctx()).title;
    }
    if (!sample && !welcomed && location.hash==='#ask' && new URLSearchParams(location.search).has('consult') && ctx().profile) {
      welcomed=true; setTimeout(()=>{if(root.isConnected) review();},0);
    }
    return root;
  };
}
