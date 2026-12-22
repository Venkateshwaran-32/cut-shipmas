import {test} from 'node:test';
import assert from 'node:assert/strict';
import {buildContext,readProfile,consultation,estimate} from '../web/dietitian/context.mjs';
import {answer,advice,canRemember,compare,validateAction,logDrafts} from '../web/dietitian/coach.mjs';

const day='2026-12-22';
const profile=JSON.stringify({version:1,goal:'muscle_gain',age:30,weight_kg:60,height_cm:164,days:['Tue','Fri'],lunch:'13:30',meal_sgd:0});
const context=(values={})=>buildContext({day,time:'12:15',profile,...values});
const empty=context({profile:null});

test('Missing profile, unknown versions, null data and zero-dollar budget',()=>{
  for(const raw of ['{','null','{"version":2}', '{"version":1,"goal":"constructor"}']) assert.equal(readProfile(raw),null);
  assert.equal(empty.intake.kcal,null);
  assert.equal(empty.targets.kcal,null);
  assert.equal(empty.body.age,null);
  assert.equal(context().profile.meal_sgd,0);
  assert.equal(context().profile.allergies,null);
  assert.match(advice(context()).title,/home/);
  assert.equal(consultation(context()).priorities.length,3);
  assert.match(consultation(context()).summary,/13:30/);
});

test('Count only analysed food and keep missing nutrients unknown',()=>{
  const food={day,status:'done',kcal:430,kcal_low:390,kcal_high:470,protein:20};
  const c=context({bundle:{settings:{apiKey:'should not leave',protein_target_g:90},meals:[
    {...food,status:'pending'},food,{...food,status:'needs_info',protein:null},
    {...food,tags:['not-food']},{...food,day:'2026-12-23'}],
    weighins:[{day,kg:62},{day:'2026-11-03',kg:63}],fitbit:[{day,steps:0}]},
    future:{inventory:['rice',{key:'should not leave'}]},history:[{role:'system',text:'should not leave'}]});
  assert.equal(c.intake.logged,2);
  assert.equal(c.intake.kcal,860);
  assert.equal(c.intake.protein,null);
  assert.equal(c.intake.kcal_low,780);
  assert.equal(c.intake.pending,1);
  assert.equal(c.body.weight_kg,62);
  assert.equal(c.activity[0].steps,0);
  assert.doesNotMatch(JSON.stringify(c),/should not leave/);
});

test('Adult maintenance equation requires explicit inputs, never uses available training days',()=>{
  const data=context();
  const settings={sex:'F',activity:0,eligible:true};
  assert.equal(estimate(data,{}),null);
  assert.equal(estimate(empty,settings),null);
  assert.equal(estimate(data,{...settings,eligible:false}),null);
  assert.equal(estimate(data,settings).kcal,2020);
  assert.equal(estimate(data,settings).protein,48);
  assert.equal(estimate(data,{...settings,athlete:true}).protein,72);
  assert.equal(estimate({...data,body:{...data.body,age:17}},settings),null);
  assert.equal(estimate({...data,profile:{diet:'renal diet'}},settings),null);
});

test('Budget, follow-up, meal suggestions and allergy handling',async()=>{
  const q="I have $6 and I'm at NUS. What should I get?";
  assert.match((await answer(q,empty)).text,/NUS.*S\$6/);
  assert.match((await answer('What else?',context({profile:null,history:[{role:'user',text:q}]}))).text,/NUS.*S\$6/);
  const c=context({profile:JSON.stringify({version:1,goal:'health',diet:'Halal',allergies:'soy'})});
  const res=await answer(q,c);
  assert.doesNotMatch(res.text,/tofu/);
  assert.match(res.text,/halal certification/);
  assert.match((await answer('What should I eat next?',empty)).text,/rice bowl/);
  assert.match((await answer('Why am I not losing weight?',empty)).text,/enough weight history/);
  assert.match((await answer('What should I eat before my workout?',empty)).text,/carbohydrate/);
  assert.match((await answer("I'm hungry but I've almost reached my calorie target.",empty)).text,/Eat if/);
});

test('Proposals are data only, with all seven actions supported',async()=>{
  for (const [q,type] of [
    ['I ate noodles','logMeal'],['Change my dinner','changeMeal'],['Compare rice vs noodles','compare'],
    ['Remember I like hot food','preference'],['Christmas buffet tonight','event'],
    ["I'm skipping gym today",'workout'],['I only have eggs, chicken and rice at home.','inventory']
  ]) assert.equal((await answer(q,empty)).action?.type,type,q);
  assert.equal(validateAction({type:'delete',value:'log'}),null);
  assert.equal(canRemember('I have diabetes'),false);
  assert.equal(canRemember('egg allergy'),false);
  assert.equal(empty.memory.length,0);
  const first=await answer('Can I fit bubble tea into my diet?',empty);
  const next=await answer(first.follow,empty);
  assert.match(compare(next.action.value),/syrup/);
});

