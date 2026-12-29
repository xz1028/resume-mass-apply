const ComponentsPage = {
  setup() {
    const {ref, onMounted, onUnmounted} = Vue;
    const items = ref([]), pending = ref(''), messages = ref({}), error = ref('');
    const labels = {missing:'未安装', ready:'已启用', disabled:'已停用', repair:'需要更新或修复',
      source:'源码环境提供', unsupported:'未配置安装包'};
    const info = {
      onnx:{title:'中文语义匹配', kicker:'ONNX Runtime · BGE INT8',
        detail:'在选岗助手中比较简历与岗位描述的含义。离线计算，原文留在本机。停用后恢复基础排序。'},
      browser:{title:'浏览器自动化', kicker:'Playwright · Edge / Chrome',
        detail:'复用已安装的 Edge 或 Chrome，使用独立的登录环境。自检只打开空白页，不登录招聘网站。'}
    };
    const size = n => (n/1048576).toFixed(1) + ' MiB';
    let timer, gone=false;
    function schedule(){
      clearTimeout(timer);
      if(!gone && items.value.some(x=>x.progress!==null)) timer=setTimeout(refresh,600);
    }
    async function refresh(){
      try {
        items.value=(await request('/api/v1/components')).items;
        error.value='';
      } catch(e){ error.value=e.message; }
      schedule();
    }
    async function act(c,action) {
      const id=c.name;
      if(action==='remove' && !confirm('卸载'+info[id].title+'？简历、投递记录及浏览器登录资料会保留。')) return;
      if(action==='install' && !confirm('从 GitHub 下载并校验 '+size(c.size)+' 的组件？不会上传简历。')) return;
      pending.value=id;
      messages.value[id]='';
      try {
        const r=await request('/api/v1/components/'+id,{method:'POST',body:{action},timeoutMs:120000});
        messages.value[id]=r.message || '';
      } catch(e){ messages.value[id]=e.message; }
      finally { pending.value=''; await refresh(); }
    }
    onMounted(refresh);
    onUnmounted(()=>{gone=true;clearTimeout(timer);});
    return {info,labels,items,act,pending,messages,error,size,refresh};
  },
  template:`
    <section class="addons">
      <div class="addons-heading"><h1>组件管理</h1><button class="btn btn-sm" @click="refresh">刷新状态</button></div>
      <p>基础选岗无需下载。按需启用以下功能，安装后可随时停用或卸载。</p>
      <p v-if="error" role="alert">{{error}}</p>
      <article v-for="c in items" :key="c.name">
        <div class="addons-heading">
          <h2>{{info[c.name].title}}</h2>
          <span :class="['badge',{'badge-green':c.state==='ready'}]">{{c.progress!==null?'正在安装':c.busy?'使用中':labels[c.state]}}</span>
        </div>
        <small>{{info[c.name].kicker}}</small>
        <p>{{info[c.name].detail}}</p>
        <p v-if="c.version" class="addon-meta">版本 {{c.version}} · 下载 {{size(c.size)}} · 本机占用 {{size(c.installed_bytes)}}</p>
        <p v-if="c.state==='unsupported'">源码环境请参阅开发者指南，或下载对应架构的桌面版。</p>
        <div v-if="c.progress!==null" role="status">
          <progress :value="c.progress" :max="c.size"></progress>
          {{c.progress===c.size?'正在校验和解压':size(c.progress)+' / '+size(c.size)}}
        </div>
        <div v-else class="addon-buttons">
          <button v-if="['missing','repair'].includes(c.state)" class="btn btn-primary" :disabled="!!pending" @click="act(c,'install')">{{c.state==='repair'?'更新或修复':'下载安装'}}</button>
          <button v-if="['ready','source'].includes(c.state)" class="btn btn-primary" :disabled="!!pending || c.busy" @click="act(c,'test')">{{pending===c.name?'处理中…':'运行自检'}}</button>
          <button v-if="c.state==='disabled'" class="btn btn-primary" :disabled="!!pending" @click="act(c,'enable')">启用</button>
          <button v-if="c.state==='ready'" class="btn" :disabled="!!pending || c.busy" @click="act(c,'disable')">停用</button>
          <button v-if="['ready','disabled','repair'].includes(c.state)" class="btn" :disabled="!!pending || c.busy" @click="act(c,'remove')">卸载</button>
        </div>
        <p v-if="c.busy">请等待当前任务完成或关闭对应平台会话后刷新。</p>
        <p v-if="c.error || messages[c.name]" role="status">{{c.error || messages[c.name]}}</p>
      </article>
    </section>`
};
