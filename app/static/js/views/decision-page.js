/** 选岗助手。每个聚合项仅选一个明确来源和一个简历版本。 */
const DecisionPage = {
  setup() {
    const {ref,reactive,computed,onMounted} = Vue;
    const data = ref({items:[],resumes:[],total:0,source_count:0});
    const filters = reactive({query:'',saved_only:workspace.savedOnly,strict:false,hide_agencies:false,resume_id:'',page:1,page_size:10});
    const busy = ref(false), note = ref(''), selected = ref(null), sourceIndex = ref(0);
    const editing = ref(false), draft = ref(''), selectedResume = ref('');
    workspace.savedOnly=false;
    const view=ref('split'), review=ref(null), sort=ref('rank'), high=ref(false);
    const reviewError=ref('');
    const list=ref(null), detail=ref(null);
    const names = {mock_platform:'模拟平台',boss_zhipin:'BOSS直聘',zhilian:'智联招聘',job51:'前程无忧'};
    const fmt = n => n == null ? '待确认' : Math.round(100*n)+'%';
    const source = computed(()=>selected.value?.sources[sourceIndex.value]);
    const current = computed(()=>source.value?.versions.find(v=>v.resume_id===selectedResume.value) || source.value);
    const pages = computed(()=>Math.ceil(data.value.total/filters.page_size));
    const index = computed(()=> data.value.items.indexOf(selected.value));
    const proof = computed(()=>{
      const byText = new Map();
      for (const [skill,text] of Object.entries(current.value?.evidence || {})) {
        if (!byText.has(text)) byText.set(text,[]);
        byText.get(text).push(skill);
      }
      return Array.from(byText,([text,skills])=>({text,skills:skills.join(' · ')}));
    });
    const rows = computed(()=>{
      const result=data.value.items.filter(r=>!high.value||r.score>=85);
      if(sort.value==='salary') result.sort((a,b)=>(b.salary_min??-1)-(a.salary_min??-1));
      if(sort.value==='score') result.sort((a,b)=>b.score-a.score);
      return result;
    });
    const groups = computed(()=>{
      const buckets = new Map();
      for (const item of shortlist.values()) {
        if(!buckets.has(item.resume_id)) buckets.set(item.resume_id,[]);
        buckets.get(item.resume_id).push(item);
      }
      return [...buckets.values()];
    });
    function choose(row,i=0){
      selected.value=row; sourceIndex.value=i;
      const s=row?.sources[i];
      const saved=shortlist.get(s?.position_id);
      selectedResume.value=saved && s.versions.slice(1).some(v=>v.resume_id===saved.resume_id)
        ? saved.resume_id : '';
      editing.value=false; draft.value='';
    }
    function openRow(row){
      choose(row);
      if(view.value==='table') view.value='read';
      Vue.nextTick(()=>{
        if (window.innerWidth<=820) detail.value?.scrollIntoView({block:'start'});
      });
    }
    function step(delta) {
      const row=data.value.items[index.value+delta];
      if(row) choose(row);
      else load(filters.page+delta,'',delta<0);
    }
    function keyboard(e){
      if(view.value!=='read'||busy.value||editing.value||review.value?.open||!source.value
        || e.target.closest('input,select,textarea,button,dialog') || e.altKey||e.metaKey||e.ctrlKey) return;
      if(e.key==='ArrowRight' && (index.value<data.value.items.length-1||filters.page<pages.value)) step(1);
      if(e.key==='ArrowLeft' && (index.value>0||filters.page>1)) step(-1);
    }
    function add(s,version=s){
      if(s.demo_only) return;
      shortlist.set(s.position_id,{
        position_id:s.position_id, title:s.title, company:s.company, platform:s.platform,
        resume_id:version.resume_id, name:version.name, city:s.city,
      });
    }
    const isPicked = computed(()=>!!source.value &&
      shortlist.get(source.value.position_id)?.resume_id===current.value.resume_id);
    function toggle(s,version=s) {
      if(shortlist.get(s.position_id)?.resume_id===version.resume_id) shortlist.delete(s.position_id);
      else add(s,version);
    }
    function toggleTable(row) {
      if(shortlist.has(row.position_id)) shortlist.delete(row.position_id);
      else add(row);
    }
    async function favorite(s){
      await toggleBookmark(s.position_id);
      if(filters.saved_only && !workspace.saved.includes(s.position_id)) await load();
    }
    async function load(n=1,keep='',last=false){
      if(busy.value) return;
      busy.value=true; note.value='';
      const query={...filters,page:n};
      try {
        data.value=await request('/api/v1/decisions',{query,timeoutMs:90000});
        filters.page=n;
        if(list.value) list.value.scrollTop=0;
        const row=data.value.items.find(r=>r.sources.some(s=>s.position_id===keep)) || data.value.items.at(last?-1:0);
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
    async function preview(items){
      if (busy.value || !items.length) return;
      busy.value=true;
      reviewError.value='';
      try {
        const task=await createDeliveryTask({
          position_ids:items.map(s=>s.position_id), resume_id:items[0].resume_id,
        });
        review.value?.close();
        pendingChecklist.value=task;
        navigate('#/tasks');
      } catch(e) {
        if(review.value?.open) reviewError.value=e.message;
        else showToast(e.message,'failure');
      }
      finally { busy.value=false; }
    }
    onMounted(()=>{
      load(1,workspace.openPosition);
      workspace.openPosition='';
      window.addEventListener('keydown',keyboard);
    });
    Vue.onUnmounted(()=>window.removeEventListener('keydown',keyboard));
    return {data,filters,names,busy,note,selected,current,source,sourceIndex,selectedResume,pages,editing,draft,
      load,choose,saveJD,preview,rerank,fmt,navigate,deliveryStatusLabel,salaryText,
      reviewError,view,rows,sort,high,list,detail,proof,shortlist,review,groups,workspace,index,step,openRow,
      favorite,toggle,toggleTable,isPicked};
  },
  template:`
    <section class="decision">
      <header class="page-head">
        <div><h1>选岗助手</h1>
          <p>{{data.source_count}} 条来源 · {{data.total}} 组岗位 · {{data.resumes.length}} 份简历</p>
        </div>
        <div class="row">
          <div class="segments" role="group" aria-label="选岗视图">
            <button v-for="[key,label] in [['split','分栏'],['table','批量对比'],['read','精读']]"
              :key="key" :aria-pressed="view===key" @click="view=key">{{label}}</button>
          </div>
          <button class="btn" @click="review.showModal()">待核对 · {{shortlist.size}}</button>
        </div>
      </header>
      <dialog class="drawer" ref="review" @close="reviewError=''">
        <header class="card-title">待核对清单<button class="btn btn-sm" @click="review.close()">关闭</button></header>
        <p class="muted">按投递简历分组，逐组预览并确认。刷新页面会清空这份临时清单。</p>
        <p v-if="reviewError" role="alert" class="banner banner-warn">{{reviewError}}</p>
        <p class="empty-state" v-if="!groups.length">请从详情加入岗位，或在批量对比中勾选。</p>
        <section class="review-group" v-for="group in groups" :key="group[0].resume_id">
          <h3>{{group[0].name}} · {{group.length}} 个岗位</h3>
          <div class="activity" v-for="r in group" :key="r.position_id">
            <span>{{r.title}}<small>{{r.company}} · {{r.city}} · {{names[r.platform]||r.platform}}</small></span>
            <button class="btn btn-sm" :disabled="busy" @click="shortlist.delete(r.position_id)">移除</button>
          </div>
          <button class="btn btn-primary" :disabled="busy" @click="preview(group)">预览这组投递清单</button>
        </section>
      </dialog>
      <form @submit.prevent="load()" class="board-filters">
        <input class="input" v-model.trim="filters.query" placeholder="搜索职位、公司、城市或技能" aria-label="搜索职位、公司、城市或技能">
        <button class="btn btn-primary" :disabled="busy">搜索</button>
        <select class="select" aria-label="简历范围" v-model="filters.resume_id" @change="load()" :disabled="busy">
          <option value="">逐岗推荐简历</option>
          <option v-for="r in data.resumes" :value="r.resume_id" :disabled="!!r.error">{{r.name}}</option>
        </select>
        <label><input type="checkbox" v-model="filters.saved_only" @change="load()" :disabled="busy"> 仅收藏</label>
        <label><input type="checkbox" v-model="filters.strict" @change="load()" :disabled="busy"> 隐藏硬条件冲突</label>
        <label><input type="checkbox" v-model="filters.hide_agencies" @change="load()" :disabled="busy"> 隐藏猎头与外包</label>
      </form>
      <p v-for="r in data.resumes.filter(v=>v.error)" class="banner banner-warn">{{r.name}} · {{r.error}}</p>
      <p v-if="busy || note" role="status" class="banner banner-info">{{note || '正在读取岗位与简历…'}}</p>
      <div v-if="data.items.length && view==='table'" class="card comparison">
        <div class="board-title">
          <div class="row">
            <select class="select" v-model="sort" aria-label="本页排序">
              <option value="rank">本页推荐顺序</option><option value="salary">本页月薪下限 ↓</option><option value="score">本页本地分 ↓</option>
            </select>
            <label><input type="checkbox" v-model="high"> 本页 85 分及以上</label>
          </div>
          <button class="btn btn-sm" :disabled="busy" @click="rerank();sort='rank'">AI 精排本页</button>
        </div>
        <p class="muted">勾选采用表中来源和版本。点击岗位精读，可改选简历及其他来源。</p>
        <div class="scroll-table">
          <table class="table">
            <thead><tr><th>选择</th><th>职位 / 公司</th><th>月薪</th><th>本地分</th><th>需核实</th><th>投递简历</th><th>收藏</th></tr></thead>
            <tbody>
              <tr v-for="r in rows" :key="r.position_id" :class="{picked:shortlist.has(r.position_id)}">
                <td><input type="checkbox" :disabled="r.demo_only" :aria-label="'选择 '+r.title"
                      :checked="shortlist.has(r.position_id)" @change="toggleTable(r)"></td>
                <td><button class="job-title" @click="openRow(r)">{{r.title}}</button>
                  <small>{{r.company}} · {{r.city}} · {{names[r.platform]||r.platform}}</small>
                  <small v-if="r.demo_only">仅供展示</small>
                </td>
                <td>{{r.signals.salary_raw || salaryText(r.salary_min,r.salary_max)}}</td>
                <td><b class="match-score">{{r.score}}</b><small v-if="r.ai?.ai_score!=null">AI {{r.ai.ai_score}}</small>
                  <small v-if="r.insufficient">初估</small></td>
                <td class="gap">{{r.constraints[0]||r.gaps.slice(0,2).join('、')||r.unknown[0]||'—'}}</td>
                <td>{{shortlist.get(r.position_id)?.name||r.name}}
                  <small v-if="shortlist.has(r.position_id)&&shortlist.get(r.position_id).resume_id!==r.resume_id">已另选版本 · 分数为推荐版</small></td>
                <td><button class="star" :disabled="workspace.saving" :aria-pressed="workspace.saved.includes(r.position_id)"
                      :aria-label="'收藏 '+r.title" @click="favorite(r)"><ui-icon name="star"/></button></td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="empty-state" v-if="!rows.length">此页没有达到 85 分的岗位。</p>
        <footer class="board-title">
          <button class="btn btn-sm" :disabled="busy||filters.page<=1" @click="load(filters.page-1)">上一页</button>
          <span>{{filters.page}} / {{pages}}</span>
          <button class="btn btn-sm" :disabled="busy||filters.page>=pages" @click="load(filters.page+1)">下一页</button>
          <button class="btn btn-primary" :disabled="!shortlist.size" @click="review.showModal()">核对已选 · {{shortlist.size}}</button>
        </footer>
      </div>
      <div v-else-if="data.items.length" class="decision-layout" :class="{reading:view==='read'}">
        <aside v-if="view==='split'">
          <header class="board-title"><b>候选岗位</b><button class="btn btn-sm" :disabled="busy" @click="rerank">AI 精排本页</button></header>
          <div class="choices" ref="list">
            <button class="choice" v-for="r in data.items" :key="r.position_id" :aria-pressed="selected===r" @click="openRow(r)">
              <span class="company-mark">{{r.company.slice(0,1)}}</span>
              <span><strong>{{r.title}}</strong><small>{{r.company}} · {{r.city}} {{r.sources.length>1?'· '+r.sources.length+' 个来源':''}}</small></span>
              <b>{{r.ai?.ai_score??r.score}}<small>{{r.ai?.ai_score!=null?'AI':r.insufficient?'初估':'本地'}}</small></b>
            </button>
          </div>
          <footer class="board-title"><button class="btn btn-sm" :disabled="busy||filters.page<=1" @click="load(filters.page-1)">上一页</button>
          <span>{{filters.page}} / {{pages}}</span>
          <button class="btn btn-sm" :disabled="busy||filters.page>=pages" @click="load(filters.page+1)">下一页</button></footer>
        </aside>
        <aside v-else-if="source" class="poster">
          <small>岗位精读　 /　 {{(filters.page-1)*filters.page_size+index+1}}　/　{{data.total}}</small>
          <h2>{{source.title}}</h2><p>{{source.company}} · {{source.city}}</p>
          <strong>{{source.signals.salary_raw || salaryText(source.salary_min,source.salary_max)}}</strong>
          <div class="row">
            <button class="btn btn-sm" :disabled="busy||editing||(index===0&&filters.page===1)" @click="step(-1)">← 上一个</button>
            <button class="btn btn-sm" :disabled="busy||editing||(index===data.items.length-1&&filters.page===pages)" @click="step(1)">下一个 →</button>
          </div>
          <svg viewBox="0 0 400 178" aria-hidden="true">
            <circle cx="287" cy="83" r="62" fill="#edb573"/>
            <circle v-for="i in 3" cx="287" cy="83" :r="62+i*10" stroke="#a6c7a4" stroke-opacity=".45" fill="none"/>
            <path v-for="i in 24" :d="'M-10 '+(52+i*6)+' C 100 '+(i*8)+' 160 '+(218+i*4)+' 275 '+(125+i*3)+' S 385 '+(25+i*8)+' 435 '+(80+i*7)" stroke="#acd4b4" :opacity=".9-i*.025" fill="none"/>
          </svg>
        </aside>
        <article v-if="source" class="decision-detail" ref="detail">
          <header class="board-title"><div><p>{{source.company}} · {{source.city}}</p><h2>{{view==='read'?'这个岗位适合我吗？':source.title}}</h2></div>
            <button class="star" aria-label="收藏此来源" :disabled="workspace.saving" :aria-pressed="workspace.saved.includes(source.position_id)" @click="favorite(source)"><ui-icon name="star"/></button>
            <b class="decision-score" :style="{'--score':current.score+'%'}">{{current.score}}<small>{{current.insufficient?'本地初估':'本地分'}}</small></b>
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
          <div class="proof" v-for="item in proof" :key="item.text"><b>{{item.skills}}</b><span>{{item.text}}</span></div>
          <p v-if="view==='read'&&current.gaps.length" class="reading-tip">投递前请核实以下缺口。如果做过相关项目，建议在简历中写明你的职责和实际成果。</p>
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
            <template v-else>
              <button class="btn" :disabled="busy||editing" @click="toggle(source,current)">{{isPicked?'移出清单':shortlist.has(source.position_id)?'更新清单版本':'加入清单'}}</button>
              <button class="btn btn-primary" :disabled="busy||editing" @click="preview([{position_id:source.position_id,resume_id:current.resume_id}])">预览投递清单</button>
            </template>
          </footer>
        </article>
      </div>
      <div class="card empty-state" v-else-if="!busy">
        <p v-if="filters.saved_only">当前筛选范围内暂无有效收藏。</p>
        <p v-else>{{data.resumes.length?'没有可匹配的岗位，请检查筛选条件、简历或平台授权。':'请先上传有文字层的 PDF 或 DOCX 简历。'}}</p>
        <button class="btn btn-link" @click="navigate('#/resumes')">管理简历与意向</button>
      </div>
    </section>`,
};