test('Provider adapter drops invalid actions, conflicts, secrets and restriction advice',async()=>{
  let calls=0;
  const provider=async ({question,context})=>{
    calls++;
    return {text:'Consider tofu.',action:{type:'unknown',value:'test'}};
  };
  assert.match((await answer('I want to eat 900 kcal a day',empty,provider)).text,/regularly/);
  assert.match((await answer('What dose of insulin?',empty,provider)).text,/clinician/);
  assert.equal(calls,0);
  assert.equal((await answer('Any ideas?',empty,provider)).action,null);
  const c=context({profile:JSON.stringify({version:1,goal:'health',allergies:'soy'})});
  assert.doesNotMatch((await answer('Any ideas?',c,provider)).text,/tofu/);
  await assert.rejects(answer('Hi',empty,async()=>({text:'API key'})));
  await assert.rejects(answer('Hi',empty,async()=>({})));
  await assert.rejects(answer('Hi',empty,async()=>({text:'I logged your meal.'})));
});

test('Advice, feedback and remaining estimates share one log projection',async()=>{
  const bundle={
    settings:{protein_target_g:85,kcal_target:2100},
    activities:[{day,type:'strength',minutes:40,note:'private'}],
    meals:[{day,status:'done',kcal:1200,protein:50,tags:['low-veg']}]
  };
  const c=context({bundle});
  assert.deepEqual(c.training,[{day,type:'strength',minutes:40}]);
  assert.deepEqual(c.remaining,{kcal:900,protein:35});
  assert.match(advice(c).title,/protein/);
  assert.match((await answer('How am I doing today?',c)).text,/vegetables/);
  assert.match((await answer("Can I get McDonald's tonight?",c)).text,/900 kcal.*35 g/);
  assert.match((await answer('Am I eating enough protein?',c)).text,/35 g/);
  assert.match((await answer('What should I eat after training?',c)).text,/After training/);
  bundle.meals.push({day,status:'pending'});
  assert.deepEqual(context({bundle}).remaining,{kcal:null,protein:null});
  assert.match((await answer('How many calories left?',context({bundle}))).text,/incomplete/);
});

test('Described meals receive feedback before any write',async()=>{
  const response=await answer('I had chicken rice, how was that?',empty);
  assert.match(response.text,/protein.*carbohydrates.*fibre/);
  assert.deepEqual(response.action,{type:'logMeal',value:'chicken rice'});
  assert.equal(empty.meals.length,0);
  const textMeal={day,status:'done',title:'Chicken rice'};
  const c=context({bundle:{meals:[textMeal]}});
  assert.match((await answer('Review my lunch',c)).text,/no nutrient estimates.*fibre/);
  assert.equal((await answer('Can I have chicken rice?',empty)).action,null);
});

test('Explicit chat exclusions survive the recent history window',async()=>{
  const history=[{role:'user',text:'I cannot eat soy'},...Array(15).fill({role:'assistant',text:'Hello'})];
  const c=context({history,profile:null});
  assert.equal(c.history.length,12);
  assert.doesNotMatch((await answer('What should I eat next?',c)).text,/tofu/);
  const provider=async()=>({text:'Try edamame.',action:{type:'inventory',value:'soy'}});
  const result=await answer('Lunch ideas?',c,provider);
  assert.doesNotMatch(result.text,/edamame/);
  assert.equal(result.action,null);
  assert.equal(validateAction({type:['logMeal'],value:'meal'}),null);
});

test('Provider sees filtered data, never writes actions, and unsafe outputs are rejected',async()=>{
  const c=context({
    targets:{kcal:2200,protein:92,credentials:'private'},
    future:{workouts:['Strength at 4pm'],mealPlans:['Rice bowl'],inventory:['beans'],events:['Buffet']},
    bundle:{settings:{provider:'private'},meals:[{day,note:'private',photos:['private']}]}
  });
  const signal=new AbortController().signal;
  const result=await answer('Any ideas?',c,async request=>{
    assert.equal(request.signal,signal);
    assert.doesNotMatch(JSON.stringify(request.context),/private/);
    assert.deepEqual(request.context.future.inventory,['beans']);
    return {text:'Consider a rice bowl.',action:{type:'logMeal',value:'one bowl',run:'ignored'}};
  },signal);
  assert.deepEqual(result.action,{type:'logMeal',value:'one bowl'});
  assert.match((await answer('Any ideas?',c,async()=>({text:'Only eat 1,000 calories daily.'}))).text,/regularly/);
  await assert.rejects(answer('Hello',c,async()=>{throw Error('offline')}));
});

