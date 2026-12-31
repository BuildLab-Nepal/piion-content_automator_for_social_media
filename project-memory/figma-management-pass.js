// Figma use_figma plugin input. Resume only when the Figma MCP quota permits.

const fonts = {regular:{family:"Inter",style:"Regular"}, medium:{family:"Inter",style:"Medium"}, semi:{family:"Inter",style:"Semi Bold"}, bold:{family:"Inter",style:"Bold"}};
await Promise.all(Object.values(fonts).map(font => figma.loadFontAsync(font)));
const page = figma.currentPage;
const screenNames = ["Templates","HTML template editor","Template preview","Media Library","Calendar","Automation","Edit automation rule","Analytics","Integrations","Connect social account","Settings"];
if (page.children.some(n => n.type === "FRAME" && screenNames.includes(n.name))) {
  return {status:"already exists",frames:page.children.filter(n=>screenNames.includes(n.name)).map(n=>({name:n.name,id:n.id}))};
}
const blue="282EFE", ink="151C30", muted="526079", canvas="F5F7FC", border="DFE4EE", white="FFFFFF", tint="EDEEFF";
const createdNodeIds=[], screens={}, links=[];
function solid(hex){return [{type:"SOLID",color:{r:parseInt(hex.slice(0,2),16)/255,g:parseInt(hex.slice(2,4),16)/255,b:parseInt(hex.slice(4,6),16)/255}}];}
function mark(node,name,parent){createdNodeIds.push(node.id);node.name=name;if(parent)parent.appendChild(node);return node;}
function frame(parent,name,w,h,opts={}){
  const {dir="VERTICAL",gap=0,pad=0,fill=null,radius=0,stroke=null,align="MIN",spread=false}=opts;
  const n=mark(figma.createAutoLayout(dir),name,parent);
  n.resize(w,h??1);
  n.itemSpacing=gap;
  n.paddingLeft=n.paddingRight=n.paddingTop=n.paddingBottom=pad;
  n.counterAxisAlignItems=align;
  if(h===null)n.primaryAxisSizingMode=dir==="VERTICAL"?"AUTO":"FIXED";
  if(h===null && dir==="HORIZONTAL")n.counterAxisSizingMode="AUTO";
  if(spread)n.primaryAxisAlignItems="SPACE_BETWEEN";
  n.fills=fill?solid(fill):[];
  n.cornerRadius=radius;
  if(stroke)n.strokes=solid(stroke);
  return n;
}
function textNode(parent,value,size=14,weight="regular",color=ink,width=0){
  const n=mark(figma.createText(),value.split("\n")[0].slice(0,72),parent);
  n.fontName=fonts[weight];
  n.fontSize=size;
  n.lineHeight={unit:"PIXELS",value:Math.ceil(size*1.46)};
  n.fills=solid(color);
  n.characters=value;
  if(width){n.textAutoResize="HEIGHT";n.resize(width,n.height);}
  return n;
}
function line(parent,w){return frame(parent,"Divider",w,1,{fill:border});}
function card(parent,name,w,h,gap=14,pad=20){return frame(parent,name,w,h,{fill:white,stroke:border,radius:14,gap,pad});}
function connect(node,target){links.push({nodeId:node.id,target});return node;}
async function library(id,key){
  const existing=await figma.getNodeByIdAsync(id);
  return existing?.type==="COMPONENT_SET"?existing:await figma.importComponentSetByKeyAsync(key);
}
const [buttonSet,tagSet,inputSet]=await Promise.all([
  library("2:56","cc8b558dc7d9684011b6b99ce8e6509399bc836b"),
  library("2:190","0fcd16616b41884b21451ffa4a2fc98a03093b49"),
  library("2:262","c28150b04d333d34ed9d2b77abd9f2f54e1a878a")
]);
function instance(parent,set,variant,name,props){
  const source=set.children.find(n=>n.type==="COMPONENT"&&n.name===variant);
  if(!source)throw Error("Missing variant "+variant);
  const n=mark(source.createInstance(),name,parent);n.setProperties(props);return n;
}
const mainButton=await figma.getNodeByIdAsync("3:299");
if(mainButton?.type!=="COMPONENT")throw Error("Existing primary button missing");
const labelKey=Object.keys(mainButton.componentPropertyDefinitions).find(k=>k.startsWith("Label#"));
if(!labelKey)throw Error("Existing primary label missing");
function button(parent,label,primary,target){
  const n=primary?mark(mainButton.createInstance(),label,parent):instance(parent,buttonSet,"Variant=Neutral, State=Default, Size=Medium",label,{"Label#2:0":label,"Has Icon End#4:64":false,"Has Icon Start#4:128":false});
  if(primary)n.setProperties({[labelKey]:label});
  if(target)connect(n,target);
  return n;
}
function badge(parent,label,kind="Brand"){
  if(["Brand","Positive","Danger","Neutral"].includes(kind)){
    const candidate="Scheme="+kind+", State=Default, Variant=Secondary";
    if(tagSet.children.some(n=>n.type==="COMPONENT"&&n.name===candidate))
      return instance(parent,tagSet,candidate,label,{"Label#9765:0":label,"Removable#147:0":false});
  }
  const n=frame(parent,label,145,28,{dir:"HORIZONTAL",pad:6,fill:"FFF2D5",radius:6,align:"CENTER"});
  textNode(n,label,12,"semi","694500");return n;
}
function input(parent,label,value,w){
  const n=instance(parent,inputSet,"State=Default, Value Type=Default",label,{"Has Label#57:0":true,"Has Description#611:20":false,"Has Error#72:6":false,"Label#280:41":label,"Value#630:14":value});
  n.resize(w,n.height);return n;
}
const nav=["Overview","Projects","Sources & papers","Content Inbox","Content Studio","Templates","Media Library","Approval Queue","Calendar","Publishing","Automation","Analytics","Integrations","Settings"].map(label=>[label]);
function shell(name,section,index){
  const root=frame(page,name,1280,820,{dir:"HORIZONTAL",fill:canvas});
  root.clipsContent=true;root.x=60+((index%3)*1340);root.y=2850+Math.floor(index/3)*880;screens[name]=root;
  const side=frame(root,"Workspace navigation",222,820,{fill:"10182E",pad:16,gap:16});
  const lockup=frame(side,"Product",190,49,{dir:"HORIZONTAL",gap:11,align:"CENTER"});
  const logo=frame(lockup,"Social Studio mark",34,34,{dir:"HORIZONTAL",fill:"464BFF",radius:10,align:"CENTER",pad:10});
  textNode(logo,"S",16,"bold",white);
  textNode(lockup,"Social Studio",17,"bold",white);
  const brand=frame(side,"Current workspace",190,63,{fill:"202A44",radius:10,pad:10,gap:1});
  textNode(brand,"biiQuiz",15,"semi",white);
  textNode(brand,"BuildLab workspace",11,"medium","AEBBDD");
  if(name!=="Projects")connect(brand,"Projects");
  textNode(side,"WORKSPACE",10,"bold","AEBBDD");
  const menu=frame(side,"Workflow navigation",190,null,{gap:3});
  for(const [label] of nav){
    const active=label===section,n=frame(menu,label,190,32,{dir:"HORIZONTAL",fill:active?"283366":null,radius:8,pad:10,align:"CENTER",gap:9});
    const dot=frame(n,"Navigation marker",5,5,{fill:active?"999EFF":"7284AC",radius:3});
    textNode(n,label,13,active?"semi":"medium",active?white:"CDD6EE");
    if(label!==name)connect(n,label);
  }
  const space=frame(side,"Spacer",190,16);
  textNode(side,"biiQuiz  /  Social publishing",11,"medium","AEBBDD");
  const work=frame(root,"Main workspace",1058,820);
  const top=frame(work,"Workspace bar",1058,61,{dir:"HORIZONTAL",fill:white,stroke:border,pad:25,align:"CENTER",spread:true});
  textNode(top,"Workspace  /  "+section,12,"medium",muted);
  const initials=frame(top,"Workspace avatar",32,32,{dir:"HORIZONTAL",fill:tint,radius:16,pad:8,align:"CENTER"});
  textNode(initials,"BQ",11,"bold","2428B6");
  return frame(work,name+" content",1058,759,{pad:28,gap:18});
}
function heading(parent,title,desc,action){
  const r=frame(parent,"Page heading",1002,83,{dir:"HORIZONTAL",align:"CENTER",spread:true});
  const a=frame(r,"Page title and description",745,null,{gap:2});
  textNode(a,title,34,"bold");
  textNode(a,desc,14,"regular",muted);
  if(action)action(r);
}
function field(parent,label,value,w){
  const c=frame(parent,label,w,null,{gap:4});
  textNode(c,label,11,"semi",muted);
  textNode(c,value,14,"medium",ink,w);
  return c;
}
function step(parent,active){
  const trail=frame(parent,"Workflow progress",1002,36,{dir:"HORIZONTAL",gap:16,align:"CENTER"});
  ["Draft","Review","Schedule"].forEach((name,i)=>{
    const n=frame(trail,name,111,32,{dir:"HORIZONTAL",gap:7,pad:7,align:"CENTER",radius:6,fill:i===active?tint:null});
    textNode(n,String(i+1).padStart(2,"0"),11,"bold",i===active?blue:muted);
    textNode(n,name,13,i===active?"bold":"medium",i===active?"2125BC":muted);
  });
}
function artwork(parent){
  const a=frame(parent,"biiQuiz sample square post",288,288,{fill:blue,pad:23,gap:10,radius:10,spread:true});
  textNode(a,"biiQuiz  /  EDUCATION INSIGHTS",11,"bold",white);
  textNode(a,"The future of\ndigital learning.",31,"bold",white,242);
  textNode(a,"biiquiz.com",12,"semi",white);
}
function columns(parent){
  return frame(parent,"Two-column workspace",1002,null,{dir:"HORIZONTAL",gap:18});
}
function table(parent,name,headers,widths,rows){
  const grid=card(parent,name,1002,null,0,0);grid.clipsContent=true;
  const height=48;
  const h=frame(grid,"Column headings",1000,height,{dir:"HORIZONTAL",fill:"F0F2F8",pad:16,align:"CENTER"});
  headers.forEach((v,i)=>textNode(h,v,12,"semi",muted,widths[i]));
  for(const [index,row] of rows.entries()){
    line(grid,1000);
    const r=frame(grid,row[0],1000,62,{dir:"HORIZONTAL",pad:16,align:"CENTER",fill:index===0?"F8F8FF":white});
    row.forEach((v,i)=>{
      const c=frame(r,headers[i],widths[i],40,{dir:"HORIZONTAL",align:"CENTER"});
      if(Array.isArray(v))badge(c,v[0],v[1]);
      else textNode(c,v,13,i===0?"semi":"regular",i===0?ink:muted,widths[i]-8);
    });
  }
  return grid;
}

