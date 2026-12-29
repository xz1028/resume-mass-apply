/** 演示模式横幅（tasks 2.7）：active 时随页面展示"演示数据"标识 + 退出入口。
 * 独立 DOM 注入，不修改既有 5 页面 views 文件与字段语义；退出复用 Modal 二次确认。 */

const DemoBanner = {
  components: { Modal },
  data() {
    return {
      active: false,
      state: '',
      summary: { resumes: 0, records: 0, positions: 0 },
      showConfirm: false,
      resetting: false,
      dismissed: false,
    };
  },
  computed: {
    bannerText() {
      return '示例数据仅供体验，请在退出后再使用真实简历。';
    },
  },
  async mounted() {
    try {
      const data = await request('/api/v1/demo-mode');
      this.active = !!data.active;
      this.state = data.state || '';
      this.summary = data.clearable_summary || { resumes: 0, records: 0, positions: 0 };
    } catch (e) { /* 演示状态查询失败静默：不影响正常使用 */ }
  },
  methods: {
    askExit() {
      this.showConfirm = true;
    },
    async confirmExit() {
      this.showConfirm = false;
      this.resetting = true;
      try {
        const result = await request('/api/v1/demo-mode/reset', { method: 'POST' });
        showToast('已退出演示模式：清除演示简历 ' + result.resumes + ' 份、投递记录 ' + result.records + ' 条、演示职位 ' + result.positions + ' 个');
        window.location.reload();
      } catch (e) {
        showToast(errorText(e), 'failure');
      } finally {
        this.resetting = false;
      }
    },
  },
  template: `
    <div v-if="active && !dismissed" style="position:relative;
      background:#16475e;color:#fff;display:flex;align-items:center;gap:12px;
      padding:8px 20px;font-size:13px;flex-wrap:wrap">
      <span style="font-weight:600">演示模式</span>
      <span style="opacity:.9">{{ bannerText }}</span>
      <span style="flex:1"></span>
      <button class="btn btn-sm" style="background:rgba(255,255,255,.16);border-color:rgba(255,255,255,.4);color:#fff"
        @click="dismissed = true" title="本次会话隐藏横幅">隐藏</button>
      <button class="btn btn-sm" style="background:#fff;color:#16475e;border-color:#fff"
        :disabled="resetting" @click="askExit">{{ resetting ? '清除中…' : '退出演示模式' }}</button>
    </div>
    <modal
      v-if="showConfirm"
      title="退出演示模式"
      :body="'将清除全部演示数据：演示简历 ' + summary.resumes + ' 份、演示投递任务与 ' + summary.records + ' 条记录、' + summary.positions + ' 个演示职位。\\n\\n该操作不可恢复；您的平台授权与真实数据不受影响。确认退出并清除？'"
      confirm-text="确认退出并清除"
      :danger="true"
      @confirm="confirmExit"
      @cancel="showConfirm = false"
    ></modal>
  `,
};
async function browserComponentGuard() {
  try {
    const data = await request('/api/v1/platform-access/browser-component');
    if (data.available) return true;
    showToast(data.guide, 'failure');
    navigate('#/components');
  } catch(e) { showToast('组件状态查询失败，请稍后重试', 'failure'); }
  return false;
}
