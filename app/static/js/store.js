/**
 * 全局状态：连接状态、简历档案数、授权提醒信号、Toast 通道、清单确认传递。
 */

const { reactive, ref, computed } = Vue;

const store = reactive({
  /** @type {'checking'|'online'|'offline'} */
  connectionState: 'checking',
  resumeCount: 0,
  /** @type {Array<Platform>} */
  platforms: [],
  /** @type {{state: 'off'|'ready'|'degraded_cooldown'|'degraded_transient', message: string, active_config_name: string|null}|null} */
  aiStatus: null,
});

/** 是否已有简历档案（首页判定与投递入口置灰依据） */
const hasResume = computed(() => store.resumeCount > 0);

/** 授权提醒：存在过期或降级平台时为真，驱动导航徽标 */
const authAlert = computed(() =>
  store.platforms.some((p) => p.auth_status === 'expired' || p.degraded === true)
);

/** 并行拉取简历列表与平台状态，更新全局信号（简历增删、授权变更后调用） */
async function refreshGlobalSignals() {
  const [resumes, platforms, aiStatus] = await Promise.all([
    listResumes().catch(() => null),
    listPlatforms().catch(() => null),
    (typeof getAiStatus === 'function' ? getAiStatus().catch(() => null) : Promise.resolve(null)),
  ]);
  if (Array.isArray(resumes)) store.resumeCount = resumes.length;
  if (Array.isArray(platforms)) store.platforms = platforms;
  if (aiStatus && typeof aiStatus.state === 'string') store.aiStatus = aiStatus;
}

/* ---------- Toast 全局通道 ---------- */

const toasts = reactive([]);
let toastSeq = 0;

/**
 * @param {string} message
 * @param {'success'|'failure'} [type] - 失败类停留时间加长，保证错误码可读
 */
function showToast(message, type) {
  const toastType = type || 'success';
  const id = ++toastSeq;
  toasts.push({ id, message, type: toastType });
  const duration = toastType === 'failure' ? 6000 : 2500;
  setTimeout(() => dismissToast(id), duration);
}

function dismissToast(id) {
  const idx = toasts.findIndex((t) => t.id === id);
  if (idx >= 0) toasts.splice(idx, 1);
}

/* ---------- 投递清单确认传递（职位推荐页 → 投递任务页） ---------- */

/** @type {import('./types.js').CreateTaskResponse|null} */
const pendingChecklist = ref(null);
/** 仅在本次页面会话保留待核对项，业务提交以服务端清单为准。 */
const shortlist = reactive(new Map());
const workspace = reactive({
  theme: 'system', themeBusy: false, saved: [], saving: false,
  openPosition: '', recordStatus: '', recordSince: '', savedOnly: false,
});

function applyTheme(theme) {
  workspace.theme = theme;
  const dark = theme === 'system' ? systemTheme.matches : theme === 'dark';
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
}
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
applyTheme('system');
systemTheme.addEventListener('change', () => applyTheme(workspace.theme));

async function loadPreferences() {
  try {
    const data = await request('/api/v1/workspace');
    workspace.saved = data.saved;
    applyTheme(data.theme);
  } catch {
    showToast('读取外观和收藏失败，请刷新重试', 'failure');
  }
}

async function setTheme(theme) {
  if (workspace.themeBusy) return;
  workspace.themeBusy = true;
  const previous = workspace.theme;
  applyTheme(theme);
  try {
    await request('/api/v1/workspace/appearance', { method: 'PUT', body: {theme} });
  } catch {
    applyTheme(previous);
    showToast('无法保存外观设置', 'failure');
  } finally { workspace.themeBusy = false; }
}

async function toggleBookmark(position_id) {
  if (workspace.saving) return;
  workspace.saving = true;
  try {
    const data = await request('/api/v1/workspace/bookmark', {
      method: 'PUT', body: {position_id, saved: !workspace.saved.includes(position_id)},
    });
    workspace.saved = data.saved;
  } catch (error) {
    showToast(error.message, 'failure');
  } finally { workspace.saving = false; }
}
