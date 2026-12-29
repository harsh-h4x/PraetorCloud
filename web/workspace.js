"use strict";
(() => {
const $=id=>document.getElementById(id);
let token="", identity=null, selected=null, session=0, offset=0;
const pageSize=20;
const isWriter=()=>identity!==null&&["admin","reviewer"].includes(identity.role);
const say=s=>{$("status").textContent=s};
const setHidden=(id,hidden)=>{$(id).hidden=hidden};
function clearCredential(){$("issuedToken").value="";setHidden("newCredential",true);}
function clearDetail(){selected=null;setHidden("detail",true);$("detailMeta").textContent="";$("report").textContent="";$("summaryCards").replaceChildren();$("decisionInfo").textContent="";$("note").value="";setHidden("decisionForm",true)}
function logout(message="Signed out."){session++;token="";identity=null;offset=0;$("token").value="";$("identity").textContent="";setHidden("identity",true);setHidden("workspace",true);setHidden("login",false);$("history").replaceChildren();$("members").replaceChildren();$("healthCards").replaceChildren();$("retailCards").replaceChildren();$("reviewInput").value="";clearCredential();clearDetail();$("total").textContent="0";$("pending").textContent="0";$("decided").textContent="0";$("label").value="";say(message)}
async function request(path,method="GET",body,expected=session){
 const options={method,credentials:"omit",cache:"no-store",headers:{"Authorization":"Bearer "+token}};
 if(body!==undefined){options.headers["Content-Type"]="application/json";options.body=JSON.stringify(body)}
 const response=await fetch(path,options);
 if(expected!==session)throw new Error("Session ended");
 if(response.status===401){logout("Token invalid or revoked. Sign in again.");throw new Error("Authentication required")}
 if(!response.ok){let data;try{data=await response.json()}catch{}throw new Error(typeof data?.detail==="string"?data.detail:"Request failed ("+response.status+")")}
 const data=response.status===204?null:await response.json();
 if(expected!==session)throw new Error("Session ended");
 return data;
}
function cell(tr,value){const td=document.createElement("td");td.textContent=String(value??"");tr.append(td);return td}
function button(label,handler){const b=document.createElement("button");b.type="button";b.className="secondary";b.textContent=label;b.addEventListener("click",()=>run(handler));return b}
function metric(label,value){const a=document.createElement("article"),span=document.createElement("span"),strong=document.createElement("strong");span.textContent=label;strong.textContent=String(value);a.append(span,strong);return a}
function usd(value){return new Intl.NumberFormat("en-US",{style:"currency",currency:"USD"}).format(Number(value))}
async function history(){const n=session,rows=await request("/api/v1/reviews?limit="+pageSize+"&offset="+offset,"GET",undefined,n);if(n!==session)return;
 $("history").replaceChildren();$("total").textContent=rows.length;$("pending").textContent=rows.filter(r=>!r.decision).length;$("decided").textContent=rows.filter(r=>r.decision).length;
 for(const r of rows){const tr=document.createElement("tr");cell(tr,r.kind==="plan"?"Cost review":"Governance");cell(tr,r.created_at.replace("T"," ").slice(0,19)+" UTC");cell(tr,r.decision==="approve_review"?"Approved review":r.decision==="request_changes"?"Changes requested":"Pending");cell(tr,"").append(button("Open",()=>openReview(r.id)));$("history").append(tr)}
 if(!rows.length){const tr=document.createElement("tr"),td=cell(tr,"No saved reviews on this page.");td.colSpan=4;$("history").append(tr)}
 $("previous").disabled=offset===0;$("next").disabled=rows.length<pageSize;$("pageNumber").textContent="Page "+(Math.floor(offset/pageSize)+1)
}
async function openReview(id){const n=session,r=await request("/api/v1/reviews/"+encodeURIComponent(id),"GET",undefined,n);if(n!==session)return;
 selected=r;setHidden("detail",false);$("detailMeta").textContent="Review "+r.id+" · "+r.created_at;$("report").textContent=JSON.stringify(r,null,2);$("summaryCards").replaceChildren();
 const q=r.report;
 if(r.kind==="plan")$("summaryCards").append(metric("Known new monthly cost",usd(q.known_new_monthly_usd)),metric("Budget",usd(q.budget_monthly_usd)),metric("Review flags",q.flags.length));
 else $("summaryCards").append(metric("Known monthly estimate",usd(q.cost_estimate.known_total_usd)),metric("Missing estimates",q.cost_estimate.missing_estimates),metric("Policy reviews",q.policy_review_count));
 $("decisionInfo").textContent=r.decision?"Recorded decision: "+r.decision.decision+" — "+r.decision.note:r.creator_id===identity.id?"An independent reviewer must decide this record.":"No decision recorded.";
 $("note").value="";setHidden("decisionForm",!(isWriter()&&!r.decision&&r.creator_id!==identity.id));
}
const planFixture={kind:"plan",budget:"100",plan:{resource_changes:[{type:"aws_instance",change:{actions:["create"]}},{type:"aws_db_instance",change:{actions:["delete"]}}]},rates:{aws_instance:"120",aws_db_instance:"35"}};
const controls={owner_assigned:true,backup_configured:true,encryption_documented:true,logging_documented:true};
const res=(local_id,provider,kind,cost,overrides={})=>({local_id,provider,kind,estimated_monthly_usd:cost,controls:{...controls,...overrides}});
const postureFixture={kind:"posture",budget:"100",before:{schema_version:"1",observed_at:"2026-01-01T00:00:00Z",resources:[res("sample-aws","aws","compute","60")]},after:{schema_version:"1",observed_at:"2026-01-02T00:00:00Z",resources:[res("sample-aws","aws","compute","60"),res("sample-azure","azure","database","80",{backup_configured:false}),res("sample-gcp","gcp","storage",null,{logging_documented:null})]}};
function fixture(){$("reviewInput").value=JSON.stringify($("kind").value==="plan"?planFixture:postureFixture,null,2)}
function compareRetail(rows){
 const items=rows.filter(r=>r.latest_attempt?.outcome==="ok"&&r.last_success?.observed_at===r.latest_attempt?.observed_at).map(r=>({name:r.name,amount:r.last_success?.summary?.estimated_monthly_usd})).filter(r=>typeof r.amount==="string"&&/^\d+(?:\.\d{1,2})?$/.test(r.amount)).map(r=>({name:r.name,cents:Math.round(Number(r.amount)*100)})).filter(r=>Number.isSafeInteger(r.cents));
 if(rows.length<2||items.length!==rows.length)return "Refresh every regional quote successfully to compare cached estimates.";
 items.sort((a,b)=>a.cents-b.cents);
 const lowest=items.filter(r=>r.cents===items[0].cents).map(r=>r.name).join(", ");
 return "Lowest cached estimate: "+lowest+" at "+usd(items[0].cents/100)+" per 730-hour month. Range: "+usd((items[items.length-1].cents-items[0].cents)/100)+". Quotes may have different retrieval times; estimates are not actual billing.";
}
async function publicCards(endpoint,container,retail){
 const n=session,rows=await request(endpoint,"GET",undefined,n);if(n!==session)return;
 $(container).replaceChildren();
 if(retail){
  const a=document.createElement("article"),h=document.createElement("h3"),p=document.createElement("p");
  h.textContent="Regional cost comparison";p.textContent=compareRetail(rows);a.append(h,p);
  const download=button("Download retail quote snapshot",()=>{
   const snapshot={schema_version:1,kind:"azure_public_retail_quote_snapshot",exported_at:new Date().toISOString(),assumed_monthly_hours:730,comparison:compareRetail(rows),quotes:rows.map(r=>({preset:r.preset,name:r.name,source:r.source,scope:r.scope,latest_attempt:r.latest_attempt,last_success:r.last_success,next_refresh_at:r.next_refresh_at}))};
   const url=URL.createObjectURL(new Blob([JSON.stringify(snapshot,null,2)],{type:"application/json"}));
   const link=document.createElement("a");link.href=url;link.download="praetor-azure-retail-quotes.json";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);say("Retail quote snapshot downloaded.");
  });
  download.disabled=!rows.some(r=>r.last_success);a.append(download);$(container).append(a)
 }
 for(const r of rows){
  const a=document.createElement("article"),h=document.createElement("h3"),scope=document.createElement("p"),dl=document.createElement("dl"),link=document.createElement("a");
  h.textContent=r.name;scope.textContent=r.scope;link.href=r.source;link.target="_blank";link.rel="noreferrer";link.textContent="Official public source";
  function attr(label,value){const dt=document.createElement("dt"),dd=document.createElement("dd");dt.textContent=label;dd.textContent=String(value??"Not reported");dl.append(dt,dd)}
  const latest=r.latest_attempt,last=r.last_success;
  attr("Latest attempt",latest?latest.observed_at:"Never fetched");
  attr("Fetch outcome",latest?latest.outcome:"No data");
  if(latest?.error)attr("Failure",latest.error);
  if(last){
   attr("Last successful fetch",last.observed_at);
   if(!retail)attr("Source update time",last.summary?.provider_updated_at);
   if(r.provider==="azure")attr("Reported RSS items",last.summary?.reported_feed_items);
   if(r.provider==="github")attr("Provider indicator",last.summary?.reported_status);
   if(retail){attr("Effective price since",last.summary?.effective_start_at);attr("Retail USD/hour",last.summary?.retail_hourly_usd);attr("Estimated USD per 730h month",last.summary?.estimated_monthly_usd);}
   if(latest?.outcome!=="ok")attr("Notice","Showing older successful data; latest fetch failed.");
  }
  if(r.next_refresh_at)attr("Next refresh after",r.next_refresh_at);
  a.append(h,scope,dl,link);
  if(isWriter()){const b=button("Refresh "+r.name,async()=>{b.disabled=true;try{const updated=await request(endpoint+"/"+encodeURIComponent(retail?r.preset:r.provider)+"/refresh","POST",{});await publicCards(endpoint,container,retail);say(updated.latest_attempt?.outcome==="ok"?(retail?"Retail quote refreshed.":"Public feed refreshed."):"Feed unavailable; saved evidence retained.")}finally{b.disabled=false}});a.append(document.createElement("br"),b)}
  $(container).append(a);
 }
}
async function health(){return publicCards("/api/v1/service-health","healthCards",false)}
async function pricing(){return publicCards("/api/v1/retail-prices","retailCards",true)}
async function members(){const n=session,list=await request("/api/v1/members","GET",undefined,n);if(n!==session)return;$("members").replaceChildren();for(const m of list){const tr=document.createElement("tr");cell(tr,m.label);cell(tr,m.role);cell(tr,m.active?"Active":"Revoked");const td=cell(tr,"");if(m.active&&m.id!==identity.id)td.append(button("Revoke "+m.label,async()=>{if(!window.confirm("Revoke this member's token?"))return;await request("/api/v1/members/"+encodeURIComponent(m.id),"DELETE");await members();say("Credential revoked.")}));$("members").append(tr)}}
async function run(task){try{await task()}catch(e){if(identity!==null)say(e.message||"Request failed");else if($("status").textContent==="")say("Sign-in failed.")}}
$("loginForm").addEventListener("submit",e=>{e.preventDefault();const input=$("token").value;$("token").value="";if(!/^[A-Za-z0-9_-]{43,128}$/.test(input)){say("Invalid token format.");return}const n=++session;token=input;say("");run(async()=>{try{const p=await request("/api/v1/me","GET",undefined,n);if(n!==session)return;identity=p;$("identity").textContent=p.label+" · "+p.role+" · "+p.org_id;setHidden("identity",false);setHidden("login",true);setHidden("workspace",false);setHidden("createPanel",!isWriter());setHidden("membersPanel",p.role!=="admin");if(isWriter())fixture();await history();await health();await pricing();if(p.role==="admin")await members();say("Connected.")}catch(e){if(n===session)logout(e.message||"Sign-in failed.")}})});
$("logout").addEventListener("click",()=>logout());
$("fixture").addEventListener("click",fixture);$("kind").addEventListener("change",fixture);
$("refresh").addEventListener("click",()=>run(history));
$("healthReload").addEventListener("click",()=>run(health));
$("retailReload").addEventListener("click",()=>run(pricing));
$("previous").addEventListener("click",()=>{offset=Math.max(0,offset-pageSize);run(history)});
$("next").addEventListener("click",()=>{offset+=pageSize;run(history)});
$("createForm").addEventListener("submit",e=>{e.preventDefault();run(async()=>{let data;try{data=JSON.parse($("reviewInput").value)}catch{throw new Error("Invalid JSON")}if(data?.kind!==$("kind").value)throw new Error("Input kind must match selected workflow");const r=await request("/api/v1/reviews","POST",data);offset=0;await history();await openReview(r.id);say("Review saved.")})});
$("decisionForm").addEventListener("submit",e=>{e.preventDefault();run(async()=>{if(!selected)return;const id=selected.id;await request("/api/v1/reviews/"+encodeURIComponent(id)+"/decision","POST",{decision:$("decision").value,note:$("note").value});await history();await openReview(id);say("Decision recorded.")})});
$("export").addEventListener("click",()=>run(async()=>{if(!selected)return;const id=selected.id;const report=await request("/api/v1/reviews/"+encodeURIComponent(id)+"/export");const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=url;a.download="praetor-review-"+id+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);say("Evidence exported.")}));
$("memberForm").addEventListener("submit",e=>{e.preventDefault();run(async()=>{clearCredential();const m=await request("/api/v1/members","POST",{label:$("label").value,role:$("role").value});$("issuedToken").value=m.token;setHidden("newCredential",false);$("label").value="";await members();say("Credential issued. Store it securely and clear the display.")})});
$("clearToken").addEventListener("click",clearCredential);
window.addEventListener("pagehide",()=>logout(""));
})();
