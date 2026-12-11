const stop = new Set('a an and any are as at be by can could do does for have how i in is it me my of on or our please should tell than that the their this to was we were what when where which will with would you your many much minimum maximum long default'.split(' '));
const aliases = new Map(Object.entries({expenses:'expense',refunds:'refund',retention:'retain',retained:'retain',notifications:'notice',notification:'notice',notify:'notice',backups:'backup',logs:'log',approvals:'approval',requests:'request',reimbursements:'reimbursement',receipts:'receipt'}));
const terms = (text) => (text.normalize('NFKC').toLowerCase().match(/[a-z0-9]+/g) || []).filter(w => !stop.has(w)).map(w => aliases.get(w) || w);
const counts = (values) => values.reduce((map, value) => (map.set(value,(map.get(value)||0)+1),map),new Map());
function grams(s){ const p='  '+s+'  '; return counts(Array.from({length:p.length-2},(_,i)=>p.slice(i,i+3))); }
function cosine(a,b){
 let cross=0,aa=0,bb=0;
 for(const [k,n] of a){aa+=n*n;cross+=n*(b.get(k)||0);}
 for(const n of b.values())bb+=n*n;
 return aa*bb ? cross/Math.sqrt(aa*bb) : 0;
}
function oneEdit(a,b){
 if(Math.abs(a.length-b.length)>1)return false;
 if(a.length===b.length){
  const ds=[];for(let i=0;i<a.length;i++)if(a[i]!==b[i])ds.push(i);
  return ds.length===1 || (ds.length===2 && ds[1]-ds[0]===1 && a[ds[0]]===b[ds[1]] && a[ds[1]]===b[ds[0]]);
 }
 if(a.length>b.length)[a,b]=[b,a];
 let i=0;while(i<a.length && a[i]===b[i])i++;
 return a.slice(i)===b.slice(i+1);
}
function match(token, vocab){
 if(vocab.has(token))return 1;
 if(token.length<4 || /^\d+$/.test(token))return 0;
 for(const v of vocab.keys())if(v.length>=4 && !/^\d+$/.test(v) && oneEdit(token,v))return .85;
 return 0;
}
function dateIsValid(date){
 if(!/^\d{4}-\d\d-\d\d$/.test(date))return false;
 const value=new Date(date+'T00:00:00Z');
 return !Number.isNaN(value.getTime()) && value.toISOString().slice(0,10)===date;
}
export function prepare(documents){
 const passages=[];
 for(const doc of [...documents].sort((a,b)=>a.id.localeCompare(b.id)||a.effective.localeCompare(b.effective))){
  let start=0;
  for(const s of doc.sections){
   const quote=s.text.trim(), end=start+[...quote].length;
   const words=terms(doc.id.replaceAll('-',' ')+' '+s.id.replaceAll('-',' ')+' '+quote);
   passages.push({document:doc.id,effective:doc.effective,section:s.id,quote,start,end,words,vocab:counts(words),grams:grams(words.join(' '))});
   start=end+2;
  }
 }
 return passages;
}
export function ask(passages,question,asOf){
 const fail=(reason,trace=[])=>({status:'abstained',reason,citation:null,trace});
 if(!dateIsValid(asOf))return fail('Choose a valid policy date.');
 if(question.length>400)return fail('Questions must be 400 characters or fewer.');
 const q=[...new Set(terms(question))];
 if(!q.length || q.length>30)return fail('Use 1–30 distinct content words.');
 const revisions=new Map();
 for(const row of passages) if(row.effective<=asOf && row.effective>(revisions.get(row.document)||''))revisions.set(row.document,row.effective);
 const active=passages.filter(p=>revisions.get(p.document)===p.effective);
 if(!active.length)return fail('No policy revision was effective on that date.');
 const avg=active.reduce((s,p)=>s+p.words.length,0)/active.length || 1;
 const df=new Map(q.map(w=>[w,active.filter(p=>p.vocab.has(w)).length]));
 const qgrams=grams(q.join(' '));
 const ranked=active.map((row,i)=>{
  let lexical=0;
  for(const w of q){
   const tf=row.vocab.get(w)||0, n=df.get(w);
   if(tf)lexical+=Math.log(1+(active.length-n+.5)/(n+.5))*tf*2.2/(tf+1.2*(.25+.75*row.words.length/avg));
  }
  return {row,i,lexical,fuzzy:cosine(qgrams,row.grams)};
 });
 const ranks=(key)=>new Map(ranked.filter(x=>x[key]>0).sort((a,b)=>b[key]-a[key]||a.i-b.i).slice(0,20).map((x,i)=>[x.i,i+1]));
 const l=ranks('lexical'), f=ranks('fuzzy'), rrf=(i)=>(l.has(i)?1/(20+l.get(i)):0)+(f.has(i)?1/(20+f.get(i)):0);
 const candidates=ranked.filter(x=>l.has(x.i)||f.has(x.i)).sort((a,b)=>rrf(b.i)-rrf(a.i)||a.i-b.i).slice(0,10).map(x=>{
  const m=q.map(t=>match(t,x.row.vocab)), unmatched=q.filter((_,i)=>m[i]===0);
  return {...x,coverage:1-unmatched.length/q.length, similarity:m.reduce((s,v)=>s+v,0)/q.length,unmatched};
 });
 const trace=candidates.slice(0,5).map(x=>({document:x.row.document,effective:x.row.effective,section:x.row.section,coverage:x.coverage,unmatched:x.unmatched}));
 const top=candidates.filter(x=>x.coverage>=.84 && x.similarity>=.82 && (q.length!==1 || x.similarity===1) && !x.unmatched.some(t=>/^\d+$/.test(t))).sort((a,b)=>b.coverage-a.coverage||b.similarity-a.similarity)[0];
 if(!top)return fail('No current passage has enough matching evidence.',trace);
 const {document,effective,section,quote,start,end}=top.row;
 return {status:'answered',citation:{document,effective,section,quote,start,end},trace};
}
