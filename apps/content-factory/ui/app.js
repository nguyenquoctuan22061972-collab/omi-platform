/* Optional deployment config; URLs contain no credentials. */
const CFG=window.CF_CONFIG||{};
const $=id=>document.getElementById(id);
let accessToken="",refreshToken="",authBase=CFG.authBaseUrl||location.origin,apiBase=CFG.apiBaseUrl||location.origin;
let workspaces=[],items=[],selected=null,currentRenderJobId="";
$("auth-base").value=authBase;$("api-base").value=apiBase;
function note(message){const n=$("notice");n.textContent=message;n.style.display="block";clearTimeout(note.t);note.t=setTimeout(()=>n.style.display="none",3200)}
function newIdempotencyKey(){return (window.crypto&&crypto.randomUUID)?crypto.randomUUID():("cf-"+Date.now()+"-"+Math.random().toString(16).slice(2))}
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
async function request(url,options={},retry=true){
  const headers=Object.assign({"Content-Type":"application/json"},options.headers||{});
  if(accessToken)headers.Authorization="Bearer "+accessToken;
  let response=await fetch(url,Object.assign({},options,{headers}));
  if(response.status===401&&refreshToken&&retry){
    const rr=await fetch(authBase+"/auth/refresh",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({refresh_token:refreshToken})});
    if(rr.ok){const d=await rr.json();accessToken=d.access_token||"";refreshToken=d.refresh_token||refreshToken;return request(url,options,false)}
  }
  const data=await response.json().catch(()=>({error:{message:"Invalid server response"}}));
  if(!response.ok)throw new Error(data.error?.message||data.error?.code||("HTTP "+response.status));
  return data;
}
async function signIn(){
  authBase=$("auth-base").value.trim().replace(/\/$/,"");apiBase=$("api-base").value.trim().replace(/\/$/,"");
  $("login-error").textContent="";
  try{
    const r=await fetch(authBase+"/auth/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({username:$("username").value,password:$("password").value})});
    const d=await r.json();if(!r.ok)throw new Error(d.error||"Login failed");
    accessToken=d.access_token||"";refreshToken=d.refresh_token||"";
    if(!accessToken)throw new Error("Auth service did not return an access token");
    await loadAll();$("login").hidden=true;$("logout").hidden=false;$("connection").textContent="AFFOS CONNECTED";$("connection").classList.add("good");
    note("Connected to AFFOS Runtime.");
  }catch(e){accessToken="";refreshToken="";$("login-error").textContent=e.message}
}
function showPage(name){document.querySelectorAll(".page").forEach(p=>p.classList.toggle("active",p.id==="page-"+name));document.querySelectorAll(".nav button").forEach(b=>b.classList.toggle("active",b.dataset.page===name))}
async function loadAll(){
  const [w,i,h]=await Promise.all([
    request(apiBase+"/affos/content/v1/workspaces"),
    request(apiBase+"/affos/content/v1/items"),
    request(apiBase+"/affos/content/v1/health")
  ]);
  workspaces=w.data.items||[];items=i.data.items||[];
  $("health").textContent=JSON.stringify(h.data,null,2);
  $("stat-workspaces").textContent=workspaces.length;$("stat-items").textContent=items.length;
  $("stat-approved").textContent=items.filter(x=>x.status==="approved_for_publish").length;
  renderWorkspaces();renderItems();
}
function renderWorkspaces(){
  $("workspace-list").innerHTML=workspaces.length?workspaces.map(w=>'<div style="padding:10px 0;border-bottom:1px solid var(--line)"><strong>'+esc(w.name)+'</strong><div class="muted">'+esc(w.market)+' · '+esc(w.language)+' · '+esc(w.niche)+'</div></div>').join(""):"No workspaces yet.";
  $("item-workspace").innerHTML='<option value="">Select workspace</option>'+workspaces.map(w=>'<option value="'+esc(w.id)+'">'+esc(w.name)+' · '+esc(w.market)+'</option>').join("");
}
function renderItems(){
  $("content-rows").innerHTML=items.length?items.map(x=>'<tr><td><span class="rowtitle">'+esc(x.title)+'</span><div class="muted">'+esc(x.idea).slice(0,80)+'</div></td><td>'+esc(x.market)+'</td><td>'+esc(x.format)+'</td><td><span class="status">'+esc(x.status)+'</span></td><td>'+esc(x.version)+'</td><td><button data-open="'+esc(x.id)+'">Open</button></td></tr>').join(""):'<tr><td colspan="6" class="muted">No content items yet.</td></tr>';
  document.querySelectorAll("[data-open]").forEach(b=>b.addEventListener("click",()=>selectItem(b.dataset.open)));
}
async function selectItem(id){
  try{const r=await request(apiBase+"/affos/content/v1/items/"+encodeURIComponent(id));selected=r.data;currentRenderJobId="";$("check-render").disabled=true;
    $("selected-meta").textContent=selected.title+" · "+selected.status+" · v"+selected.version;
    $("script").value=selected.script||"";const research=(selected.provenance||{}).research||{};$("research-notes").value=research.notes||"";$("research-sources").value=(research.sources||[]).map(x=>x.url).join("\n");$("save-research").disabled=false;$("save-script").disabled=false;$("plan-script").disabled=false;
    const scenes=(selected.production_package||{}).scenes||[];$("manifest").value=JSON.stringify({scenes},null,2);
    $("validate-manifest").disabled=false;$("run-qa").disabled=!(selected.script&&scenes.length);$("approve").disabled=selected.status!=="qa_passed";$("publish-plan").disabled=selected.status!=="approved_for_publish";$("render").disabled=!scenes.length;
    $("governance-result").textContent=JSON.stringify({status:selected.status,qa_report:selected.qa_report,approval:selected.approval},null,2);
    showPage("studio");
  }catch(e){note(e.message)}
}
async function createWorkspace(){
  try{const r=await request(apiBase+"/affos/content/v1/workspaces",{method:"POST",body:JSON.stringify({name:$("ws-name").value,market:$("ws-market").value.toUpperCase(),language:$("ws-language").value,niche:$("ws-niche").value,brand_voice:$("ws-voice").value})});
    note("Workspace created.");await loadAll();showPage("studio");$("item-workspace").value=r.data.id;
  }catch(e){note(e.message)}
}
async function createItem(){
  try{const r=await request(apiBase+"/affos/content/v1/items",{method:"POST",body:JSON.stringify({workspace_id:$("item-workspace").value,title:$("item-title").value,idea:$("item-idea").value,format:$("item-format").value,target_duration_s:Number($("item-duration").value||0)})});
    note("Content package created.");await loadAll();await selectItem(r.data.id);
  }catch(e){note(e.message)}
}
async function saveResearch(){
  if(!selected)return;
  const notes=$("research-notes").value;
  const sources=$("research-sources").value.split("\n").map(x=>x.trim()).filter(Boolean).map(url=>({url}));
  try{
    const r=await request(apiBase+"/affos/content/v1/items/"+selected.id+"/research",{method:"POST",body:JSON.stringify({notes,sources})});
    selected=r.data.item;await loadAll();$("selected-meta").textContent=selected.title+" · "+selected.status+" · v"+selected.version;
    $("manifest").value=JSON.stringify({scenes:[]},null,2);$("render").disabled=true;$("run-qa").disabled=true;$("approve").disabled=true;$("publish-plan").disabled=true;
    $("result").textContent=JSON.stringify(r.data.research,null,2)+"\n\n"+r.warnings.join("\n");
    note("Research notes and references saved. No URLs were fetched.");
  }catch(e){note(e.message)}
}
async function saveScript(){
  if(!selected)return;try{const r=await request(apiBase+"/affos/content/v1/items/"+selected.id,{method:"PATCH",body:JSON.stringify({version:selected.version,script:$("script").value})});
    selected=r.data;note("Draft saved. Existing production manifest and QA were invalidated.");$("manifest").value=JSON.stringify({scenes:[]},null,2);$("render").disabled=true;$("run-qa").disabled=true;$("approve").disabled=true;$("publish-plan").disabled=true;await loadAll();$("selected-meta").textContent=selected.title+" · "+selected.status+" · v"+selected.version;
  }catch(e){note(e.message)}
}
async function planScript(){
  if(!selected)return;try{const r=await request(apiBase+"/affos/content/v1/items/"+selected.id+"/generate-script",{method:"POST",body:"{}",headers:{"Idempotency-Key":newIdempotencyKey()}});
    $("result").textContent=JSON.stringify(r.data,null,2)+"\n\n"+r.warnings.join("\n");note("Prompt plan prepared; no model was called.");
  }catch(e){note(e.message)}
}
async function validateManifest(){
  if(!selected)return;try{const m=JSON.parse($("manifest").value);const r=await request(apiBase+"/affos/content/v1/items/"+selected.id+"/production-package",{method:"POST",body:JSON.stringify(m)});
    selected=r.data.item;$("render").disabled=false;$("run-qa").disabled=!(selected.script&&r.data.manifest.scenes.length);$("approve").disabled=true;$("publish-plan").disabled=true;$("result").textContent=JSON.stringify(r.data.manifest,null,2);note("Production manifest validated (dry-run).");await loadAll();
  }catch(e){note(e.message)}
}
async function runQA(){
  if(!selected)return;const gates={originality_reviewed:"qa-originality",fact_check_passed:"qa-fact",rights_cleared:"qa-rights",ai_disclosure_reviewed:"qa-disclosure",technical_reviewed:"qa-technical"};
  const body={};Object.entries(gates).forEach(([k,id])=>body[k]=$(id).checked);
  try{const r=await request(apiBase+"/affos/content/v1/items/"+selected.id+"/qa",{method:"POST",body:JSON.stringify(body)});
    selected=r.data.item;$("governance-result").textContent=JSON.stringify(r.data.qa_report,null,2);$("approve").disabled=r.data.qa_report.status!=="passed";$("publish-plan").disabled=true;await loadAll();note("QA state: "+r.status);
  }catch(e){note(e.message)}
}
async function approve(){
  if(!selected)return;try{const r=await request(apiBase+"/affos/content/v1/items/"+selected.id+"/approve",{method:"POST",body:"{}"});
    selected=r.data;$("governance-result").textContent=JSON.stringify({status:selected.status,approval:selected.approval},null,2);$("publish-plan").disabled=false;await loadAll();note("Approval recorded.");
  }catch(e){note(e.message)}
}
async function publishPlan(){
  if(!selected)return;try{const r=await request(apiBase+"/affos/content/v1/items/"+selected.id+"/publish-plan",{method:"POST",body:"{}",headers:{"Idempotency-Key":newIdempotencyKey()}});
    $("governance-result").textContent=JSON.stringify(r.data,null,2)+"\n\n"+r.warnings.join("\n");note("Dry-run plan created. Nothing was uploaded.");
  }catch(e){note(e.message)}
}
async function submitRender(){
  if(!selected)return;
  try{
    const r=await request(apiBase+"/affos/content/v1/items/"+selected.id+"/render",{method:"POST",body:"{}",headers:{"Idempotency-Key":newIdempotencyKey()}});
    currentRenderJobId=r.data.job.id;$("check-render").disabled=false;
    $("result").textContent=JSON.stringify(r.data,null,2)+"\\n\\n"+r.warnings.join("\\n");
    note("Mock render submitted. No paid/live render occurred.");
  }catch(e){$("result").textContent=e.message;note(e.message)}
}
async function checkRenderStatus(){
  if(!currentRenderJobId)return;
  try{
    const r=await request(apiBase+"/affos/content/v1/renders/"+encodeURIComponent(currentRenderJobId));
    $("result").textContent=JSON.stringify(r.data,null,2)+"\\n\\n"+r.warnings.join("\\n");
    note("Render status refreshed.");
  }catch(e){$("result").textContent=e.message;note(e.message)}
}
async function signOut(){
  try{if(refreshToken)await fetch(authBase+"/auth/logout",{method:"POST",headers:{"Content-Type":"application/json","Authorization":"Bearer "+accessToken},body:JSON.stringify({refresh_token:refreshToken})})}catch(e){}
  accessToken="";refreshToken="";selected=null;$("login").hidden=false;$("logout").hidden=true;$("connection").textContent="NOT CONNECTED";$("connection").classList.remove("good");$("health").textContent="Sign in to inspect runtime readiness.";
}
document.querySelectorAll(".nav button").forEach(b=>b.addEventListener("click",()=>showPage(b.dataset.page)));
document.querySelectorAll("[data-goto]").forEach(b=>b.addEventListener("click",()=>showPage(b.dataset.goto)));
$("login-button").addEventListener("click",signIn);$("password").addEventListener("keydown",e=>{if(e.key==="Enter")signIn()});
$("logout").addEventListener("click",signOut);$("create-workspace").addEventListener("click",createWorkspace);
$("create-item").addEventListener("click",createItem);$("save-research").addEventListener("click",saveResearch);$("save-script").addEventListener("click",saveScript);
$("plan-script").addEventListener("click",planScript);$("validate-manifest").addEventListener("click",validateManifest);
$("run-qa").addEventListener("click",runQA);$("approve").addEventListener("click",approve);
$("publish-plan").addEventListener("click",publishPlan);$("render").addEventListener("click",submitRender);$("check-render").addEventListener("click",checkRenderStatus);
$("refresh").addEventListener("click",()=>loadAll().then(()=>note("Data refreshed.")).catch(e=>note(e.message)));
