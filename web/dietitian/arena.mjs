import {createDietitian} from './ui.mjs';

// Project only nutrition and training fields from the current web/ app. No photos,
// credentials, auth object or raw account state goes into the provider context.
export function arenaBundle(state, mealValues, mealMacros) {
  const meals=state.meals.filter(m=>!m.not_food && !m.error).map(m=>{
    const r=m.result || m;
    const {kcal,low,high}=mealValues(m);
    const portion=m.portion || 1;
    const macros=m.result && mealMacros?.(m);
    const grams=key=>r[key]==null ? null : macros ? macros[key] : m.adjusted ? null : Number(r[key])*portion;
    const counted=!m.pending && (r.kcal!=null || (r.kcal_low!=null && r.kcal_high!=null));
    return {day:m.day,eaten_at:m.eaten_at,title:r.title,status:m.pending?'pending':r.status || 'done',
      kcal:counted?kcal:null,kcal_low:r.kcal_low==null?null:low,kcal_high:r.kcal_high==null?null:high,
      protein:grams('protein'),fat:grams('fat'),carbs:grams('carbs')};
  });
  const activities=state.workouts.map(({day,exercise,sets,reps,kg})=>({day,type:exercise,sets,reps,kg}));
  return {settings:{kcal_target:state.settings?.target_kcal},meals,activities};
}

export function createArenaAsk({state,dayKey,uid,mealValues,mealMacros,logHandlers}) {
  const connection=window.cutDietitian;
  return createDietitian({
    snapshot:()=>({day:dayKey(),time:new Date().toTimeString().slice(0,5),
      bundle:arenaBundle(state,mealValues,mealMacros),future:connection?.snapshot?.()}),
    makeId:uid,provider:connection?.reply,handlers:{...connection?.actions,...logHandlers},
    onboarding:'/web/onboarding/index.html',demoUrl:'/web/dietitian/demo.html',logUrl:'#today'
  });
}
