import { readFile, writeFile, mkdir } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { createSignalFixture } from './signal-fixture.mjs'

const dist = process.env.DIST
const out = process.env.PREVIEW_OUTPUT
if (!dist || !out) throw new Error('DIST and PREVIEW_OUTPUT are required')
let html = await readFile(join(dist, 'index.html'), 'utf8')
const js = html.match(/src="(\/assets\/[^\"]+\.js)"/)[1]
const css = html.match(/href="(\/assets\/[^\"]+\.css)"/)[1]
const code = (await readFile(join(dist, js), 'utf8'))
  .replaceAll('mss-api-token', 'steward-motion-preview-token')
  .replaceAll('</script', '<\\/script')
const data = JSON.stringify(createSignalFixture()).replaceAll('<', '\\u003c')
const boot = `<script>
localStorage.setItem('steward-motion-preview-token','isolated-demo');
const fixture=${data};
window.fetch=async(input,init={})=>{
  const path=new URL(typeof input==='string'?input:input.url,location.href).pathname;
  const method=(init.method||'GET').toUpperCase();
  let value;
  if(method!=='GET'){
    const id=decodeURIComponent(path.split('/').at(-2)||'');
    value=path.endsWith('/delete')?{id,deleted:true}:path.endsWith('/refresh')?{id,refreshed:true}:{accepted:true};
    document.getElementById('motion-preview-note').textContent='交互演示已响应 · 未连接生产，未执行真实操作';
  }else{
    const key=path.includes('/overview')?'overview':path.split('/').pop();
    value=fixture[key]||{status:'ok'};
  }
  return new Response(JSON.stringify(value),{status:200,headers:{'Content-Type':'application/json'}});
};
</script>`
html = html
  .replace(/<script src="\/appearance-init.js"><\/script>/, '')
  .replace(/<link rel="icon"[^>]+>/g, '')
  .replace(/<meta name="theme-color"[^>]+>/, '<meta name="theme-color" content="#070f1c">')
  .replace(/<script type="module"[^>]+><\/script>/, '')
  .replace(/<link rel="stylesheet"[^>]+>/, '<style id="motion-preview-styles"></style>')
const styles = await readFile(join(dist, css), 'utf8')
html = html.replace(
  '<style id="motion-preview-styles"></style>',
  () =>
    `<style>${styles}\n#motion-preview-note{position:sticky;top:0;z-index:100;background:#17344a;color:#d8f5ff;padding:8px 14px;font:12px system-ui}#motion-preview-note b{font-weight:650}</style>`,
)
html = html.replace(
  '<div id="app"></div>',
  () =>
    `<div id="motion-preview-note"><b>Steward 交互优化预览</b> · 仅使用合成测试数据，所有操作为模拟，不连接生产</div><div id="app"></div>${boot}<script type="module">${code}</script>`,
)
await mkdir(dirname(out), { recursive: true })
await writeFile(out, html)
console.log(out)
