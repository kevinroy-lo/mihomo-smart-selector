const form=document.querySelector('form'), list=document.querySelector('ul'), message=document.querySelector('[role=status]');
let expiry;
function reset(text){clearTimeout(expiry);list.replaceChildren();message.textContent=text}
async function refresh(event){
 event?.preventDefault();const [input,button]=form.elements;if(button.disabled)return;
 button.disabled=true;reset('正在读取…');const token=input.value.trim();input.value='';
 try{
  const response=await fetch('/api/v1/subscriptions',{cache:'no-store',redirect:'error',headers:token?{Authorization:'Bearer '+token}:{},signal:AbortSignal.timeout(7000)});
  if(response.status===401)return reset('需要有效的管理令牌，请重新输入。');
  if(!response.ok)return reset(response.status===503?'暂时没有有效订阅，请稍后刷新。':'订阅状态不可用。');
  const data=await response.json(), left=data.expires*1000-Date.now();
  if(!(left>0))return reset('订阅已过期，请刷新。');
  message.textContent=`已发布 ${data.total} 个节点 · ${data.cooling} 个源冷却中 · ${new Date(data.expires*1000).toLocaleTimeString()} 到期`;
  for(const [id,label] of Object.entries({ALL:'通用',YOUTUBE:'YouTube',SPOTIFY:'Spotify',AI:'AI 通用',CHATGPT:'ChatGPT',GEMINI:'Gemini',CLAUDE:'Claude'})){
   const row=document.createElement('li'),value=document.createElement('strong');row.textContent=label;value.textContent=data.counts[id]??'未发布';row.append(value);list.append(row)
  }
  expiry=setTimeout(()=>reset('订阅已过期，请刷新。'),left);
 }catch{reset('读取失败，请检查连接后刷新。')}finally{button.disabled=false}
}
form.onsubmit=refresh;refresh();