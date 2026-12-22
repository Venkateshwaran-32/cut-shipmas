// One in-memory fixture per visit. Never initialise a user account, provider or persistent store here.
export function createDemo(day) {
  const date=new Date(day+'T12:00:00Z');
  date.setUTCDate(date.getUTCDate()-1);
  const yesterday=date.toISOString().slice(0,10);
  const profile={version:1,name:'Kai',age:22,goal:'maintenance',height_cm:168,weight_kg:62,
    places:'NUS',weekly_sgd:95,meal_sgd:7,lunch:'12:30',dinner:'19:00',
    days:['Mon','Thu'],experience:'intermediate',activities:'Strength training',allergies:'None'};
  const values=new Map([['cut.profile.v1',JSON.stringify(profile)]]);
  const storage={getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  const meals=[
    [day,'12:30','lunch','Chicken rice with cucumber',740,31,95,26,3,['low-veg']],
    [day,'08:30','breakfast','Oats, yoghurt and berries',460,19,68,13,7,['high-fibre']],
    [yesterday,'19:00','dinner','Tofu and greens with rice',610,26,80,20,6,['veg-rich']]
  ].map(([day,time,slot,title,kcal,protein,carbs,fat,fibre,tags],i)=>({
    id:'sample-'+i,day,eaten_at:day+'T'+time+':00+08:00',slot,title,kcal,kcal_low:kcal-60,kcal_high:kcal+60,
    protein,carbs,fat,fibre,tags,photos:[],status:'done',kind:'text'
  }));
  const bundle={meals,settings:{kcal_target:2100,protein_target_g:85,window_start:'08:00',window_end:'20:00'},
    weighins:[{day:yesterday,kg:62},{day,kg:62.2}],activities:[{day:yesterday,type:'strength',minutes:45}]};
  const activities=bundle.activities;
  return {storage,bundle,
    snapshot:()=>({day,time:'14:00',bundle}),
    handlers:{
      async logWorkout(title,id,entry) {
        if (!activities.some(w=>w.id===id)) activities.push({id,day,type:title,sets:entry.sets,reps:entry.reps,kg:entry.kg});
        return 'Added to the sample workout log only.';
      }
    },
    async logMeal(title,id,entry) {
      if (entry) {
        if (!meals.some(m=>m.id===id)) meals.push({...entry,id,day,eaten_at:day+'T14:00:00+08:00',status:'done'});
        return 'Added to the sample food log only.';
      }
      if (!meals.some(m=>m.id===id)) meals.unshift({id,title,day,eaten_at:day+'T14:00:00+08:00',status:'done'});
      return 'Added to the sample log only. No nutrient estimate.';
    }
  };
}
