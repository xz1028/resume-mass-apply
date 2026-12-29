/** Reads only existing local jobs and delivery records. No platform refresh or remote AI. */
const HomePage = {
  setup() {
    const stats = ref(null), picks = ref(null), recent = ref(null);
    const errors = ref([]);
    const day = new Date();
    const date = day.toLocaleDateString('zh-CN', {month:'long',day:'numeric',weekday:'long'});
    const days = computed(() => {
      const counts = new Map((stats.value?.recent_7_days || []).map(d => [d.date,d.count]));
      return Array.from({length:7}, (_,i) => {
        const d = new Date(day);
        d.setDate(day.getDate()-6+i);
        const key = [d.getFullYear(),d.getMonth()+1,d.getDate()].map(n=>String(n).padStart(2,'0')).join('-');
        return {key, label:key.slice(5), count:counts.get(key)||0};
      });
    });
    const peak = computed(() => Math.max(1,...days.value.map(d=>d.count)));
    const distribution = computed(() => stats.value?.status_distribution || {});
    const controller = new AbortController();
    const signal = controller.signal;
    Vue.onUnmounted(() => controller.abort());
    async function load(target, label, promise) {
      try { target.value = await promise; }
      catch (e) { if (!signal.aborted) errors.value.push(label); }
    }
    Vue.onMounted(() => {
      load(stats,'投递统计',getStatistics(signal));
      load(recent,'最近记录',listDeliveryRecords({page_size:4},signal));
      load(picks,'本地推荐',request('/api/v1/decisions',{query:{page_size:5},timeoutMs:90000,signal}));
    });
    function openJob(id) {
      workspace.openPosition = id;
      navigate('#/decisions');
    }
    function track(status) {
      workspace.recordSince = status==='today' ? days.value[6].key : '';
      workspace.recordStatus = status==='today' ? '' : status;
      navigate('#/records');
    }
    function saved() { workspace.savedOnly=true; navigate('#/decisions'); }
    return {stats,day,date,days,peak,distribution,picks,recent,errors,store,openJob,track,saved,
      salaryText,deliveryStatusLabel,navigate};
  },
  template: `
    <section class="home">
      <header class="page-head">
        <div><h1>工作台</h1><p>{{date}}　·　已保存 {{store.resumeCount}} 份简历</p></div>
        <button class="btn btn-primary" @click="navigate(store.resumeCount?'#/decisions':'#/resumes')">
          {{store.resumeCount?'开始选岗':'上传简历'}}<ui-icon name="arrow"/>
        </button>
      </header>
      <p v-if="errors.length" class="banner banner-warn">{{errors.join('、')}}加载失败，请刷新重试。</p>
      <div class="home-stats">
        <button v-for="[key,label,count,icon] in [
          ['today','今日新增记录',days[6].count,'send'],['unverified','待核实',distribution.unverified,'search'],
          ['interview_invited','面试邀请',distribution.interview_invited,'jobs'],['offer','已录用',distribution.offer,'file']
        ]" :key="label" @click="track(key)">
          <span>{{label}}<ui-icon :name="icon"/></span><strong>{{stats ? (count || 0) : '—'}}</strong>
        </button>
      </div>
      <div v-if="distribution.interview_invited" class="banner banner-info">
        有 {{distribution.interview_invited}} 条记录处于面试邀请阶段，请到原平台核对时间。
        <button class="btn btn-link" @click="track('interview_invited')">查看邀请</button>
      </div>
      <div class="home-columns">
        <section class="card">
          <div class="card-title">今日选岗<button class="btn btn-sm" @click="saved"><ui-icon name="star"/>我的收藏</button></div>
          <p class="muted">按现有岗位和简历在本机排序，分数仅供参考。</p>
          <button class="job-row" v-for="r in picks?.items" :key="r.position_id" @click="openJob(r.position_id)">
            <span class="company-mark">{{r.company.slice(0,1)}}</span>
            <span><b>{{r.title}}</b><small>{{r.company}} · {{r.city}}</small></span>
            <span class="amount">{{r.signals.salary_raw || salaryText(r.salary_min,r.salary_max)}}</span>
            <span class="rating">{{r.score}}<small>{{r.insufficient?'初估':'本地分'}}</small></span>
          </button>
          <p class="empty-state" v-if="!picks && !errors.includes('本地推荐')">正在匹配本地岗位…</p>
          <div class="empty-state" v-if="picks && !picks.items.length">
            <p>{{store.resumeCount?'暂无匹配结果，请检查岗位来源或简历解析。':'上传简历后可查看匹配结果。'}}</p>
            <button class="btn btn-link" @click="navigate('#/resumes')">简历中心</button>
            <button class="btn btn-link" @click="navigate('#/positions')">查看职位</button>
          </div>
        </section>
        <div>
          <section class="card">
            <div class="card-title">近七天投递记录 <small class="muted">按创建日</small></div>
            <div class="week" v-if="stats">
              <div v-for="d in days" :key="d.label"><b>{{d.count}}</b>
                <i :style="{height: (d.count/peak*94+2)+'px'}"></i><small>{{d.label}}</small>
              </div>
            </div>
            <p v-else class="muted">暂无统计</p>
          </section>
          <section class="card">
            <div class="card-title">最近动态<button class="btn btn-link" @click="track('')">全部记录</button></div>
            <div v-for="r in recent?.items" :key="r.record_id" class="activity">
              <span>{{r.position_title}}<small>{{r.company}}</small></span>
              <span :class="['badge','badge-'+deliveryStatusLabel(r.status).tone]">{{deliveryStatusLabel(r.status).label}}</span>
            </div>
            <p class="muted" v-if="!recent?.items.length">暂无投递记录</p>
          </section>
        </div>
      </div>
    </section>`,
};
