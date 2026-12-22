import {createDietitian} from './ui.mjs';
import {createDemo} from './demo.mjs';

const day=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Singapore'}).format(new Date());
const demo=createDemo(day);
const show=createDietitian({...demo,sample:true});
document.querySelector('#view').replaceChildren(show());
