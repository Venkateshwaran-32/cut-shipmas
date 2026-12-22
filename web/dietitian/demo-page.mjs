import {createDietitian} from './ui.mjs';
import {createDemo} from './demo.mjs';

const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Singapore'}).format(new Date());
const demo=createDemo(day);
// The sample profile stays fictional and in memory; answers come from the AI when the server offers it.
const show=createDietitian({...demo,sample:true,provider:window.cutDietitian?.reply});
document.querySelector('#view').replaceChildren(show());
