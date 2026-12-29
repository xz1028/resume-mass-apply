/**
 * 应用入口：创建 Vue 应用、注册路由、挂载；启动健康探测与首页判定。
 * - 探测失败 → 连接失败页（不进入任何功能页面）
 * - 探测成功 → 并行拉取简历与平台信号；无简历进入简历管理，已有简历进入工作台
 */

const { createApp, computed: vueComputed } = Vue;

const App = {
  components: {
    GlobalNav,
    DemoBanner,
    Toast,
    ResumePage,
    PositionPage,
    TaskPage,
    RecordPage,
    PlatformPage,
    AiConfigPage,
  },
  setup() {
    const currentView = vueComputed(() => routeTable[currentRoute.value] || ResumePage);
    const aiState = vueComputed(() => (store.aiStatus ? store.aiStatus.state : ''));

    function onRetryConnection() {
      boot();
    }

    return {
      store,
      hasResume,
      authAlert,
      aiState,
      currentRoute,
      currentView,
      toasts,
      dismissToast,
      onRetryConnection,
    };
  },
  template: `
    <div v-if="store.connectionState === 'offline'" class="offline-page">
      <h1>无法连接本地服务</h1>
      <p>请确认服务已启动后重试</p>
      <button class="btn btn-primary" @click="onRetryConnection">重试</button>
    </div>
    <div v-else-if="store.connectionState === 'checking'" class="offline-page">
      <p>正在连接本地服务，请稍候…</p>
    </div>
    <div v-else class="app-shell">

      <global-nav :current="currentRoute" :alert="authAlert" :ai-state="aiState"></global-nav>
      <div class="app-workspace">
        <demo-banner></demo-banner>
        <main class="app-content" :data-page="currentRoute.slice(2)">
          <component :is="currentView" :key="currentRoute"></component>
        </main>
      </div>
      <div class="toast-container">
        <toast
          v-for="t in toasts"
          :key="t.id"
          :message="t.message"
          :type="t.type"
          @close="dismissToast(t.id)"
        ></toast>
      </div>
    </div>
  `,
};

/** 启动判定：健康探测 → 全局信号 → 首页跳转 */
async function boot() {
  store.connectionState = 'checking';
  try {
    await checkHealth();
    await Promise.all([refreshGlobalSignals(), loadPreferences()]);
    if (!location.hash) {
      currentRoute.value = store.resumeCount === 0 ? '#/resumes' : '#/home';
      history.replaceState(null, '', currentRoute.value);
    }
    store.connectionState = 'online';
  } catch (e) {
    store.connectionState = 'offline';
  }
}

Vue.watch(currentRoute, () => window.scrollTo(0, 0));
registerRoutes([
  { path: '#/home', view: HomePage },
  { path: '#/decisions', view: DecisionPage },
  { path: '#/resumes', view: ResumePage },
  { path: '#/positions', view: PositionPage },
  { path: '#/tasks', view: TaskPage },
  { path: '#/records', view: RecordPage },
  { path: '#/components', view: ComponentsPage },
  { path: '#/settings', view: PlatformPage },
  { path: '#/ai-config', view: AiConfigPage },
]);

const app = createApp(App);
app.component('UiIcon', UiIcon);
app.mount('#app');
boot();