function management(name,index,description,action,section=name){
  const root=shell(name,section,index);heading(root,name,description,action);return root;
}
function statRow(root,data) {
  const r=frame(root,"Summary",1002,null,{dir:"HORIZONTAL",gap:14});
  data.forEach(([value,label])=>{const c=card(r,label,324,87,2,13);textNode(c,value,24,"bold");textNode(c,label,12,"medium",muted);});
}
function note(root,title,detail,kind="neutral"){
  const n=frame(root,title,1002,null,{fill:kind==="good"?"E7F4ED":tint,radius:9,pad:12,gap:3});
  textNode(n,title,13,"bold",kind==="good"?"1D5D42":"2529A7");
  textNode(n,detail,13,"regular",muted,965);
}

const templates=management("Templates",7,"Manage versioned HTML layouts for project automation.",p=>button(p,"Add HTML template",true,"HTML template editor"));
table(templates,"Template registry",["Template","Format","Version","State"],[343,236,144,225],[
["News & updates","Square · 1080 × 1080","v3",["Available","Positive"]],
["Educational tips","Portrait · 1080 × 1350","v1",["Available","Positive"]],
["Statistics & insights","Landscape · 1200 × 627","v2",["Draft","Brand"]]]);
note(templates,"How templates enter automation","Validate a draft with sample data, activate the tested version, then choose it in an automation rule.");
const ta=frame(templates,"Template actions",1002,44,{dir:"HORIZONTAL",gap:10,align:"CENTER"});
button(ta,"Edit News & updates",false,"HTML template editor");button(ta,"Open automation",false,"Automation");
const html=management("HTML template editor",8,"Test HTML and Jinja variables against fixture data before activating a version.",p=>button(p,"Back to templates",false,"Templates"),"Templates");
const hc=columns(html),he=card(hc,"HTML editor",562,null,12),hv=card(hc,"Preview and validation",422,null,8);
input(he,"Template name","News & updates",520);
const codeBox=frame(he,"Template source editor",520,null,{fill:"171F37",radius:8,pad:13,gap:7});
textNode(codeBox,"HTML  /  Jinja2",12,"semi","BFC9F1");
textNode(codeBox,"<article>\n  <h1>{{ title }}</h1>\n  <p>{{ summary }}</p>\n  <small>{{ source }}</small>\n</article>",14,"medium",white,485);
field(he,"AVAILABLE VARIABLES","title · summary · source · brand_name · primary_color",520);
const ha=frame(he,"Template validation actions",520,42,{dir:"HORIZONTAL",gap:10,align:"CENTER"});
button(ha,"Save draft",false,"Templates");button(ha,"Validate and preview",true,"Template preview");
textNode(hv,"Sample render",17,"bold");artwork(hv);field(hv,"FORMAT","Square · 1080 × 1080",370);
const tp=management("Template preview",9,"News & updates · Draft version 4",null,"Templates");
const tcols=columns(tp),tr=card(tcols,"Rendered sample",430,null,11),tv=card(tcols,"Validation result",554,null,13);
textNode(tr,"Sample render",17,"bold");artwork(tr);
badge(tv,"Validation passed","Positive");
field(tv,"VARIABLES","All required fixture fields were supplied.",510);
field(tv,"OUTPUT","Square image · 1080 × 1080",510);
field(tv,"ACTIVATION","Mark this version available. Existing jobs retain their original template version.",510);
const tva=frame(tv,"Activation actions",510,42,{dir:"HORIZONTAL",gap:10,align:"CENTER"});
button(tva,"Back to editor",false,"HTML template editor");button(tva,"Activate version",true,"Automation");
const assets=management("Media Library",10,"Find approved brand assets, uploaded media, and generated images.");
table(assets,"Project media",["Asset","Type","Origin","Status"],[360,165,250,180],[
["Education technology update","PNG","News & updates · v3",["Ready","Positive"]],
["biiQuiz brand mark","SVG","Project upload",["Ready","Positive"]],
["Study planning demo.mp4","Video","Example upload",["Processing","Brand"]]]);
note(assets,"Media safety","Draft previews use project assets. Video is tracked separately from images and requires a supported destination before scheduling.");
button(assets,"Open Templates",false,"Templates");
const calendar=management("Calendar",11,"Scheduled posts in the workspace time zone · Asia/Kathmandu.",p=>button(p,"View publishing jobs",true,"Publishing"));
const week=card(calendar,"Weekly publishing calendar",1002,290,14,17);
textNode(week,"14–20 December 2026",18,"bold");
const days=frame(week,"Days of the week",965,209,{dir:"HORIZONTAL",gap:8});
["Mon 14","Tue 15","Wed 16","Thu 17","Fri 18","Sat 19","Sun 20"].forEach(day=>{
const d=frame(days,day,131,196,{fill:"F5F7FD",radius:8,pad:8,gap:8});textNode(d,day,12,"bold");
if(day==="Thu 17"){textNode(d,"10:00 NPT",11,"bold",blue);textNode(d,"Education technology update",12,"semi",ink,111);textNode(d,"Facebook · LinkedIn",10,"medium",muted,112);}
});
note(calendar,"Scheduled from an approved revision","The same content appears once in the calendar with its destinations listed. Publishing shows an independent job for each account.");
const automation=management("Automation",12,"Choose how a project's sources become reviewable, branded content.",p=>button(p,"Edit rule",true,"Edit automation rule"));
table(automation,"Project rules",["Rule","Trigger","Template","State"],[298,228,254,172],[
["Education updates","RSS · Every 30 min","News & updates · v3",["Active","Positive"]],
["Paper highlights","Manual after review","Statistics & insights · v2",["Draft","Brand"]]]);
note(automation,"Human approval required","Rules can collect, draft and render automatically. The team approves each revision before posting.");
button(automation,"Manage HTML templates",false,"Templates");
const rule=management("Edit automation rule",13,"Education updates · Project biiQuiz",null,"Automation");
const ruleCols=columns(rule),conf=card(ruleCols,"Rule settings",562,null,12),guard=card(ruleCols,"Review and limits",422,null,14);
input(conf,"Source","Education news feed",510);
input(conf,"Collection frequency","Every 30 minutes",510);
input(conf,"Template version","News & updates · v3",510);
input(conf,"Destinations","Facebook and LinkedIn",510);
textNode(guard,"Publishing safeguards",16,"bold");
field(guard,"APPROVAL","Human approval required",370);
field(guard,"COLLECTION LIMIT","Up to 5 source items per day",370);
field(guard,"DELIVERY LIMIT","Up to 6 posts per destination per day",370);
button(guard,"Save rule",true,"Automation");
button(guard,"Cancel",false,"Automation");
const analytics=management("Analytics",14,"Compare recorded delivery outcomes for the current project.",p=>button(p,"Open publishing history",true,"Publishing"));
statRow(analytics,[["86","Successful deliveries"],["3","Failed deliveries"],["24","Scheduled deliveries"]]);
table(analytics,"Outcomes by account",["Account","Published","Failed","Scheduled"],[359,198,183,211],[
["biiQuiz Facebook Page","48","1","12"],["biiQuiz on LinkedIn","38","2","12"]]);
note(analytics,"Delivery counts","These figures come from publishing attempts. Engagement and reach require platform analytics to be connected.");
const integrations=management("Integrations",15,"Connect project-owned publishing accounts through Composio.",p=>button(p,"Connect account",true,"Connect social account"));
table(integrations,"Publishing connections",["Account","Platform","Connection","Action needed"],[331,175,230,217],[
["biiQuiz Facebook Page","Facebook",["Connected","Positive"],"None"],
["biiQuiz on LinkedIn","LinkedIn",["Expired","Danger"],"Reconnect"]]);
note(integrations,"Project connections","Publishing uses the selected project's authorized account. Disconnecting an account blocks future deliveries until access is restored.");
button(integrations,"Reconnect LinkedIn",false,"Connect social account");
const connectSocial=management("Connect social account",16,"Authorize the account owner to connect a provider to biiQuiz.",null,"Integrations");
const account=card(connectSocial,"Account authorization",1002,null,15);
input(account,"Platform","LinkedIn",520);
field(account,"NEXT STEP","An account owner completes hosted authorization. Social Studio then checks the connection status.",910);
badge(account,"Authorization required","Warning");
button(account,"Return to integrations",false,"Integrations");
const settings=management("Settings",17,"Manage workspace identity, team access, and defaults.",p=>button(p,"Back to projects",false,"Projects"));
const set=columns(settings),brandCard=card(set,"Brand settings",562,null,12),roles=card(set,"Team access",422,null,13);
input(brandCard,"Brand name","biiQuiz",510);input(brandCard,"Primary color","#282EFE",510);
input(brandCard,"Default time zone","Asia/Kathmandu",510);
textNode(roles,"Workspace roles",17,"bold");
field(roles,"ADMIN","Manages project members, configuration, and accounts.",370);
field(roles,"EDITOR","Adds sources, edits content and requests review.",370);
field(roles,"APPROVER","Verifies content and approves the exact revision.",370);
button(roles,"Open integrations",false,"Integrations");
return {createdNodeIds,screens:Object.entries(screens).map(([name,n])=>({name,id:n.id,width:n.width,height:n.height})),links};

