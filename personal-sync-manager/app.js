"use strict";
const $=id=>document.getElementById(id);
const frequency=[[5,"Every 5 minutes"],[15,"Every 15 minutes"],[30,"Every 30 minutes"],[60,"Every hour"],[120,"Every 2 hours"],[360,"Every 6 hours"],[720,"Every 12 hours"],[1440,"Daily"],[0,"Manual only"]];
const reconciliation=[[24,"Daily"],[72,"Every 3 days"],[168,"Weekly"],[720,"Monthly"],[0,"Manual only"]];
const verification=frequency.filter(([x])=>[0,60,120,360,720,1440].includes(x));
const labels={countries:"Country",regions:"Region",cities:"City",metros:"Metro",category:"Category",seniority:"Seniority",employment_type:"Employment",work_mode:"Work mode",skills:"Skills",domains:"Industry",source:"Source",source_type:"Source type",q:"Keywords",salary_min:"Min salary",salary_max:"Max salary",salary_currency:"Currency",salary_period:"Salary period",visa_sponsorship:"Visa sponsorship",experience_years_min:"Min experience",experience_years_max:"Max experience",experience_include_unspecified:"Include unstated experience",english_level:"English level",posting_language:"Posting language",education_level:"Education",company_type:"Company type",company_size:"Company size",relocation:"Relocation",posted_within_days:"Posted within days",open_within_days:"Open within days"};
const closedOptions={
  "category-filter":"software_engineering backend frontend fullstack mobile devops sre network_engineering system_administration telecommunications_engineering it_support data_engineering data_science data_analytics ml_ai ai_engineering qa security hardware embedded blockchain architecture design creative engineering_design industrial_engineering occupational_safety product project_management healthcare skilled_trades retail hospitality logistics education personal_services administration social_services science manufacturing public_safety marketing sales support business_analysis solutions_engineering developer_relations technical_writing recruiting hr finance financial_services legal operations customer_success learning_development instructional_design digital_learning learning_strategy other",
  "currency-filter":"USD EUR GBP RUB","salary-period-filter":"year month day hour","seniority-filter":"intern junior middle senior lead staff principal head director vp c_level","work-mode-filter":"remote hybrid onsite","employment-filter":"full_time part_time contract internship fellowship freelance","domains-filter":"fintech crypto ecommerce gambling gamedev media travel healthcare edtech govtech devtools cybersecurity ai hrtech adtech proptech logistics mobility climatetech other","source-type-filter":"ats company aggregator social","relocation-filter":"not_supported supported required","education-filter":"none bachelor master phd","english-filter":"none a1 a2 b1 b2 c1 c2 native","company-type-filter":"product startup outsource outstaff agency inhouse government","company-size-filter":"1-10 11-50 51-200 201-500 501-1000 1000+"};