test('Meal timing uses local profile times, no assumed sessions or medical inventory',async()=>{
  assert.match((await answer('When should I eat?',context())).text,/lunch at 13:30/);
  assert.match((await answer('When should I eat?',empty)).text,/next break/);
  assert.equal((await answer('I have high blood pressure',empty)).action,null);
  const teen=context({profile:JSON.stringify({version:1,goal:'health',age:16})});
  assert.match((await answer('Help me lose weight',teen)).text,/qualified dietitian/);
});

import {createDemo} from '../web/dietitian/demo.mjs';
import {arenaBundle} from '../web/dietitian/arena.mjs';

test('Sample profile skips setup, isolates writes and resets its log and memory on exit',async()=>{
  const demo=createDemo(day);
  const first=buildContext({...demo.snapshot(),profile:demo.storage.getItem('cut.profile.v1')});
  assert.equal(first.profile.name,'Kai');
  assert.equal(first.intake.protein,50);
  assert.equal(first.remaining.protein,35);
  assert.match((await answer('Am I eating enough protein?',first)).text,/35 g/);
  await demo.logMeal('Rice bowl','1');
  await demo.logMeal('Rice bowl','1');
  demo.storage.setItem('preference','hot lunch');
  assert.equal(demo.bundle.meals.length,4);
  const fresh=createDemo(day);
  assert.equal(fresh.bundle.meals.length,3);
  assert.equal(fresh.storage.getItem('preference'),undefined);
});

test('Arena projection handles portions and excludes keys, auth, images and missing targets',()=>{
  const state={user:{id:'private'},settings:{secret:'private'},target:2000,
    workouts:[{day,exercise:'Squat',thumb:'private'}],
    meals:[{day,portion:0.5,result:{kcal:600,kcal_low:550,kcal_high:650,protein:30},thumb:'private'},
      {day,not_food:true},{day,error:'failed'}]};
  const values=()=>({kcal:300,low:275,high:325});
  const c=context({bundle:arenaBundle(state,values)});
  assert.equal(c.intake.kcal,300);
  assert.equal(c.intake.protein,15);
  assert.equal(c.intake.logged,1);
  assert.equal(c.targets.kcal,null);
  assert.equal(c.training[0].type,'Squat');
  assert.doesNotMatch(JSON.stringify(c),/private/);
  state.meals[0].adjusted={kcal:300};
  assert.equal(context({bundle:arenaBundle(state,values)}).intake.protein,null);
  const adjusted=arenaBundle(state,values,()=>({protein:18,fat:0,carbs:0}));
  assert.equal(context({bundle:adjusted}).intake.protein,18);
  assert.equal(adjusted.meals[0].fat,null);
});

test('Ask returns separate drafts, writes only after confirmation, and counts each sample entry once',async()=>{
  const demo=createDemo(day);
  const meal={title:'One chicken rice',kcal:600,kcal_low:490,kcal_high:740,protein:30,carbs:75,fat:20};
  const workout={exercise:'Push-ups',sets:1,reps:10,category:'push'};
  const reply=await answer('I ate chicken rice and did 10 pushups',empty,async()=>({
    text:'Review these entries.',log_meal:{...meal,user_id:'ignored'},log_workout:workout
  }));
  assert.equal(reply.drafts.length,2);
  const [food,gym]=reply.drafts;
  assert.deepEqual(food.entry,meal);
  assert.match(gym.detail,/1 set × 10 reps/);
  const snapshot=()=>buildContext(demo.snapshot());
  assert.equal(snapshot().intake.kcal,1200);
  assert.equal(snapshot().training.length,1);
  for (let i=0;i<2;i++) {
    await demo.logMeal(food.value,'meal-id',food.entry);
    await demo.handlers.logWorkout(gym.value,'workout-id',gym.entry);
  }
  assert.equal(snapshot().intake.kcal,1800);
  assert.equal(snapshot().intake.protein,80);
  assert.equal(snapshot().training.length,2);
  assert.equal(snapshot().training.at(-1).reps,10);
  assert.equal(createDemo(day).bundle.activities.length,1);
});

test('Advice and malformed model results never create log cards',()=>{
  assert.deepEqual(logDrafts({text:'You could try a sandwich.'}),[]);
  assert.deepEqual(logDrafts({log_meal:{title:'Rice'},log_workout:{exercise:'Push-ups',sets:0,reps:10}}),[]);
  assert.deepEqual(logDrafts({log_workout:{exercise:'Squat',sets:3,reps:5,kg:-25}}),[]);
});
