/** 投递记录与统计页：记录筛选分页、状态时效提示、统计视图（自绘 SVG 趋势）、分区独立降级 */

const RecordPage = {
  components: { Pagination, EmptyState, LoadingSkeleton, ErrorBanner },
  setup() {
    const { reactive, computed, onMounted, onUnmounted } = Vue;

    /* ---------- 记录列表（独立 ViewState） ---------- */
    const panel = Vue.ref('list');
    const lanes = computed(() => [
      ['待确认', ['pending','unverified','failed']],
      ['已发出', ['contacted','messaged','delivered','viewed','no_reply']],
      ['有进展', ['replied','interview_invited','offer']],
      ['已结束', ['rejected','expired']],
    ].map(([title,statuses]) => ({title, items: recordsState.items.filter(r=>statuses.includes(r.status))})));
    const filters = reactive({ status: workspace.recordStatus, platform: '', since: workspace.recordSince });
    workspace.recordStatus = '';
    workspace.recordSince = '';
    const recordsState = reactive({
      phase: 'loading', items: [], total: 0, page: 1, pageSize: 50,
    });

    let recordsController = null;

    async function loadRecords() {
      if (recordsController) recordsController.abort();
      recordsController = new AbortController();
      recordsState.phase = 'loading';
      const query = { page: recordsState.page, page_size: recordsState.pageSize };
      if (filters.status) query.status = filters.status;
      if (filters.platform) query.platform = filters.platform;
      if (filters.since) query.since = filters.since;
      try {
        const data = await listDeliveryRecords(query, recordsController.signal);
        recordsState.items = data.items || [];
        recordsState.total = data.total || 0;
        recordsState.phase = recordsState.total > 0 ? 'ready' : 'empty';
      } catch (e) {
        if (e && e.name === 'AbortError') return;
        recordsState.phase = 'error';
      }
    }

    function onFilterChange() {
      recordsState.page = 1;
      loadRecords();
    }

    function onPageChange(page, pageSize) {
      recordsState.page = page;
      recordsState.pageSize = pageSize;
      loadRecords();
    }

    const STATUS_OPTIONS = [{value:'',label:'全部状态'},...Object.entries(DELIVERY_STATUS_MAP).map(([value,r])=>({value,label:r.label}))];
    const groups={resume:'简历版本',platform:'投递平台',direction:'岗位方向',score:'本地分段',greeting:'招呼语版本'};
    const cohort=reactive({group:'resume',days:30,data:null});
    const correction=reactive({id:'',status:''});
    async function loadOutcomes() {
      try {
        const data=await request('/api/v1/outcomes',{query:{days:cohort.days}});
        if(data.days===cohort.days) cohort.data=data;
      } catch(e) {showToast(e.message,'failure');}
    }
    async function correct(){
      try {
        await request('/api/v1/delivery-records/'+encodeURIComponent(correction.id)+'/feedback',{
          method:'PUT',body:{status:correction.status}
        });
        correction.id='';
        await Promise.all([loadOutcomes(),loadRecords(),loadStats()]);
        showToast('已记录实际结果，不会重新投递');
      } catch(e) {showToast(e.message,'failure');}
    }

    /* ---------- 统计区（独立 ViewState，与记录区互不影响） ---------- */
    const statsState = reactive({ phase: 'loading', data: null });

    const matchState = reactive({ phase: 'loading', days: 30, data: null });
    let matchController = null;
    const stageLabels = { gate: '检查配置', context: '准备资料', score: '模型评分',
      validate: '校验评分', repair: '重新生成', save: '保存结果' };
    const failureLabels = { bad_format: '评分格式异常', timeout: '请求超时',
      invalid_key: '认证失败', insufficient_quota: '额度不足', rate_limited: '请求限流',
      unreachable: '模型连接失败', input_insufficient: '简历内容不足', ai_disabled: 'AI未启用',
      no_active_config: '未配置模型', config_cooldown: '模型暂不可用', internal_error: '执行异常' };
    function percent(value) { return value == null ? '—' : (value * 100).toFixed(1) + '%'; }
    async function loadMatching() {
      if (matchController) matchController.abort();
      matchController = new AbortController();
      const controller = matchController;
      matchState.phase = 'loading';
      try {
        const data = await getMatchingAnalytics(matchState.days, controller.signal);
        if (controller.signal.aborted) return;
        matchState.data = data;
        matchState.phase = 'ready';
      } catch (e) {
        if (e && e.name === 'AbortError') return;
        matchState.phase = 'error';
      }
    }

    async function loadStats() {
      statsState.phase = 'loading';
      try {
        const data = await getStatistics();
        statsState.data = data;
        statsState.phase = 'ready';
      } catch (e) {
        statsState.phase = 'error';
      }
    }

    const statusDistItems = computed(() => {
      const dist = (statsState.data && statsState.data.status_distribution) || {};
      return Object.keys(dist).map((key) => {
        const mapped = deliveryStatusLabel(key);
        return { key, label: mapped.label, tone: mapped.tone, count: dist[key] };
      });
    });

    const platformDistText = computed(() => {
      const dist = (statsState.data && statsState.data.platform_distribution) || {};
      return Object.keys(dist).map((p) => p + ' × ' + dist[p]).join('，') || '暂无';
    });

    const TREND_W = 560;
    const TREND_H = 150;
    const TREND_PAD = 26;

    const trendBars = computed(() => {
      const days = (statsState.data && statsState.data.recent_7_days) || [];
      const max = Math.max(1, ...days.map((d) => d.count));
      const slot = (TREND_W - TREND_PAD * 2) / Math.max(days.length, 1);
      const barW = Math.max(10, Math.floor(slot) - 10);
      return days.map((d, i) => {
        const x = TREND_PAD + i * slot + 5;
        const h = Math.max(2, Math.round((d.count / max) * (TREND_H - TREND_PAD * 2)));
        return {
          x, y: TREND_H - TREND_PAD - h, w: barW, h,
          label: (d.date || '').slice(5), count: d.count,
        };
      });
    });

    onMounted(() => {
      loadRecords();
      loadStats();
      loadMatching();
      loadOutcomes();
    });

    onUnmounted(() => {
      if (recordsController) recordsController.abort();
      if (matchController) matchController.abort();
    });

    return {
      async openRecord(id) {
        panel.value = 'list';
        await Vue.nextTick();
        const row = document.getElementById('record-'+id);
        row?.scrollIntoView({block:'center'});
        row?.querySelector('.correct-record')?.focus({preventScroll:true});
      },
      panel, lanes, cohort, groups, correction, correct, loadOutcomes,
      filters, recordsState, loadRecords, onFilterChange, onPageChange, STATUS_OPTIONS,
      statsState, loadStats, statusDistItems, platformDistText, trendBars,
      matchState, loadMatching, percent, stageLabels, failureLabels,
      TREND_W, TREND_H, TREND_PAD,
      deliveryStatusLabel, formatTime, relativeTime, isStale,
      navigate,
    };
  },
  template: `
    <div class="record-page">
      <header class="page-head"><div><h1>投递追踪</h1><p>按阶段跟进进展，核对真实反馈。更正记录不会重新投递。</p></div></header>
      <div class="segments record-tabs">
        <button v-for="[key,label] in [['list','记录明细'],['board','进度看板'],['stats','反馈与统计']]" :key="key"
          :aria-pressed="panel===key" @click="panel=key">{{label}}</button>
      </div>
      <section v-show="panel==='stats'">
      <div class="card cohorts" v-if="cohort.data">
        <header class="board-title">
          <h2>求职反馈</h2>
          <div class="row">
            <select class="select" v-model.number="cohort.days" @change="loadOutcomes" aria-label="反馈周期">
              <option v-for="d in [7,30,90,365]" :value="d">近 {{d}} 天</option>
            </select>
            <select class="select" v-model="cohort.group" aria-label="对比维度">
              <option v-for="(label,id) in groups" :value="id">{{label}}</option>
            </select>
          </div>
        </header>
        <div class="stat-grid">
          <div class="stat-card" v-for="(label,id) in {sent:'有效发送',replies:'收到回复',interviews:'面试或录用',unknown:'未确认'}">
            <div class="stat-value">{{cohort.data.summary[id]}}</div><div class="stat-label">{{label}}</div>
          </div>
        </div>
        <div style="overflow:auto;max-height:280px">
          <table class="table">
            <thead><tr><th>{{groups[cohort.group]}}</th><th>有效发送</th><th>回复率</th><th>面试率</th><th>明确拒绝</th><th>标记未回复</th></tr></thead>
            <tbody><tr v-for="g in cohort.data.groups[cohort.group]" :key="g.label">
              <td>{{g.label}}</td><td>{{g.sent}}</td><td>{{percent(g.reply_rate)}}</td><td>{{percent(g.interview_rate)}}</td>
              <td>{{g.rejected}}</td><td>{{g.no_reply}}</td>
            </tr></tbody>
          </table>
        </div>
        <p class="muted">按记录创建时间和当前结果统计。分母为有效发送，拒绝计入回复。待核实、仅发起沟通、待投递不进入分母。</p>
        <p class="muted" v-if="cohort.data.gaps.length">简历证据缺口　<span v-for="g in cohort.data.gaps">{{g[0]}} × {{g[1]}}　</span></p>
      </div>
      <div class="card">
        <div class="row" style="justify-content:space-between;margin-bottom:12px">
          <h2 class="card-title" style="margin:0">AI 匹配分析</h2>
          <label>统计范围
            <select class="select" v-model.number="matchState.days" @change="loadMatching" style="width:100px">
              <option :value="7">近7天</option><option :value="30">近30天</option><option :value="90">近90天</option>
            </select>
          </label>
          <button class="btn" @click="loadMatching" :disabled="matchState.phase === 'loading'">刷新分析</button>
        </div>
        <loading-skeleton v-if="matchState.phase === 'loading'" :rows="3"></loading-skeleton>
        <error-banner v-else-if="matchState.phase === 'error'" message="匹配分析加载失败，请重试" @retry="loadMatching"></error-banner>
        <template v-else-if="matchState.data">
          <div class="stat-grid">
            <div class="stat-card"><div class="stat-value">{{ matchState.data.summary.total_runs }}</div><div class="stat-label">执行次数</div></div>
            <div class="stat-card"><div class="stat-value">{{ percent(matchState.data.summary.success_rate) }}</div><div class="stat-label">结果可用率</div></div>
            <div class="stat-card"><div class="stat-value">{{ percent(matchState.data.summary.cache_hit_rate) }}</div><div class="stat-label">缓存命中率</div></div>
            <div class="stat-card"><div class="stat-value">{{ matchState.data.summary.repair_count }}</div><div class="stat-label">格式修正次数</div></div>
          </div>
          <p class="muted">结果可用率表示返回合法评分的执行占比，包含缓存复用，不代表匹配准确率；执行记录按用户最多保留最近{{ matchState.data.window.run_retention }}条。</p>
          <div v-if="matchState.data.failures.length" style="margin-top:12px">
            <strong>回退规则评分的原因</strong>
            <p v-for="item in matchState.data.failures" :key="item.failure_kind">{{ failureLabels[item.failure_kind] || item.failure_kind }}：{{ item.count }} 次</p>
          </div>
          <div v-if="matchState.data.score_by_industry.length" style="overflow-x:auto;margin-top:12px">
          <table class="table">
            <caption style="text-align:left;margin-bottom:8px">各行业匹配分布（每个职位取统计期内最新评分）</caption>
            <thead><tr><th>行业</th><th>职位数</th><th>平均匹配分</th></tr></thead>
            <tbody><tr v-for="item in matchState.data.score_by_industry" :key="item.industry"><td>{{ item.industry }}</td><td>{{ item.positions }}</td><td>{{ item.avg_score }}</td></tr></tbody>
          </table>
          </div>
          <p v-if="!matchState.data.recent_runs.length" class="muted" style="margin-top:12px">暂无执行记录。完成一次 AI 匹配后，可在这里查看处理过程。</p>
          <div v-else style="margin-top:16px">
            <strong>最近执行记录</strong>
            <details v-for="run in matchState.data.recent_runs" :key="run.run_id" style="padding:10px 0;border-bottom:1px solid var(--border)">
              <summary style="cursor:pointer">职位 {{ run.position_id }} · {{ run.status === 'ok' ? (run.cache_hit ? '缓存复用' : '已生成评分') : '已回退规则评分' }} · {{ run.duration_ms }} ms</summary>
              <ol style="padding-left:24px;margin-top:8px"><li v-for="(step,index) in run.stages" :key="index">{{ stageLabels[step.node] || step.node }} · {{ step.status === 'invalid' ? '校验未通过' : step.status === 'fallback' ? '回退规则' : '完成' }} · {{ step.duration_ms }} ms</li></ol>
            </details>
          </div>
        </template>
      </div>
      <!-- 统计区（独立降级：失败不影响记录列表） -->
      <div class="card">
        <div class="card-title">投递统计</div>
        <loading-skeleton v-if="statsState.phase === 'loading'" :rows="3"></loading-skeleton>
        <error-banner
          v-else-if="statsState.phase === 'error'"
          message="统计数据加载失败，点击重试"
          @retry="loadStats"
        ></error-banner>
        <template v-else>
          <div class="stat-grid">
            <div class="stat-card">
              <div class="stat-value">{{ statsState.data ? statsState.data.total : 0 }}</div>
              <div class="stat-label">总投递数</div>
            </div>
            <div v-for="item in statusDistItems" :key="item.key" class="stat-card">
              <div class="stat-value" :style="{ color: 'var(--tone-' + item.tone + ')' }">{{ item.count }}</div>
              <div class="stat-label">{{ item.label }}</div>
            </div>
          </div>
          <p class="muted" style="margin-bottom:10px">各平台分布：{{ platformDistText }}</p>
          <svg class="trend-chart" :viewBox="'0 0 ' + TREND_W + ' ' + TREND_H" preserveAspectRatio="xMidYMid meet">
            <g v-for="b in trendBars" :key="b.label">
              <rect class="trend-bar" :x="b.x" :y="b.y" :width="b.w" :height="b.h"></rect>
              <text class="trend-count" :x="b.x + b.w / 2" :y="b.y - 4" text-anchor="middle">{{ b.count }}</text>
              <text class="trend-label" :x="b.x + b.w / 2" :y="TREND_H - 8" text-anchor="middle">{{ b.label }}</text>
            </g>
          </svg>
          <p class="muted">近 7 天投递趋势</p>
        </template>
      </div>

      </section>
      <!-- 记录列表 -->
      <div class="card" v-show="panel!=='stats'">
        <div class="card-title">投递记录</div>
        <div class="row" style="margin-bottom:14px">
          <select class="select" style="width:140px" aria-label="记录状态" v-model="filters.status" @change="onFilterChange">
            <option v-for="opt in STATUS_OPTIONS" :key="opt.value" :value="opt.value">{{ opt.label }}</option>
          </select>
          <input class="input" style="width:160px" v-model="filters.platform" placeholder="平台 ID" @input="onFilterChange">
          <input class="input" style="width:160px" type="date" aria-label="记录起始日期" v-model="filters.since" @change="onFilterChange">
        </div>

        <loading-skeleton v-if="recordsState.phase === 'loading'" :rows="6"></loading-skeleton>
        <error-banner
          v-else-if="recordsState.phase === 'error'"
          message="记录加载失败，请重试"
          @retry="loadRecords"
        ></error-banner>
        <empty-state
          v-else-if="recordsState.phase === 'empty'"
          message="暂无投递记录，去职位推荐页发起第一次投递吧"
          action-text="去职位推荐页"
          @action="navigate('#/positions')"
        ></empty-state>
        <template v-else>
          <div v-if="panel==='board'">
            <p class="muted">本页 {{recordsState.items.length}} 条记录按阶段分组。点击卡片在明细中核实结果。</p>
            <div class="kanban">
              <section v-for="lane in lanes" :key="lane.title">
                <b>{{lane.title}} · {{lane.items.length}}</b>
                <button v-for="r in lane.items" :key="r.record_id" @click="openRecord(r.record_id)">
                  <span :class="['badge','badge-'+deliveryStatusLabel(r.status).tone]">{{deliveryStatusLabel(r.status).label}}</span>
                  <strong>{{r.position_title}}</strong>{{r.company}}
                  <small>{{relativeTime(r.status_updated_at)}}</small>
                </button>
              </section>
            </div>
          </div>
          <div v-else style="overflow-x:auto">
          <table class="table">
            <thead>
              <tr><th>职位名称</th><th>公司</th><th>平台</th><th>投递时间</th><th>当前状态</th><th>使用简历</th></tr>
            </thead>
            <tbody>
              <tr v-for="r in recordsState.items" :key="r.record_id" :id="'record-'+r.record_id">
                <td>{{ r.position_title }}</td>
                <td>{{ r.company }}</td>
                <td>{{ r.platform_id }}</td>
                <td>{{ r.delivered_at ? formatTime(r.delivered_at) : '-' }}</td>
                <td>
                  <span :class="['badge', 'badge-' + deliveryStatusLabel(r.status).tone]">
                    {{ deliveryStatusLabel(r.status).label }}
                  </span>
                  <button class="btn btn-sm correct-record" @click="correction.id=r.record_id;correction.status=r.status==='pending'?'unverified':r.status">更正</button>
                  <div v-if="correction.id===r.record_id">
                    <select class="select correct-choice" v-model="correction.status" aria-label="实际结果">
                      <option v-for="opt in STATUS_OPTIONS.filter(o=>o.value && o.value!=='pending')" :value="opt.value">{{opt.label}}</option>
                    </select>
                    <button class="btn btn-sm" @click="correct">保存更正</button>
                    <button class="btn btn-sm" @click="correction.id=''">取消</button>
                  </div>
                  <div v-if="r.failure_reason" class="muted">{{r.failure_reason}}</div>
                  <div class="muted">状态更新时间：{{ relativeTime(r.status_updated_at) }}</div>
                  <div v-if="isStale(r.status_updated_at, 12)" class="form-hint" style="color:var(--tone-orange)">
                    状态较久未同步
                  </div>
                </td>
                <td class="muted">{{ r.resume_snapshot ? r.resume_snapshot.name : '-' }}</td>
              </tr>
            </tbody>
          </table>
          </div>
          <pagination
            :page="recordsState.page"
            :page-size="recordsState.pageSize"
            :total="recordsState.total"
            @change="onPageChange"
          ></pagination>
        </template>
      </div>
    </div>
  `,
};
