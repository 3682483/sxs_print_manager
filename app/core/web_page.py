# -*- coding: utf-8 -*-
"""打印机管理器 - 手机/浏览器端上传页面（内嵌，无需外部静态文件）"""

UPLOAD_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>远程打印 · 打印机管理器</title>
<style>
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
       background:#f4f6fb;color:#1f2937;min-height:100vh}
  .wrap{max-width:640px;margin:0 auto;padding:0 16px 40px}
  header{background:linear-gradient(135deg,#3b6fe0,#6b47d6);color:#fff;padding:26px 20px 22px;
         border-radius:0 0 22px 22px;box-shadow:0 10px 26px rgba(59,111,224,.25)}
  header h1{margin:0;font-size:19px;font-weight:650;letter-spacing:.5px}
  header p{margin:6px 0 0;font-size:12.5px;opacity:.85}
  .pill{display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,.18);
        padding:4px 10px;border-radius:999px;font-size:11.5px;margin-top:12px}
  .dot{width:7px;height:7px;border-radius:50%;background:#7ef0b0;box-shadow:0 0 0 3px rgba(126,240,176,.25)}
  .card{background:#fff;border-radius:16px;padding:16px;margin-top:16px;
        box-shadow:0 2px 12px rgba(31,41,55,.06);border:1px solid #eef1f7}
  label{display:block;font-size:12.5px;color:#6b7280;margin:0 0 6px;font-weight:600}
  input,select{width:100%;padding:11px 12px;border:1px solid #dfe4ee;border-radius:10px;font-size:14px;
               background:#fbfcff;color:#1f2937;outline:none;font-family:inherit}
  input:focus,select:focus{border-color:#3b6fe0;background:#fff;box-shadow:0 0 0 3px rgba(59,111,224,.12)}
  .row{display:flex;gap:10px}.row>div{flex:1}
  .drop{margin-top:14px;border:2px dashed #c9d4ea;border-radius:14px;padding:26px 14px;text-align:center;
        background:#f8faff;cursor:pointer;transition:.18s}
  .drop:active{background:#eef3ff;border-color:#3b6fe0}
  .drop .big{font-size:30px;line-height:1}
  .drop .t{font-size:14px;font-weight:600;margin-top:8px;color:#334155}
  .drop .s{font-size:11.5px;color:#8b95a8;margin-top:4px;line-height:1.6}
  button{width:100%;margin-top:12px;padding:12px;border:0;border-radius:10px;background:#3b6fe0;color:#fff;
         font-size:14.5px;font-weight:600;font-family:inherit}
  button:disabled{background:#b9c5da}
  .task{display:flex;align-items:center;gap:10px;padding:10px 0;border-bottom:1px dashed #eef1f7}
  .task:last-child{border-bottom:0}
  .task .n{flex:1;min-width:0}
  .task .n div:first-child{font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .task .n div:last-child{font-size:11.5px;color:#8b95a8;margin-top:3px}
  .tag{font-size:11px;padding:3px 8px;border-radius:6px;background:#eef3ff;color:#3b6fe0;white-space:nowrap}
  .tag.ok{background:#e8f8ef;color:#12925b}.tag.bad{background:#fdecec;color:#d64545}
  .bar{height:4px;background:#eef1f7;border-radius:3px;margin-top:7px;overflow:hidden}
  .bar>i{display:block;height:100%;width:0;background:linear-gradient(90deg,#3b6fe0,#6b47d6);
         transition:width .25s}
  .hint{font-size:11.5px;color:#94a0b4;text-align:center;margin-top:18px;line-height:1.8}
  .hidden{display:none}
</style>
</head>
<body>
<header>
  <h1>远程打印</h1>
  <p>上传文件，直接在这台电脑的打印机上输出</p>
  <div class="pill"><span class="dot"></span><span id="statusText">服务在线</span></div>
</header>

<div class="wrap">
  <div class="card">
    <label>访问口令</label>
    <input id="token" type="text" placeholder="输入访问口令" autocomplete="off">
  </div>

  <div class="card">
    <label>目标打印机</label>
    <select id="printer"><option value="">默认打印机</option></select>
    <div class="row" style="margin-top:12px">
      <div>
        <label>份数</label>
        <input id="copies" type="number" value="1" min="1" max="99">
      </div>
      <div>
        <label>页码范围（可空）</label>
        <input id="pages" type="text" placeholder="如 1-3,5">
      </div>
    </div>

    <div class="drop" id="drop">
      <div class="big">📄</div>
      <div class="t">点击选择文件</div>
      <div class="s">PDF / Word / Excel / PPT / 图片 / 文本<br>单文件不超过 200MB</div>
    </div>
    <input id="file" type="file" multiple class="hidden">
    <button id="send" disabled>开始打印</button>
  </div>

  <div class="card" id="listCard" style="display:none">
    <label>本次上传</label>
    <div id="tasks"></div>
  </div>

  <div class="hint" id="hint">首次使用请扫描电脑端二维码，自动带上口令</div>
</div>

<script>
const $ = id => document.getElementById(id);
let token = new URLSearchParams(location.search).get('t') || localStorage.getItem('pm_token') || '';
$('token').value = token;

function saveToken(){
  token = $('token').value.trim();
  localStorage.setItem('pm_token', token);
  loadPrinters();
}
$('token').addEventListener('change', saveToken);
$('token').addEventListener('input', () => { if($('token').value.trim().length>=8) saveToken(); });

async function api(path, opts={}){
  opts.headers = Object.assign({'X-Token': token}, opts.headers||{});
  const r = await fetch(path, opts);
  if(r.status === 401) throw new Error('口令无效');
  return r.json();
}

async function loadPrinters(){
  if(!token) return;
  try{
    const d = await api('/api/printers');
    const sel = $('printer');
    const cur = sel.value;
    sel.innerHTML = '<option value="">默认打印机</option>';
    (d.printers||[]).forEach(p => {
      const o = document.createElement('option');
      o.value = p.name;
      o.textContent = p.name + (p.is_default ? '（默认）' : '');
      sel.appendChild(o);
    });
    if(d.default) sel.value = d.default;
    if(cur) sel.value = cur;
    $('statusText').textContent = '在线 · ' + (d.printers||[]).length + ' 台打印机';
  }catch(e){ $('statusText').textContent = e.message; }
}

$('drop').addEventListener('click', () => $('file').click());
$('file').addEventListener('change', () => {
  $('send').disabled = !$('file').files.length;
  $('send').textContent = $('file').files.length
    ? '开始打印（' + $('file').files.length + ' 个文件）' : '开始打印';
});
['dragover','dragenter'].forEach(e => $('drop').addEventListener(e, ev => {ev.preventDefault();}));
$('drop').addEventListener('drop', ev => {
  ev.preventDefault();
  if(ev.dataTransfer.files.length){ $('file').files = ev.dataTransfer.files; $('file').dispatchEvent(new Event('change')); }
});

function addTaskRow(name){
  $('listCard').style.display = 'block';
  const row = document.createElement('div');
  row.className = 'task';
  row.innerHTML = '<div class="n"><div></div><div class="st">等待上传…</div>' +
                  '<div class="bar"><i></i></div></div><span class="tag">准备中</span>';
  row.querySelector('.n div').textContent = name;
  $('tasks').prepend(row);
  return row;
}

function uploadOne(file){
  return new Promise((resolve) => {
    const row = addTaskRow(file.name);
    const st = row.querySelector('.st'), bar = row.querySelector('.bar>i'),
          tag = row.querySelector('.tag');
    const fd = new FormData();
    fd.append('file', file);
    fd.append('copies', $('copies').value || '1');
    fd.append('pages', $('pages').value || '');
    if($('printer').value) fd.append('printer', $('printer').value);

    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/print');
    xhr.setRequestHeader('X-Token', token);
    xhr.upload.onprogress = e => {
      if(e.lengthComputable){
        const p = Math.round(e.loaded / e.total * 100);
        bar.style.width = Math.max(4,p) + '%';
        st.textContent = '上传中 ' + p + '%';
      }
    };
    xhr.onload = () => {
      let d = {};
      try{ d = JSON.parse(xhr.responseText); }catch(e){}
      if(xhr.status === 200 && d.ok){
        bar.style.width = '100%';
        tag.textContent = '已接收'; tag.className = 'tag ok';
        st.textContent = '任务 #' + d.job_id + ' 已进入打印队列';
        pollJob(d.job_id, row);
      }else{
        tag.textContent = '失败'; tag.className = 'tag bad';
        st.textContent = d.error || ('上传失败 ' + xhr.status);
      }
      resolve();
    };
    xhr.onerror = () => { tag.textContent='失败'; tag.className='tag bad'; st.textContent='网络错误'; resolve(); };
    xhr.send(fd);
  });
}

const ST = {queued:'排队中',converting:'转换中',printing:'打印中',done:'已完成',failed:'失败',cancelled:'已取消'};
function pollJob(id, row){
  const st = row.querySelector('.st'), tag = row.querySelector('.tag'),
        bar = row.querySelector('.bar>i');
  let n = 0;
  const timer = setInterval(async () => {
    n++;
    try{
      const d = await api('/api/job/' + id);
      const job = d.job || {};
      st.textContent = (ST[job.status] || job.status) + (job.message ? ' · ' + job.message : '');
      if(typeof job.progress === 'number') bar.style.width = job.progress + '%';
      tag.textContent = ST[job.status] || job.status;
      tag.className = 'tag' + (job.status==='done'?' ok':(job.status==='failed'?' bad':''));
      if(['done','failed','cancelled'].includes(job.status) || n > 240) clearInterval(timer);
    }catch(e){ if(n>8) clearInterval(timer); }
  }, 1500);
}

$('send').addEventListener('click', async () => {
  const files = Array.from($('file').files || []);
  if(!files.length) return;
  if(!token){ alert('请先填写访问口令'); return; }
  $('send').disabled = true;
  for(const f of files){ await uploadOne(f); }
  $('file').value = '';
  $('send').disabled = false;
  $('send').textContent = '开始打印';
  $('hint').textContent = '文件已提交，可在电脑端「任务列表」查看进度';
});

if(token) loadPrinters();
</script>
</body>
</html>
"""
