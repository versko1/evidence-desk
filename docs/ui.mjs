import { prepare, ask } from './search.mjs';
const form=document.querySelector('#search-form'), query=document.querySelector('#query'), date=document.querySelector('#as-of');
const answer=document.querySelector('#answer'), citation=document.querySelector('#citation'), trace=document.querySelector('#trace'), details=document.querySelector('#trace-details');
const go=document.querySelector('#ask');
const question='What is the travel expense receipt threshold?';
const examples={before:[question,'2025-06-30'],after:[question,'2025-07-01'],unknown:['What is the company dental coverage?','2025-07-01']};
let corpus=null;
function render(){
 if(!corpus||!form.reportValidity())return;
 const r=ask(corpus,query.value,date.value);
 answer.textContent=r.citation?.quote||"I don't know from the indexed documents.";
 citation.textContent=r.citation ? [r.citation.document,r.citation.effective,r.citation.section,'chars '+r.citation.start+':'+r.citation.end].join(' · ') : r.reason;
 trace.replaceChildren();
 for(const row of r.trace){
  const li=document.createElement('li');
  li.textContent=row.document+' / '+row.section+' · '+Math.round(row.coverage*100)+'% term coverage'+(row.unmatched.length?' · missing: '+row.unmatched.join(', '):'');
  trace.append(li);
 }
 details.hidden=!r.trace.length;
}
form.addEventListener('submit',(event)=>{ event.preventDefault(); render(); });
document.querySelectorAll('[data-example]').forEach(button=>button.addEventListener('click',()=>{
 const example=examples[button.dataset.example];if(!example||!corpus)return;
 [query.value,date.value]=example;render();
}));
try{
 const response=await fetch('./policies.json');
 if(!response.ok)throw Error('Corpus unavailable');
 corpus=prepare((await response.json()).documents);
 go.disabled=false;
 render();
}catch{
 answer.textContent='The sample handbook could not load. Reload the page to try again.';
}
