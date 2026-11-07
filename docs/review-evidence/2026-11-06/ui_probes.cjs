const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const root = path.resolve(__dirname, '../../..');
const fromProject = createRequire(path.join(root, 'package.json'));
const esbuild = fromProject('esbuild');
const vue = fromProject('vue');
const compiler = fromProject('@vue/compiler-sfc');
const {renderToString} = fromProject('@vue/server-renderer');
function load(source, req=fromProject) {
  const m={exports:{}};
  const js=esbuild.transformSync(source,{loader:'ts',format:'cjs'}).code;
  new Function('require','module','exports',js)(req,m,m.exports);
  return m.exports;
}
(async()=>{
  const output={};
  const source=fs.readFileSync(path.join(root,'apps/user-web/src/components/workspace/QuestionForm.vue'),'utf8');
  const sfc=compiler.parse(source);
  const compiled=compiler.compileScript(sfc.descriptor,{id:'review',inlineTemplate:true});
  const component=load(compiled.content,(id)=>id.endsWith('/stores/chat')?{useChatStore:()=>({submittedQuestions:{},stopping:false,submitAnswer:async()=>true,stopConversation:async()=>{}})}:fromProject(id)).default;
  const html=await renderToString(vue.createSSRApp(component,{question:{question_id:'synthetic',kind:'confirmation',question:'Synthetic confirmation?',options:null,status:'open'}}));
  if(!html.includes('<textarea')||html.includes('type="radio"'))throw Error('confirmation branch changed');
  output['01_confirmation_render']={textarea:html.includes('<textarea'),radio:html.includes('type="radio"'),confirm_reject_buttons:html.includes('>确认<')||html.includes('>拒绝<')};
  const usage=fs.readFileSync(path.join(root,'apps/admin-web/src/views/UsageView.vue'),'utf8');
  const amount=usage.slice(usage.indexOf('function amountText('),usage.indexOf('/** 计价单位'));
  const fns=load(amount+'\nexport {amountText,summaryText}');
  output['05_unknown_cost_display']={row:fns.amountText({amount:{final:null,known:'0.2',currency:'USD'}}),summary:fns.summaryText({final:null,known:null})};
  if(!output['05_unknown_cost_display'].summary.includes('≥ 0'))throw Error('summary behavior changed');
  const viewport=load(fs.readFileSync(path.join(root,'packages/ui/src/viewport.ts'),'utf8'));
  const widths=[1280,1024,900,768,700,390,1280];
  const actual=widths.map(width=>({width,name:viewport.viewportName(width)}));
  const expected=['wide','desktop','tablet','tablet','mobile','mobile','wide'];
  if(actual.some((x,i)=>x.name!==expected[i]))throw Error('breakpoint behavior mismatch');
  output['20_breakpoint_function']=actual;
  fs.writeFileSync(path.join(__dirname,'ui-probe-results.json'),JSON.stringify(output,null,2));
  console.log(JSON.stringify(output,null,2));
})().catch(e=>{console.error(e);process.exitCode=1});
