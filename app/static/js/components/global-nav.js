/** 仅使用内置路径，用户数据均由 Vue 作为文本插入。 */
const iconPaths = {
  home: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  file: 'M5 2h9l5 5v15H5ZM14 2v6h5M9 12h6m-6 4h6',
  jobs: 'M3 7h18v13H3zM8 7V4h8v3M3 12q9 3 18 0M12 12v3',
  search: 'M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  send: 'M21 3 10 14m11-11-7 18-4-7-7-4Z',
  chart: 'M3 3v18h18M8 16v-5m5 5V6m5 10V9',
  settings: 'M3 7h5m4 0h9M3 17h9m4 0h5M8 5h4v4H8zM12 15h4v4h-4z',
  box: 'M3 7l9-5 9 5v10l-9 5-9-5ZM3 7l9 5 9-5m-9 5v10',
  ai: 'M10 4c1 6 3 8 9 9-6 1-8 3-9 9-1-6-3-8-9-9 6-1 8-3 9-9ZM19 2v6m-3-3h6',
  light: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1',
  dark: 'M20 15A9 9 0 0 1 9 3a9.4 9.4 0 1 0 11 12Z',
  system: 'M2 4h20v13H2zM8 21h8m-4-4v4',
  star: 'M12 3l2.9 5.9 6.6.9-4.8 4.6 1.2 6.6-5.9-3.1L6.1 21l1.2-6.6-4.8-4.6 6.6-.9Z',
  arrow: 'M4 12h16m-6-6 6 6-6 6', menu:'M3 5h18M3 12h18M3 19h18',
  close: 'M6 6l12 12M6 18 18 6',
};
const UiIcon = {
  props: ['name'],
  setup: () => ({iconPaths}),
  template: `<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75"
    stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="iconPaths[name]"/></svg>`,
};
const GlobalNav = {
  props: ['current','alert','aiState'],
  setup() {
    const open = ref(false);
    const groups = [
      ['工作区', [['home','工作台','home'],['decisions','选岗助手','jobs'],['positions','职位推荐','search'],['resumes','简历中心','file']]],
      ['投递管理', [['tasks','投递任务','send'],['records','投递追踪','chart']]],
      ['设置中心', [['settings','平台与授权','settings'],['components','组件管理','box'],['ai-config','AI 模型配置','ai']]],
    ];
    const themes = [['light','浅色'],['dark','深色'],['system','跟随系统']];
    Vue.watch(currentRoute, () => { open.value = false; });
    return {open,groups,themes,workspace,setTheme};
  },
  template: `
    <nav class="global-nav" :class="{expanded:open}" aria-label="主导航" @keydown.esc="open=false">
      <div class="nav-brand">
        <a href="#/home" @click="open=false"><span class="brand-mark"><ui-icon name="send"/></span>简历智能投递</a>
        <button class="btn btn-sm nav-toggle" aria-label="展开或收起导航" :aria-expanded="open" @click="open=!open">
          <ui-icon :name="open?'close':'menu'"/>菜单
        </button>
      </div>
      <div class="nav-panel">
        <div v-for="[label,items] in groups" :key="label" class="nav-links">
          <small>{{label}}</small>
          <a v-for="[path,title,icon] in items" :key="path" :href="'#/'+path"
             :aria-current="current==='#/'+path?'page':null" class="nav-link" @click="open=false">
            <ui-icon :name="icon"/>{{title}}
            <b v-if="alert && path==='settings'" class="nav-badge" title="平台授权异常">!</b>
            <b v-if="aiState && !['off','ready'].includes(aiState) && path==='ai-config'" class="nav-badge" title="模型异常">!</b>
            <i v-if="aiState==='ready'&&path==='ai-config'" class="online-dot" title="AI 可用"></i>
          </a>
        </div>
        <div class="appearance">
          <small>外观</small>
          <div class="segments" role="group" aria-label="外观">
            <button v-for="[key,label] in themes" :key="key" :aria-label="label" :title="label"
              :disabled="workspace.themeBusy" :aria-pressed="workspace.theme===key" @click="setTheme(key)">
              <ui-icon :name="key"/>{{label}}
            </button>
          </div>
        </div>
      </div>
    </nav>`,
};