const countryNames=new Intl.DisplayNames(["en"],{type:"region"});
const countryName=code=>{try{return countryNames.of(code.toUpperCase())||code;}catch{return code;}};
const prettify=value=>({ml_ai:"Machine learning / AI",ai_engineering:"AI engineering",it_support:"IT support",sre:"SRE",qa:"QA",hr:"HR",c_level:"C-level",middle:"Mid-level",onsite:"On-site",full_time:"Full-time",part_time:"Part-time"}[value]||value.replaceAll("_"," ").replace(/^./,m=>m.toUpperCase()));
let state=null, editId=null, lastPrefs="", lastCards="", busy=false, noticeTimer=null;
let draftId=null, previewId=null, previewSignature=null, previewLoading=false, existingRow=null, selectedCountries=new Set();
function el(tag,cls,text){const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined)node.textContent=text;return node;}
function options(select,opts){select.replaceChildren(...opts.map(([v,t])=>{const o=el("option","",t);o.value=v;return o;}));}
function button(text,fn,{klass="ghost",disabled=false,title=""}={}){const b=el("button",klass,text);b.type="button";b.disabled=disabled;b.title=title;b.onclick=fn;return b;}
function notify(msg,bad=false){clearTimeout(noticeTimer);$("banner").textContent=msg;$("banner").classList.toggle("bad",bad);$("banner").hidden=false;noticeTimer=setTimeout(()=>$("banner").hidden=true,bad?14000:5000);}
function when(ts){return ts?new Date(ts*1000).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"}):"Never";}
function relative(ts,now){if(ts===null||ts===undefined)return "Manual / paused";const delta=Math.ceil((ts-now)/60);if(delta<=0)return "Due now";if(delta<60)return `In ${delta} min`;if(delta<1440)return `In ${Math.floor(delta/60)} hr ${delta%60} min`;return `In ${Math.floor(delta/1440)} days`;}
function num(n){return Number(n||0).toLocaleString();}
function frequencyLabel(x){return (frequency.find(([v])=>v===x)||[])[1]||"Manual";}
async function api(path,method="GET",payload){const options={method,cache:"no-store"};if(method!=="GET"){options.headers={"Content-Type":"application/json","X-Sync-Token":state.token};options.body=JSON.stringify(payload);}const r=await fetch(path,options);const value=await r.json();if(!r.ok)throw Error(value.error||"Request failed.");return value;}
async function refresh(){try{const next=await api("/api/state");state=next;render();}catch(e){if(!state){$("worker-status").textContent="Disconnected";}notify("Cannot reach the manager. Check the Docker container.",true);}}
async function saveSettings(change,msg="Preferences saved.",preview=null){if(!state||busy)return;busy=true;try{const settings=structuredClone(state.settings);change(settings);if(preview)settings.preview_id=preview;await api("/api/settings","PUT",settings);notify(msg);await refresh();return true;}catch(e){notify(e.message,true);if($("editor").open){$("editor-error").textContent=e.message;$("editor-error").hidden=false;}lastPrefs="";lastCards="";render();return false;}finally{busy=false;}}
async function action(action,id){if(!state)return;try{await api("/api/action","POST",{action,id:id||null});notify("Operation queued.");await refresh();}catch(e){notify(e.message,true);}}
function render(){
  if(!state)return;
  const localOrigin=state.frontend_origin || "http://localhost:8090";
  if(/^http:\/\/(localhost|127\.0\.0\.1):[0-9]{1,5}$/.test(localOrigin)) $("open-freehire").href=localOrigin;
  const {settings:s,runtime:r,now,current,queue}=state;
  const active=s.searches.filter(x=>x.enabled);
  $("active-count").textContent=active.length;
  $("active-sub").textContent=`${s.searches.length} configured search${s.searches.length===1?"":"es"}`;
  if(r.catalogue){$("local-count").textContent=num(r.catalogue.open);$("local-sub").textContent=`${num(r.catalogue.closed)} closed in history`;}
  const rate=r.retry_until>now;
  $("worker-status").textContent=rate?"Rate limited":current?"Running":queue.length?"Queued":"Ready";
  $("worker-detail").textContent=rate?`Retry after ${when(r.retry_until)}`:current?current.label:queue.length?`${queue.length} waiting`:"No operation in progress";
  const dues=active.map(x=>r.searches[x.id]?.next_due).filter(x=>x!==null&&x!==undefined);
  const next=dues.length?Math.min(...dues):null;
  $("next-update").textContent=relative(next,now);
  $("next-detail").textContent=next?when(next):"Run manually at any time";
  $("sync-all").disabled=!active.length;
  $("full-all").disabled=!active.length;
  $("queue-count").textContent=current?`${current.action} · ${queue.length} queued`:queue.length?`${queue.length} queued`:"Idle";
  $("queue-count").classList.toggle("active",Boolean(current));
  const result=r.verify_result;
  $("verify-summary").textContent=result?`${num(result.checked)} verified · ${num(result.closed)} confirmed closures`:"Not checked yet";
  $("index-summary").textContent=r.index_pending?"Index update pending":r.last_index?`Updated ${when(r.last_index)}`:r.index_ready?"Existing index retained":"Initial index pending";
  const prefs=JSON.stringify(s);
  if(lastPrefs!==prefs){
    lastPrefs=prefs;
    $("schedule-mode").value=s.mode;$("global-frequency").value=s.interval;$("full-frequency").value=s.full_hours;
    $("global-frequency-row").hidden=s.mode!=="global";$("verify-frequency").value=s.verify_minutes;$("verify-batch").value=s.verify_batch;
  }
  // Update cards only for real state changes, not each polling tick; preserve focus.
  // The due timestamps for unscheduled new searches can shift each poll; avoid rebuilding on those.
  const cardKey=JSON.stringify([s,Object.fromEntries(Object.entries(r.searches).map(([k,v])=>[k,Object.fromEntries(Object.entries(v).filter(([a])=>a!=="next_due"))])),current?.id,current?.action,queue]);
  if(cardKey!==lastCards){lastCards=cardKey;renderSearches();}
  const log=$("current-log");
  log.replaceChildren(...(state.logs.length?state.logs.map(l=>{const x=el("div","log-row");x.append(el("span","log-time",new Date(l.at*1000).toLocaleTimeString()),el("span","",l.message));return x;}):[el("div","empty","Activity will appear here when an operation runs.")]));
  if(!$("activity").hidden)renderHistory();
  if($("editor").open)renderDraftPreview();
}
function formatLocation(filters){
  const values=[];
  if(filters.countries)values.push(filters.countries.split(",").map(x=>countryName(x.trim())).join(", "));
  if(filters.cities)values.push(filters.cities);
  if(filters.regions)values.push(filters.regions);
  if(filters.metros)values.push(filters.metros);
  return values.length?values.join(" or "):"Anywhere";
}
function renderSearches(){
  const s=state.settings, root=$("searches");root.replaceChildren();
  if(!s.searches.length){root.append(el("div","empty","No searches yet. Add one to get started."));return;}
  s.searches.forEach((row,i)=>{
    const info=state.runtime.searches[row.id]||{},card=el("article","search-card");
    const header=el("div","search-title"),heading=el("div");
    heading.append(el("h4","",row.name),el("small","",formatLocation(row.filters)+" · "+(row.filters.posted_within_days?"Last "+row.filters.posted_within_days+" days":"Any posting date")));
    const running=state.current?.id===row.id,queued=state.queue.some(q=>q.id===row.id);
    const badge=el("span",`pill ${row.enabled?"active":""}`,running?"Running":queued?"Queued":row.enabled?"Active":"Paused");
    header.append(heading,badge);card.append(header);
    const stats=el("div","search-summary");
    for(const [label,value] of [["Import limit",num(row.max_results)],["Frequency",frequencyLabel(s.mode==="individual"?row.interval:s.interval)],["Priority",String(i+1)]]){
      const metric=el("div");metric.append(el("span","",label),el("strong","",value));stats.append(metric);
    }card.append(stats);
    if(info.estimate_current&&info.estimate){
      const count=info.estimate.count;
      card.append(el("div",`estimate-label ${count>10000?"warning":""}`,`${num(count)} estimated matches · read up to ${num(Math.min(count,row.max_results))}`));
      if(count>10000){const callout=el("div","limit-callout");callout.append(el("strong","","More than 10,000 matches"),el("p","","Narrow filters or create separate focused searches for different roles, locations or other genuine preferences. Your selected import limit will still be respected."));card.append(callout);}
    }
    const next=el("div","compact-note",`Next update: ${relative(info.next_due,state.now)}`);card.append(next);
    if(info.error)card.append(el("div","editor-error",info.error));
    const actions=el("div","actions search-actions");
    actions.append(button("Edit",()=>openEditor(row)),button(row.enabled?"Pause":"Resume",()=>saveSettings(x=>x.searches.find(y=>y.id===row.id).enabled=!row.enabled)),button("Sync now",()=>action("sync",row.id),{disabled:!row.enabled}));
    actions.append(el("div","spacer"));
    actions.append(button("↑",()=>move(i,-1),{klass:"secondary",disabled:i===0,title:"Move to higher priority"}),button("↓",()=>move(i,1),{klass:"secondary",disabled:i===s.searches.length-1,title:"Move to lower priority"}));card.append(actions);
    const details=el("details"),summary=el("summary","","More");details.append(summary);
    const chips=el("div","chips");for(const [k,v] of Object.entries(row.filters))chips.append(el("span","chip",`${labels[k]||k}: ${v}`));details.append(chips);
    const metadata=el("div","search-meta");
    metadata.append(el("div","",`Last successful import: ${when(info.last_success)}`));
    if(info.result)metadata.append(el("div","",`Last run: ${num(info.result.processed)} listings processed (not necessarily new)`));
    if(s.mode==="individual"){
      const freqRow=el("div","custom-frequency"),sel=el("select");options(sel,frequency);sel.value=row.interval;sel.setAttribute("aria-label",`Update frequency for ${row.name}`);
      sel.onchange=()=>saveSettings(x=>x.searches.find(y=>y.id===row.id).interval=Number(sel.value));freqRow.append(sel);metadata.append(freqRow);
    }
    details.append(metadata);
    const advancedActions=el("div","actions");advancedActions.append(button("Estimate",()=>action("estimate",row.id)),button("Full import",()=>action("full",row.id),{disabled:!row.enabled}));details.append(advancedActions);
    card.append(details);root.append(card);
  });
}
function move(i,d){saveSettings(s=>{[s.searches[i],s.searches[i+d]]=[s.searches[i+d],s.searches[i]];});}
function updateLocation(){
  const mode=$("location-mode").value;
  $("country-field").hidden=!["countries","combined"].includes(mode);
  $("city-field").hidden=!["cities","combined"].includes(mode);
  for(const field of ["regions","metros"])$("search-form").elements.namedItem(field).closest("label").hidden=mode!=="combined";
  $("location-hint").textContent=mode==="combined"?"Locations match EITHER country, city, region or metro. This widens results. Choose specific cities to narrow.":mode==="cities"?"Only selected cities are sent; countries are not added as a broad match.":mode==="countries"?"Multiple countries match any of them.":"No location filter.";
}
function renderCountries(){
  const selected=$("selected-countries");selected.replaceChildren();
  for(const code of Array.from(selectedCountries).sort((a,b)=>countryName(a).localeCompare(countryName(b)))){
    const chip=button(countryName(code)+" ×",()=>{selectedCountries.delete(code);renderCountries();draftChanged();},{klass:"country-chip",title:"Remove "+countryName(code)});selected.append(chip);
  }
  $("search-form").elements.namedItem("countries").value=Array.from(selectedCountries).join(",");
  const q=$("country-search").value.toLowerCase().trim(),root=$("country-options");root.replaceChildren();
  const all=Array.from(new Set([...COUNTRY_CODES,...selectedCountries])).sort((a,b)=>countryName(a).localeCompare(countryName(b)));
  for(const code of all.filter(c=>countryName(c).toLowerCase().includes(q)||c.toLowerCase().includes(q))){
    const label=el("label"),check=el("input");check.type="checkbox";check.checked=selectedCountries.has(code);check.onchange=()=>{check.checked?selectedCountries.add(code):selectedCountries.delete(code);renderCountries();draftChanged();};
    label.append(check,el("span","",countryName(code)+" ("+code+")"));root.append(label);
  }
  if(!root.children.length)root.append(el("p","hint","No matching country."));
}
function setField(name,value){
  const field=$("search-form").elements.namedItem(name);
  if(!field)return;
  if(field.type==="checkbox"){field.checked=value==="true";return;}
  if(field.tagName==="SELECT"&&value&&!Array.from(field.options).some(o=>o.value===value)){
    const option=el("option","",value+" (saved value)");option.value=value;field.append(option);
  }
  field.value=value||"";
}
function openEditor(row){
  if(!state)return;
  editId=row?.id||null;existingRow=row||null;draftId=editId||crypto.randomUUID().replaceAll("-","");previewId=null;previewSignature=null;previewLoading=false;
  $("editor-title").textContent=row?"Edit search":"Add search";$("search-form").reset();
  for(const key of Object.keys(labels))setField(key,row?.filters?.[key]||"");
  $("search-name").value=row?.name||"";
  if(!row){$("posting-age").value="30";setField("salary_currency","EUR");setField("salary_period","year");}
  $("import-limit").value=row?.max_results||2500;
  selectedCountries=new Set((row?.filters?.countries||"").split(",").map(x=>x.trim().toUpperCase()).filter(Boolean));
  const f=row?.filters||{};
  $("location-mode").value=(f.regions||f.metros||(f.countries&&f.cities))?"combined":f.cities?"cities":f.countries?"countries":row?"any":"countries";
  $("country-search").value="";$("country-picker").hidden=true;renderCountries();updateLocation();
  $("more-filters").open=false;$("remove-search").hidden=!row;$("editor-error").hidden=true;
  $("editor").showModal();$("job-keywords").focus();draftChanged();
}
function collectDraft(){
  const form=$("search-form"),filters={},geo=$("location-mode").value;
  for(const k of Object.keys(labels)){
    const field=form.elements.namedItem(k);if(!field)continue;
    if(k==="countries"&&!["countries","combined"].includes(geo))continue;
    if(k==="cities"&&!["cities","combined"].includes(geo))continue;
    if(["regions","metros"].includes(k)&&geo!=="combined")continue;
    const value=field.type==="checkbox"?(field.checked?"true":""):field.value.trim();
    if(value)filters[k]=value;
  }
  if(!filters.salary_min&&!filters.salary_max){
    // Defaults must not accidentally restrict a search to salary-tagged listings.
    if(!existingRow?.filters?.salary_currency)delete filters.salary_currency;
    if(!existingRow?.filters?.salary_period)delete filters.salary_period;
  }else if(!filters.salary_currency)throw Error("Choose a salary currency in More filters.");
  if(!Object.keys(filters).some(k=>!["posted_within_days","open_within_days","salary_currency","salary_period","experience_include_unspecified"].includes(k)))throw Error("Add a role, location, or other focused filter before estimating.");
  if(geo==="cities"&&!filters.cities)throw Error("Choose one or more cities, or select Anywhere.");
  if(geo==="countries"&&!filters.countries)throw Error("Select at least one country, or choose Anywhere.");
  const name=$("search-name").value.trim()||filters.q||prettify(filters.category||"")||formatLocation(filters);
  return {id:draftId,name:name.slice(0,100),filters,max_results:Number($("import-limit").value),enabled:existingRow?.enabled??true,interval:existingRow?.interval??state.settings.interval};
}
function signature(row){return JSON.stringify([row.id,Object.entries(row.filters).sort(([a],[b])=>a.localeCompare(b)),row.max_results]);}
function draftChanged(){
  $("editor-error").hidden=true;
  let row;try{row=collectDraft();}catch(e){row=null;}
  if(!row||previewSignature!==signature(row)){previewId=null;previewSignature=null;previewLoading=false;}
  renderDraftPreview();
}
function renderDraftPreview(){
  const cap=Number($("import-limit").value);
  $("estimate-plan").textContent=`At most ${num(cap)} listings · ${Math.ceil(cap/100)} search requests`;
  let row;try{row=collectDraft();}catch{row=null;}
  const p=previewId?state?.previews?.[previewId]:null;
  const matched=row&&previewSignature===signature(row);
  const oldEstimate=existingRow&&state.runtime.searches[existingRow.id]?.estimate_current&&state.runtime.searches[existingRow.id]?.estimate;
  const sameFilters=row&&existingRow&&JSON.stringify(Object.entries(row.filters).sort())===JSON.stringify(Object.entries(existingRow.filters).sort());
  const estimate=matched&&p?.status==="done"?p.estimate:sameFilters?oldEstimate:null;
  const pending=matched&&(previewLoading||p?.status==="queued"||p?.status==="running");
  $("estimate-draft").disabled=!row||pending;
  $("save-search").disabled=!row||!estimate||pending;
  $("save-paused").disabled=!row;
  $("draft-warning").hidden=!(estimate&&estimate.count>10000);
  $("draft-estimate-count").textContent=estimate?`${num(estimate.count)} estimated matches`:pending?"Estimating…":"Estimate not run";
  $("draft-estimate-detail").textContent=estimate?`This import reads up to ${num(Math.min(estimate.count,cap))} results (${Math.ceil(Math.min(estimate.count,cap)/100)} requests). Live ranking changes and repeated results can reduce the distinct listing count.`:pending?"Queued with the existing worker. This can take a moment.":p?.status==="error"?p.error:"Run an estimate before enabling this search, or save it paused.";
}
$("toggle-countries").onclick=()=>{$("country-picker").hidden=!$("country-picker").hidden;if(!$("country-picker").hidden)$("country-search").focus();};
$("country-done").onclick=()=>$("country-picker").hidden=true;
$("country-search").oninput=renderCountries;
$("location-mode").onchange=()=>{updateLocation();draftChanged();};
$("search-form").addEventListener("input",e=>{if(e.target.id!=="country-search"&&e.target.closest(".country-options")===null)draftChanged();});
$("search-form").addEventListener("change",e=>{if(e.target.id!=="country-search"&&e.target.closest(".country-options")===null)draftChanged();});
$("estimate-draft").onclick=async()=>{
  try{
    const row=collectDraft(),sig=signature(row);previewSignature=sig;previewId=null;previewLoading=true;renderDraftPreview();
    const res=await api("/api/preview","POST",{draft:row});
    if(previewSignature===sig){previewId=res.preview_id;previewLoading=false;await refresh();}
  }catch(e){previewLoading=false;$("editor-error").textContent=e.message;$("editor-error").hidden=false;renderDraftPreview();}
};
async function saveDraft(paused){
  try{
    const row=collectDraft();
    if(!paused&&$("save-search").disabled)return;
    if(paused)row.enabled=false;
    const ok=await saveSettings(s=>{const idx=s.searches.findIndex(x=>x.id===row.id);if(idx>=0)s.searches[idx]=row;else s.searches.push(row);},paused?"Search saved paused.":"Search saved.",previewId);
    if(ok)$("editor").close();
  }catch(e){$("editor-error").textContent=e.message;$("editor-error").hidden=false;}
}
function renderHistory(){
  const root=$("history");root.replaceChildren();
  if(!state.runtime.history.length){root.append(el("p","empty","No activity recorded yet."));return;}
  const kinds={sync:"Search update",full:"Full import",estimate:"Estimate",preview:"Search preview",verify:"Availability check",index:"Search index"};
  for(const h of state.runtime.history){
    const row=el("div","history-row"),left=el("div");left.append(el("strong","",`${kinds[h.action]||h.action} · ${h.label}`),el("p","",`${when(h.at)} · ${h.duration}s`));
    if(h.error)left.append(el("p","error",h.error));
    else if(h.result){const bits=[];if(h.result.processed!==undefined)bits.push(`${num(h.result.processed)} processed`);if(h.result.pagination)bits.push(`${num(h.result.pagination.rows)} rows, ${num(h.result.pagination.duplicates)} repeats`);if(h.result.estimate!==undefined)bits.push(`${num(h.result.estimate)} matching`);if(h.result.closed!==undefined)bits.push(`${h.result.checked} checked, ${h.result.closed} closed, ${h.result.unavailable} unavailable`);if(bits.length)left.append(el("p","",bits.join(" · ")));}
    row.append(left,el("span",`pill ${h.error?"error":"active"}`,h.error?"Failed":"Completed"));root.append(row);
  }
}
for(const [id,values] of Object.entries(closedOptions)){options($(id),[["","Any"],...values.split(" ").map(v=>[v,prettify(v)])]);}
options($("global-frequency"),frequency);options($("full-frequency"),reconciliation);options($("verify-frequency"),verification);
$("schedule-mode").onchange=()=>saveSettings(s=>s.mode=$("schedule-mode").value);$("global-frequency").onchange=()=>saveSettings(s=>s.interval=Number($("global-frequency").value));$("full-frequency").onchange=()=>saveSettings(s=>s.full_hours=Number($("full-frequency").value));$("verify-frequency").onchange=()=>saveSettings(s=>s.verify_minutes=Number($("verify-frequency").value));$("verify-batch").onchange=()=>saveSettings(s=>s.verify_batch=Number($("verify-batch").value));
$("sync-all").onclick=()=>action("sync");$("full-all").onclick=()=>action("full");$("verify-now").onclick=()=>action("verify");$("add-search").onclick=()=>openEditor(null);
for(const id of ["cancel-top","cancel-editor"])$(id).onclick=()=>$("editor").close();
$("search-form").onsubmit=e=>{e.preventDefault();saveDraft(false);};
$("save-paused").onclick=()=>saveDraft(true);
$("remove-search").onclick=async()=>{if(!confirm("Remove this search? Previously imported jobs and application history will remain."))return;if(await saveSettings(s=>s.searches=s.searches.filter(x=>x.id!==editId),"Search removed."))$("editor").close();};
for(const tab of document.querySelectorAll(".tab"))tab.onclick=()=>{for(const t of document.querySelectorAll(".tab"))t.classList.toggle("selected",t===tab);for(const p of document.querySelectorAll(".page"))p.hidden=p.id!==tab.dataset.page;if(tab.dataset.page==="activity"&&state)renderHistory();};
$("export-settings").onclick=()=>{if(!state)return;const url=URL.createObjectURL(new Blob([JSON.stringify(state.settings,null,2)],{type:"application/json"})),a=document.createElement("a");a.href=url;a.download="freehire-personal-searches.json";a.click();URL.revokeObjectURL(url);};
$("import-settings").onclick=()=>$("import-file").click();$("import-file").onchange=async e=>{const file=e.target.files[0];if(!file)return;try{if(file.size>100000)throw Error("Preferences file too large.");const data=JSON.parse(await file.text());if(confirm("Replace current search preferences? Imported jobs will remain.")){await saveSettings(s=>{for(const k of Object.keys(s))s[k]=data[k];},"Preferences imported.");}}catch(err){notify(err.message,true);}finally{e.target.value="";}};
refresh();setInterval(()=>{if(!busy)refresh();},3000);
