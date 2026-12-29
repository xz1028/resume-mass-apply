/** 选岗助手。每个聚合项仅选一个明确来源和一个简历版本。 */
const DecisionPage = {
  setup() {
    const {ref,reactive,computed,onMounted} = Vue;
    const data = ref({items:[],resumes:[],total:0,source_count:0});
    const filters = reactive({query:'',strict:false,hide_agencies:false,resume_id:'',page:1,page_size:10});
    const busy = ref(false), note = ref(''), selected = ref(null), sourceIndex = ref(0);
    const editing = ref(false), draft = ref(''), selectedResume = ref('');
    const names = {mock_platform:'模拟平台',boss_zhipin:'BOSS直聘',zhilian:'智联招聘',job51:'前程无忧'};
    const fmt = n => n == null ? '待确认' : Math.round(100*n)+'%';
    const source = computed(()=>selected.value?.sources[sourceIndex.value]);
    const current = computed(()=>source.value?.versions.find(v=>v.resume_id===selectedResume.value) || source.value);
    const pages = computed(()=>Math.ceil(data.value.total/filters.page_size));
    function choose(row,i=0){
      selected.value=row; sourceIndex.value=i; selectedResume.value='';
      editing.value=false; draft.value='';
    }
    async function load(n=1,keep=''){
      if(busy.value) return;
      busy.value=true; note.value='';
      filters.page=n;
      try {
        data.value=await request('/api/v1/decisions',{query:filters,timeoutMs:90000});
        const row=data.value.items.find(r=>r.sources.some(s=>s.position_id===keep)) || data.value.items[0];
        choose(row,Math.max(0,row?.sources.findIndex(s=>s.position_id===keep)||0));
      } catch(e) { note.value=e.message; }
      finally { busy.value=false; }
    }
    async function saveJD(){
      const position_id=source.value.position_id;
      try {
        busy.value=true;
        await request('/api/v1/decisions/jd',{method:'PUT',body:{position_id,jd:draft.value}});
        busy.value=false;
        await load(1,position_id);
      } catch(e){ note.value=e.message; busy.value=false; }
    }
    async function rerank(){
      const rows=data.value.items;
      const pairs=rows.map(({position_id,resume_id})=>({position_id,resume_id}));
      if(!window.confirm('将本页各岗位及其列表推荐版本的简历文本按 AI 隐私配置发给已启用模型，最多 10 项。可能产生费用，是否继续？')) return;
      busy.value=true; note.value='正在精排，请稍候…';
      try {
        const result=await request('/api/v1/decisions/rerank',{method:'POST',body:{pairs},timeoutMs:300000});
        rows.forEach((row,i)=>{ row.ai=result.items[i]; });
        rows.sort((a,b)=>Number(!!a.constraints.length)-Number(!!b.constraints.length)
          || (b.ai.ai_score??b.score)-(a.ai.ai_score??a.score) || b.score-a.score);
        choose(rows[0]);
        const missing=rows.filter(r=>r.ai.ai_score==null);
        note.value=missing.length ? missing.length+' 项保留本地分。'+missing[0].ai.degrade_message : '本页已按 AI 分重排，硬条件冲突的岗位排在后面。';
      } catch(e) { note.value=e.message; }
      finally { busy.value=false; }
    }
    async function preview(){
      busy.value=true;
      try {
        const task=await createDeliveryTask({position_ids:[source.value.position_id],resume_id:current.value.resume_id});
        pendingChecklist.value=task;
        navigate('#/tasks');
      } catch(e) { showToast(e.message,'failure'); }
      finally { busy.value=false; }
    }
    onMounted(()=>load());
    return {data,filters,names,busy,note,selected,current,source,sourceIndex,selectedResume,pages,editing,draft,
      load,choose,saveJD,preview,rerank,fmt,navigate,deliveryStatusLabel,salaryText};
  },
  template:`
    <section class="decision">
      <header class="board-title"><div><h1>选岗助手</h1>
        <p>{{data.source_count}} 条来源 · {{data.total}} 组岗位 · {{data.resumes.length}} 份简历</p></div>
        <button class="btn" @click="navigate('#/resumes')">管理简历与意向</button>
      </header>
      <form @submit.prevent="load()" class="board-filters">
        <input class="input" v-model.trim="filters.query" placeholder="搜索职位、公司、城市或技能" aria-label="搜索职位、公司、城市或技能">
        <button class="btn btn-primary" :disabled="busy">搜索</button>
        <select class="select" aria-label="简历范围" v-model="filters.resume_id" @change="load()" :disabled="busy">
          <option value="">逐岗推荐简历</option>
          <option v-for="r in data.resumes" :value="r.resume_id" :disabled="!!r.error">{{r.name}}</option>
        </select>
        <label><input type="checkbox" v-model="filters.strict" @change="load()" :disabled="busy"> 隐藏硬条件冲突</label>
        <label><input type="checkbox" v-model="filters.hide_agencies" @change="load()" :disabled="busy"> 隐藏猎头与外包</label>
      </form>
      <p v-for="r in data.resumes.filter(v=>v.error)" class="banner banner-warn">{{r.name}} · {{r.error}}</p>
      <p v-if="busy || note" role="status" class="banner banner-info">{{note || '正在读取岗位与简历…'}}</p>
      <div v-if="data.items.length" class="decision-layout">
        <aside>
          <header class="board-title"><b>候选岗位</b><button class="btn btn-sm" :disabled="busy" @click="rerank">AI 精排本页</button></header>
          <div class="choices">
            <button class="choice" v-for="r in data.items" :key="r.position_id" :aria-pressed="selected===r" @click="choose(r)">
              <span><strong>{{r.title}}</strong><small>{{r.company}} · {{r.city}} {{r.sources.length>1?'· '+r.sources.length+' 个来源':''}}</small></span>
              <b>{{r.ai?.ai_score??r.score}}<small>{{r.ai?.ai_score!=null?'AI':r.insufficient?'初估':'本地'}}</small></b>
            </button>
          </div>
          <footer class="board-title"><button class="btn btn-sm" :disabled="busy||filters.page<=1" @click="load(filters.page-1)">上一页</button>
          <span>{{filters.page}} / {{pages}}</span>
          <button class="btn btn-sm" :disabled="busy||filters.page>=pages" @click="load(filters.page+1)">下一页</button></footer>
        </aside>
        <article v-if="source" class="decision-detail">
          <header class="board-title"><div><p>{{source.company}} · {{source.city}}</p><h2>{{source.title}}</h2></div>
            <b class="decision-score">{{current.score}}<small>{{current.insufficient?'本地初估':'本地分'}}</small></b>
          </header>
          <div class="row"><b>{{source.signals.salary_raw || salaryText(source.salary_min,source.salary_max)}}</b>
            <span>{{source.experience || '经验待确认'}}</span><span>{{source.direction}}</span>
            <span v-if="source.history">历史 · {{deliveryStatusLabel(source.history).label}}</span>
          </div>
          <div class="row sources">
            <button v-for="(s,i) in selected.sources" class="btn btn-sm" :aria-pressed="i===sourceIndex" @click="choose(selected,i)">
              {{names[s.platform]||s.platform}} {{selected.sources.length>1?'· 来源 '+(i+1):''}}
            </button>
            <span>{{source.signals.published_at||'发布日期未知'}} · {{source.signals.recruiter_activity||'活跃度未知'}}</span>
            <b v-if="source.signals.is_headhunter">猎头</b><b v-if="source.signals.is_outsourcing">外包</b>
          </div>
          <p v-if="current.constraints.length" class="banner banner-warn">{{current.constraints.join(' · ')}}</p>
          <div class="version-select"><b>投递版本</b>
            <select class="select" aria-label="投递版本" v-model="selectedResume">
              <option value="">{{source.name}} · {{filters.resume_id?'已指定':'推荐'}} {{source.score}} 分</option>
              <option v-for="v in source.versions.slice(1)" :value="v.resume_id">{{v.name}} · {{v.score}} 分</option>
            </select>
          </div>
          <p v-if="selected.ai && selected.ai.ai_score!=null && selected.ai.position_id===source.position_id && selected.ai.resume_id===current.resume_id" class="banner banner-info">AI {{selected.ai.ai_score}} 分 · {{selected.ai.reason}}</p>
          <div class="meters"><div v-for="m in [['技能覆盖',current.skill_coverage],['信息完整度',current.coverage],['语义相似度',current.semantic]]">
            <small>{{m[0]}}</small><strong>{{fmt(m[1])}}</strong><progress :value="m[1]||0" max="1"></progress>
          </div></div>
          <small>{{current.semantic_backend==='onnx'?'ONNX · BGE 中文 INT8':current.semantic_backend==='sentence-transformers'?'本机嵌入模型':current.semantic_backend==='concepts-fallback'?'模型不可用，使用离线概念向量':'离线概念向量'}} · 分数仅供排序</small>
          <h3>岗位要求与简历原文</h3>
          <p>必备 / 主要技能　{{current.required.join('、')||'待确认'}}</p>
          <p v-if="current.preferred.length">加分项　{{current.preferred.join('、')}}</p>
          <div class="proof" v-for="(text,key) in current.evidence"><b>{{key}}</b><span>{{text}}</span></div>
          <p v-if="current.gaps.length" class="gap">简历中未找到　{{current.gaps.join('、')}}</p>
          <p v-if="current.unknown.length" class="muted">{{current.unknown.join(' · ')}}</p>
          <div v-if="editing">
            <textarea class="input" rows="5" aria-label="职位描述" v-model="draft" maxlength="30000" placeholder="粘贴完整 JD。保存会替换此来源的本地描述。"></textarea>
            <button class="btn" @click="saveJD" :disabled="!draft.trim()||busy">保存并重算</button>
            <button class="btn" @click="editing=false">返回</button>
          </div>
          <footer class="board-title">
            <button class="btn" @click="editing=true" v-if="!editing">补充职位描述</button>
            <span v-if="source.demo_only">展示用岗位，不可投递</span>
            <button v-else class="btn btn-primary" :disabled="busy||editing" @click="preview">预览投递清单</button>
          </footer>
        </article>
      </div>
      <div class="card" v-else-if="!busy">{{data.resumes.length?'没有可匹配的岗位，请检查筛选条件、简历或平台授权。':'请先上传有文字层的 PDF 或 DOCX 简历。'}}</div>
    </section>`,
};
