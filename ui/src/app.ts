import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from '@modelcontextprotocol/ext-apps';

interface HttpErrorInfo {
  id?: number;
  ts?: string;
  code?: number | string;
  model?: string;
  tool?: string;
  message?: string;
}

interface AlertState {
  level: 'OK' | 'WARN_80' | 'CRIT_95' | 'BLOCKED_100' | string;
  blocked: boolean;
  ratio: number;
  percent: number;
  title: string;
  message: string;
  last_http_error?: HttpErrorInfo | null;
}

interface StageSpec {
  label?: string;
  per_call_cap_twd?: number;
  total_cap_twd?: number;
  monthly_cap_twd?: number;
  credit_pool_twd?: number;
  credit_expiry_note?: string;
}

interface BudgetState {
  active_stage: string;
  stage_label: string;
  active_cap_twd: number;
  per_call_cap_twd: number;
  ledger_spend_twd: number;
  external_spend_offset_twd: number;
  external_calibrated_at?: string | null;
  external_calibration_note?: string | null;
  effective_spend_twd: number;
  remaining_twd: number;
  usd_to_twd: number;
  credit_pool_twd?: number;
  credit_expiry_note?: string;
  stages?: {
    stage1_credits_burn_down?: StageSpec;
    stage2_monthly_free_grant?: StageSpec;
  };
}

interface KeysState {
  paid_configured: boolean;
  paid_source: string;
  free_configured: boolean;
  free_source: string;
  api_keys_file_exists: boolean;
}

interface CliToolInfo {
  available: boolean;
  path?: string;
}

interface CliState {
  gemini_cli?: CliToolInfo;
  colab_cli?: CliToolInfo;
}

interface BranchResource {
  id: string;
  name: string;
  tool?: string;
  status?: string;
}

interface BranchState {
  id: string;
  name: string;
  billing_pool?: string;
  call_count: number;
  spend_twd: number;
  rag_store_count?: number;
  resources?: BranchResource[];
}

interface BreakdownItem {
  client?: string;
  role?: string;
  model?: string;
  calls: number;
  spend_twd: number;
  input_tokens?: number;
  output_tokens?: number;
}

interface BreakdownState {
  by_client?: BreakdownItem[];
  by_role?: BreakdownItem[];
  by_model?: BreakdownItem[];
}

interface RagStoreItem {
  store_name: string;
  remote_name?: string;
  display_name?: string;
  file_count?: number;
  embedding_model?: string;
  updated_at?: string;
}

interface RecentCall {
  id?: number;
  ts?: string;
  client?: string;
  role?: string;
  tool?: string;
  branch?: string;
  model?: string;
  input_tokens?: number;
  output_tokens?: number;
  est_twd?: number;
  status?: string;
  output_file?: string;
  note?: string;
}

interface McpServerEntry {
  name: string;
  source?: string;
}

interface InventoryState {
  workspace_skills_count: number;
  user_skills_count: number;
  plugin_skills_count: number;
  total_skills_count: number;
  plugins_count: number;
  mcp_servers_count: number;
  gemini_notebook_mcp_enabled: boolean;
  workspace_skills?: string[];
  user_skills?: string[];
  plugin_skills?: string[];
  plugins?: string[];
  mcp_servers?: McpServerEntry[];
  host_telemetry_note?: string;
}

interface LinksState {
  ai_studio_usage?: string;
  ai_studio_apikey?: string;
  gcp_billing_budgets?: string;
  gemini_notebook?: string;
  local_dashboard?: string;
}

interface RoutingState {
  mode: 'off' | 'rules' | 'smart' | string;
  mode_label?: string;
  confidence_threshold?: number;
  decision_model?: string;
}

interface DashboardState {
  schema_version?: string;
  generated_at?: string;
  gateway_dir?: string;
  routing?: RoutingState;
  alert: AlertState;
  budget: BudgetState;
  keys?: KeysState;
  cli?: CliState;
  branches?: BranchState[];
  breakdown?: BreakdownState;
  rag_stores?: RagStoreItem[];
  recent_calls?: RecentCall[];
  inventory?: InventoryState;
  links?: LinksState;
}

type RuntimeMode = 'mcp' | 'standalone';

let runtimeMode: RuntimeMode = 'standalone';
let mcpApp: App | null = null;
let latestState: DashboardState | null = null;
let receivedInitialToolResult = false;
let toastTimer: number | null = null;
let busy = false;

const $ = <T extends HTMLElement = HTMLElement>(id: string): T => {
  const el = document.getElementById(id);
  if (!el) throw new Error(`Missing DOM element #${id}`);
  return el as T;
};

function fmtTwd(val: unknown): string {
  const n = typeof val === 'number' && Number.isFinite(val) ? val : Number(val || 0);
  const safe = Number.isFinite(n) ? n : 0;
  return `NT$${safe.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function fmtInt(val: unknown): string {
  const n = typeof val === 'number' && Number.isFinite(val) ? Math.round(val) : Math.round(Number(val || 0));
  return Number.isFinite(n) ? n.toLocaleString('en-US') : '0';
}

function fmtTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const pad = (x: number) => String(x).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function showToast(msg: string, isError = false): void {
  const el = $('toast');
  el.textContent = msg;
  el.classList.remove('hidden', 'toast-error');
  if (isError) el.classList.add('toast-error');
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    el.classList.add('hidden');
  }, 4200);
}

function setBusy(nextBusy: boolean): void {
  busy = nextBusy;
  ($('btn-refresh') as HTMLButtonElement).disabled = nextBusy;
  ($('btn-stage-1') as HTMLButtonElement).disabled = nextBusy;
  ($('btn-stage-2') as HTMLButtonElement).disabled = nextBusy;
  ($('btn-route-off') as HTMLButtonElement).disabled = nextBusy;
  ($('btn-route-rules') as HTMLButtonElement).disabled = nextBusy;
  ($('btn-route-smart') as HTMLButtonElement).disabled = nextBusy;
  ($('btn-calibrate') as HTMLButtonElement).disabled = nextBusy;
}

function extractDashboardState(toolResult: unknown): DashboardState | null {
  if (!toolResult || typeof toolResult !== 'object') return null;
  const r = toolResult as Record<string, unknown>;
  if (r.structuredContent && typeof r.structuredContent === 'object') {
    const sc = r.structuredContent as Record<string, unknown>;
    if ('alert' in sc && 'budget' in sc) {
      return sc as unknown as DashboardState;
    }
  }
  if ('alert' in r && 'budget' in r) {
    return r as unknown as DashboardState;
  }
  if (Array.isArray(r.content)) {
    for (const block of r.content) {
      if (block && typeof block === 'object' && typeof (block as Record<string, unknown>).text === 'string') {
        const text = ((block as Record<string, unknown>).text as string).trim();
        if (text.startsWith('{') && text.endsWith('}')) {
          try {
            const parsed = JSON.parse(text);
            if (parsed && typeof parsed === 'object' && 'alert' in parsed && 'budget' in parsed) {
              return parsed as DashboardState;
            }
          } catch {
            // ignore non-JSON text
          }
        }
      }
    }
  }
  return null;
}

function setPill(el: HTMLElement, text: string, variant: 'ok' | 'warn' | 'danger' | 'info' | 'neutral'): void {
  el.textContent = text;
  el.className = `pill pill-${variant}`;
}

function renderStatusDot(status?: string): HTMLElement {
  const dot = document.createElement('span');
  const s = (status || '').toLowerCase();
  let cls = 'dot-ready';
  if (s.includes('unconfigured') || s.includes('missing') || s.includes('disabled') || s.includes('unavailable') || s.includes('off')) {
    cls = 'dot-off';
  } else if (s.includes('warn') || s.includes('optional') || s.includes('blocked') || s.includes('host')) {
    cls = 'dot-warn';
  }
  dot.className = `status-dot ${cls}`;
  return dot;
}

function renderBreakdownList(
  container: HTMLElement,
  items: BreakdownItem[] | undefined,
  labelKey: 'client' | 'role' | 'model',
  emptyText: string
): void {
  container.textContent = '';
  if (!items || items.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'empty-hint';
    empty.textContent = emptyText;
    container.appendChild(empty);
    return;
  }

  const maxSpend = Math.max(...items.map((x) => Math.max(0, Number(x.spend_twd || 0))), 0.01);
  const maxCalls = Math.max(...items.map((x) => Math.max(0, Number(x.calls || 0))), 1);
  const useCalls = items.every((x) => Number(x.spend_twd || 0) === 0);

  for (const item of items) {
    const row = document.createElement('div');
    row.className = 'bar-row';

    const head = document.createElement('div');
    head.className = 'bar-row-head';

    const code = document.createElement('code');
    code.textContent = String(item[labelKey] || 'unknown');

    const meta = document.createElement('span');
    meta.className = 'bar-row-meta';
    const tokenPart =
      item.input_tokens !== undefined || item.output_tokens !== undefined
        ? ` · ${fmtInt(item.input_tokens)}/${fmtInt(item.output_tokens)} tok`
        : '';
    meta.textContent = `${fmtInt(item.calls)} 次 · ${fmtTwd(item.spend_twd)}${tokenPart}`;

    head.appendChild(code);
    head.appendChild(meta);

    const track = document.createElement('div');
    track.className = 'bar-track';

    const inner = document.createElement('div');
    inner.className = 'bar-inner';
    const pct = useCalls
      ? Math.min(100, (Number(item.calls || 0) / maxCalls) * 100)
      : Math.min(100, (Number(item.spend_twd || 0) / maxSpend) * 100);
    inner.style.width = `${Math.max(pct, 3).toFixed(1)}%`;

    track.appendChild(inner);
    row.appendChild(head);
    row.appendChild(track);
    container.appendChild(row);
  }
}

function renderTagCloud(container: HTMLElement, items: string[] | undefined, emptyText: string): void {
  container.textContent = '';
  if (!items || items.length === 0) {
    const empty = document.createElement('span');
    empty.className = 'empty-hint';
    empty.textContent = emptyText;
    container.appendChild(empty);
    return;
  }
  for (const name of items) {
    const tag = document.createElement('span');
    tag.className = 'tag-item';
    tag.textContent = name;
    container.appendChild(tag);
  }
}

function renderDashboard(state: DashboardState): void {
  latestState = state;

  // Header metadata
  $('updated-at').textContent = `更新：${fmtTime(state.generated_at)}`;

  if (state.keys) {
    if (state.keys.paid_configured) {
      setPill($('key-badge'), `Paid Key 就緒 (${state.keys.paid_source})`, 'ok');
    } else {
      setPill($('key-badge'), 'Paid Key 未設定', 'warn');
    }
  }

  if (state.cli) {
    const g = state.cli.gemini_cli;
    const c = state.cli.colab_cli;
    setPill($('cli-gemini-badge'), g?.available ? 'gemini CLI 就緒' : 'gemini CLI 未裝', g?.available ? 'ok' : 'neutral');
    if (g?.path) $('cli-gemini-badge').title = g.path;
    setPill($('cli-colab-badge'), c?.available ? 'Colab CLI 就緒' : 'Colab CLI 選配', c?.available ? 'ok' : 'neutral');
    if (c?.path) $('cli-colab-badge').title = c.path;
  }

  // Top Alert Banner
  const alert = state.alert;
  const banner = $('alert-banner');
  banner.className = 'alert-banner';
  const fill = $('budget-bar-fill');
  fill.className = 'progress-fill';

  const level = (alert?.level || 'OK').toUpperCase();
  if (level === 'BLOCKED_100' || alert?.blocked) {
    banner.classList.add('alert-crimson');
    fill.classList.add('fill-blocked');
  } else if (level === 'CRIT_95') {
    banner.classList.add('alert-crit');
    fill.classList.add('fill-crit');
  } else if (level === 'WARN_80') {
    banner.classList.add('alert-warn');
    fill.classList.add('fill-warn');
  } else {
    banner.classList.add('alert-ok');
    fill.classList.add('fill-ok');
  }

  const pctNum = Number.isFinite(alert?.percent) ? alert.percent : (alert?.ratio || 0) * 100;
  $('alert-title').textContent = alert?.title || `預算狀態：${level}`;
  $('alert-desc').textContent = alert?.message || '';
  $('alert-pct').textContent = `${pctNum.toFixed(1)}%`;

  // HTTP 402/429 Alert Banner
  const rateBanner = $('rate-alert-banner');
  if (alert?.last_http_error) {
    const err = alert.last_http_error;
    rateBanner.classList.remove('hidden');
    $('rate-alert-title').textContent = `最近 HTTP ${err.code || '402/429'} 煞停紀錄（${fmtTime(err.ts)}）`;
    $('rate-alert-desc').textContent = `工具 ${err.tool || '-'} / 模型 ${err.model || '-'}：${err.message || '已立即停止，嚴禁繞過上限。'}`;
  } else {
    rateBanner.classList.add('hidden');
  }

  // Budget Hero
  const b = state.budget;
  $('stage-subtitle').textContent = b.stage_label || b.active_stage;
  $('val-effective-spend').textContent = fmtTwd(b.effective_spend_twd);
  $('val-active-cap').textContent = fmtTwd(b.active_cap_twd);
  $('val-ledger-spend').textContent = fmtTwd(b.ledger_spend_twd);
  $('val-external-offset').textContent = fmtTwd(b.external_spend_offset_twd);
  $('val-remaining').textContent = fmtTwd(b.remaining_twd);
  $('val-per-call').textContent = `${fmtTwd(b.per_call_cap_twd)} / ${Number(b.usd_to_twd || 33).toFixed(1)}`;
  $('val-expiry-note').textContent = b.credit_expiry_note || '請於 Google AI Studio 確認抵免額到期日';
  const calNote = b.external_calibration_note ? `（${b.external_calibration_note}）` : '';
  $('val-calibrated-at').textContent = b.external_calibrated_at
    ? `${fmtTime(b.external_calibrated_at)}${calNote}`
    : '尚未校正';

  const clampedPct = Math.max(0, Math.min(100, pctNum));
  fill.style.width = `${clampedPct.toFixed(1)}%`;
  $('budget-progressbar').setAttribute('aria-valuenow', clampedPct.toFixed(1));

  // Stage buttons active state
  const btnS1 = $('btn-stage-1');
  const btnS2 = $('btn-stage-2');
  const s1Cap = b.stages?.stage1_credits_burn_down?.total_cap_twd ?? 2400;
  const s2Cap = b.stages?.stage2_monthly_free_grant?.monthly_cap_twd ?? 300;
  btnS1.textContent = `Stage 1 · NT$${fmtInt(s1Cap)}`;
  btnS2.textContent = `Stage 2 · NT$${fmtInt(s2Cap)}/月`;
  btnS1.classList.toggle('active', b.active_stage === 'stage1_credits_burn_down');
  btnS2.classList.toggle('active', b.active_stage === 'stage2_monthly_free_grant');

  // Three-stage routing mode state
  const r = state.routing || { mode: 'rules', mode_label: '規則式分流（零 API 成本）' };
  $('routing-subtitle').textContent = r.mode_label || r.mode;
  $('btn-route-off').classList.toggle('active', r.mode === 'off');
  $('btn-route-rules').classList.toggle('active', r.mode === 'rules');
  $('btn-route-smart').classList.toggle('active', r.mode === 'smart');

  // Pre-fill offset placeholder with current offset
  const offsetInput = $('input-offset') as HTMLInputElement;
  if (!offsetInput.value && Number(b.external_spend_offset_twd || 0) > 0) {
    offsetInput.placeholder = `目前校正值：${Number(b.external_spend_offset_twd).toFixed(2)}`;
  }

  // 4-Branch / 14-Resource Cards
  const branchesGrid = $('branches-grid');
  branchesGrid.textContent = '';
  const branches = state.branches || [];
  if (branches.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'empty-hint';
    empty.textContent = '尚無分枝資料';
    branchesGrid.appendChild(empty);
  } else {
    for (const br of branches) {
      const card = document.createElement('article');
      card.className = 'branch-card';

      const top = document.createElement('div');
      top.className = 'branch-top';

      const titleWrap = document.createElement('div');
      const title = document.createElement('div');
      title.className = 'branch-title';
      title.textContent = br.name;

      const quota = document.createElement('div');
      quota.className = 'branch-quota';
      quota.textContent = br.billing_pool || '';

      titleWrap.appendChild(title);
      titleWrap.appendChild(quota);
      top.appendChild(titleWrap);

      if (typeof br.rag_store_count === 'number') {
        const pill = document.createElement('span');
        pill.className = 'pill pill-info';
        pill.textContent = `${br.rag_store_count} 庫`;
        top.appendChild(pill);
      }

      const stats = document.createElement('div');
      stats.className = 'branch-stats';
      const callsSpan = document.createElement('span');
      callsSpan.textContent = `呼叫 ${fmtInt(br.call_count)} 次`;
      const spendSpan = document.createElement('span');
      spendSpan.textContent = `估計 ${fmtTwd(br.spend_twd)}`;
      stats.appendChild(callsSpan);
      stats.appendChild(spendSpan);

      const resWrap = document.createElement('div');
      resWrap.className = 'branch-resources';
      for (const res of br.resources || []) {
        const chip = document.createElement('span');
        chip.className = 'res-chip';
        chip.title = `${res.name}${res.tool ? ` (${res.tool})` : ''}${res.status ? ` · ${res.status}` : ''}`;
        chip.appendChild(renderStatusDot(res.status));
        const label = document.createElement('span');
        label.textContent = res.name;
        chip.appendChild(label);
        resWrap.appendChild(chip);
      }

      card.appendChild(top);
      card.appendChild(stats);
      card.appendChild(resWrap);
      branchesGrid.appendChild(card);
    }
  }

  // Breakdown
  const bd = state.breakdown || {};
  const totalCalls = (bd.by_client || []).reduce((acc, x) => acc + Number(x.calls || 0), 0);
  setPill($('total-calls-badge'), `${fmtInt(totalCalls)} 次累計呼叫`, totalCalls > 0 ? 'info' : 'neutral');
  renderBreakdownList($('client-breakdown'), bd.by_client, 'client', '尚無客戶端呼叫紀錄');
  renderBreakdownList($('role-breakdown'), bd.by_role, 'role', '尚無 Swarm 角色呼叫紀錄');
  renderBreakdownList($('model-breakdown'), bd.by_model, 'model', '尚無模型呼叫紀錄');

  // Local Inventory
  const inv = state.inventory;
  if (inv) {
    $('inv-total-skills-cnt').textContent = fmtInt(inv.total_skills_count);
    $('inv-ws-skills-cnt').textContent = fmtInt(inv.workspace_skills_count);
    $('inv-plugins-cnt').textContent = fmtInt(inv.plugins_count);
    $('inv-mcps-cnt').textContent = fmtInt(inv.mcp_servers_count);

    setPill(
      $('notebook-mcp-badge'),
      inv.gemini_notebook_mcp_enabled ? 'Gemini Notebook MCP 已啟用' : 'Gemini Notebook MCP 未啟用（選配）',
      inv.gemini_notebook_mcp_enabled ? 'ok' : 'neutral'
    );

    $('summary-ws-skills').textContent = `專案 Skills（${fmtInt(inv.workspace_skills_count)}）`;
    $('summary-user-skills').textContent = `使用者全域 Skills（${fmtInt(inv.user_skills_count)}）＋ Plugin Skills（${fmtInt(inv.plugin_skills_count)}）`;
    $('summary-plugins').textContent = `已安裝 Plugins（${fmtInt(inv.plugins_count)}）`;
    $('summary-mcps').textContent = `已設定 MCP Servers（${fmtInt(inv.mcp_servers_count)}）`;

    renderTagCloud($('inv-ws-skills-list'), inv.workspace_skills, '無專案 Skills');
    renderTagCloud(
      $('inv-user-skills-list'),
      [...(inv.user_skills || []), ...(inv.plugin_skills || []).map((s) => `plugin:${s}`)],
      '無全域／Plugin Skills'
    );
    renderTagCloud($('inv-plugins-list'), inv.plugins, '無已安裝 Plugins');
    renderTagCloud(
      $('inv-mcps-list'),
      (inv.mcp_servers || []).map((m) => (m.source ? `${m.name} (${m.source})` : m.name)),
      '無已設定 MCP Servers'
    );

    if (inv.host_telemetry_note) {
      $('host-telemetry-note').textContent = inv.host_telemetry_note;
    }
  }

  // RAG Stores
  const ragStores = state.rag_stores || [];
  setPill($('rag-stores-badge'), `${fmtInt(ragStores.length)} 座知識庫`, ragStores.length > 0 ? 'ok' : 'info');
  const ragContainer = $('rag-stores-container');
  ragContainer.textContent = '';
  if (ragStores.length === 0) {
    const empty = document.createElement('div');
    empty.className = 'empty-hint';
    empty.textContent = '尚未建立本機登錄之 File Search 知識庫；可透過 google_rag_store_manage 上傳 PDF 一次建庫（$0.15/1M tokens，儲存與查詢免費）。';
    ragContainer.appendChild(empty);
  } else {
    for (const st of ragStores) {
      const box = document.createElement('div');
      box.className = 'rag-item';

      const head = document.createElement('div');
      head.className = 'rag-item-head';
      const title = document.createElement('span');
      title.textContent = st.display_name || st.store_name;
      const badge = document.createElement('span');
      badge.className = 'pill pill-ok';
      badge.textContent = `${fmtInt(st.file_count)} 檔`;
      head.appendChild(title);
      head.appendChild(badge);

      const meta = document.createElement('div');
      meta.className = 'rag-item-meta';
      meta.textContent = `${st.store_name} · ${st.embedding_model || 'gemini-embedding-2'} · ${fmtTime(st.updated_at)}`;

      box.appendChild(head);
      box.appendChild(meta);
      ragContainer.appendChild(box);
    }
  }

  // Recent Calls Table
  const calls = state.recent_calls || [];
  $('ledger-count-hint').textContent = `最近 ${calls.length} 筆`;
  const tbody = $('ledger-tbody');
  tbody.textContent = '';
  if (calls.length === 0) {
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.colSpan = 8;
    td.className = 'empty-cell';
    td.textContent = '尚無調用紀錄。當 Antigravity 或 Claude Code 呼叫 google-ai-router 工具時將即時寫入帳本。';
    tr.appendChild(td);
    tbody.appendChild(tr);
  } else {
    for (const c of calls) {
      const tr = document.createElement('tr');

      const tdTime = document.createElement('td');
      tdTime.style.whiteSpace = 'nowrap';
      tdTime.textContent = fmtTime(c.ts);

      const tdWho = document.createElement('td');
      const codeWho = document.createElement('code');
      codeWho.textContent = `${c.client || '-'} / ${c.role || '-'}`;
      tdWho.appendChild(codeWho);

      const tdTool = document.createElement('td');
      const codeTool = document.createElement('code');
      codeTool.textContent = c.tool || '-';
      tdTool.appendChild(codeTool);
      if (c.branch) {
        const brNote = document.createElement('div');
        brNote.className = 'section-hint';
        brNote.textContent = c.branch;
        tdTool.appendChild(brNote);
      }

      const tdModel = document.createElement('td');
      const codeModel = document.createElement('code');
      codeModel.textContent = c.model || '-';
      tdModel.appendChild(codeModel);

      const tdTok = document.createElement('td');
      tdTok.className = 'num';
      tdTok.textContent = `${fmtInt(c.input_tokens)} / ${fmtInt(c.output_tokens)}`;

      const tdCost = document.createElement('td');
      tdCost.className = 'num';
      tdCost.textContent = fmtTwd(c.est_twd);

      const tdStatus = document.createElement('td');
      const stPill = document.createElement('span');
      const stText = String(c.status || 'ok').toUpperCase();
      let stVar: 'ok' | 'warn' | 'danger' | 'neutral' = 'ok';
      if (stText.includes('BLOCK') || stText.includes('402') || stText.includes('429') || stText.includes('ERR')) {
        stVar = 'danger';
      } else if (stText.includes('WARN') || stText.includes('SKIP')) {
        stVar = 'warn';
      }
      setPill(stPill, stText, stVar);
      tdStatus.appendChild(stPill);

      const tdNote = document.createElement('td');
      const parts: string[] = [];
      if (c.note) parts.push(c.note);
      if (c.output_file) parts.push(`→ ${c.output_file}`);
      tdNote.textContent = parts.join(' ') || '—';

      tr.append(tdTime, tdWho, tdTool, tdModel, tdTok, tdCost, tdStatus, tdNote);
      tbody.appendChild(tr);
    }
  }

  // Dynamic Links
  if (state.links) {
    if (state.links.ai_studio_usage) $('link-ai-usage').dataset.url = state.links.ai_studio_usage;
    if (state.links.ai_studio_apikey) $('link-ai-apikey').dataset.url = state.links.ai_studio_apikey;
    if (state.links.gcp_billing_budgets) $('link-gcp-billing').dataset.url = state.links.gcp_billing_budgets;
    if (state.links.gemini_notebook) $('link-notebook').dataset.url = state.links.gemini_notebook;
  }
}

async function fetchDashboardState(): Promise<void> {
  if (busy) return;
  setBusy(true);
  try {
    if (runtimeMode === 'mcp' && mcpApp) {
      const res = await mcpApp.callServerTool({
        name: 'app_get_dashboard_state',
        arguments: {},
      });
      const state = extractDashboardState(res);
      if (!state) throw new Error('MCP 工具回傳格式異常');
      renderDashboard(state);
    } else {
      const resp = await fetch('/api/status', { cache: 'no-store' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = (await resp.json()) as DashboardState;
      renderDashboard(data);
    }
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    showToast(`讀取儀表板狀態失敗：${msg}`, true);
  } finally {
    setBusy(false);
  }
}

async function switchBudgetStage(stage: string): Promise<void> {
  if (busy) return;
  if (latestState?.budget?.active_stage === stage) {
    showToast('目前已位於此預算階段。');
    return;
  }
  setBusy(true);
  try {
    if (runtimeMode === 'mcp' && mcpApp) {
      const res = await mcpApp.callServerTool({
        name: 'app_switch_budget_stage',
        arguments: { stage },
      });
      const state = extractDashboardState(res);
      if (!state) throw new Error('切換階段回傳格式異常');
      renderDashboard(state);
    } else {
      const resp = await fetch('/api/stage', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stage }),
      });
      if (!resp.ok) {
        const detail = await resp.text();
        throw new Error(`HTTP ${resp.status} ${detail}`);
      }
      const data = (await resp.json()) as DashboardState;
      renderDashboard(data);
    }
    showToast(
      stage === 'stage1_credits_burn_down'
        ? '已切換至 Stage 1（NT$2,400 安全消耗 NT$2.7K 抵免額）。'
        : '已切換至 Stage 2（每月 NT$300 免費贈額上限）。'
    );
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    showToast(`切換預算階段失敗：${msg}`, true);
  } finally {
    setBusy(false);
  }
}

async function switchRoutingMode(mode: string): Promise<void> {
  if (busy) return;
  if (latestState?.routing?.mode === mode) {
    showToast(`目前已是 ${mode} 分流模式。`);
    return;
  }
  setBusy(true);
  try {
    if (runtimeMode === 'mcp' && mcpApp) {
      const res = await mcpApp.callServerTool({
        name: 'app_set_routing_mode',
        arguments: { mode },
      });
      const state = extractDashboardState(res);
      if (!state) throw new Error('切換分流模式回傳格式異常');
      renderDashboard(state);
    } else {
      const resp = await fetch('/api/routing-mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }),
      });
      if (!resp.ok) {
        const detail = await resp.text();
        throw new Error(`HTTP ${resp.status} ${detail}`);
      }
      const data = (await resp.json()) as DashboardState;
      renderDashboard(data);
    }
    const labels: Record<string, string> = {
      off: '已關閉自動分流（off），僅於明確指定時派工。',
      rules: '已切換為規則式分流（rules，$0 API 成本）。',
      smart: '已切換為智慧式分流（smart，模糊任務才呼叫 Decisions API）。',
    };
    showToast(labels[mode] || `已切換分流模式：${mode}`);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    showToast(`切換分流模式失敗：${msg}`, true);
  } finally {
    setBusy(false);
  }
}

async function submitCalibration(offsetTwd: number, note: string): Promise<void> {
  if (busy) return;
  setBusy(true);
  try {
    if (runtimeMode === 'mcp' && mcpApp) {
      const res = await mcpApp.callServerTool({
        name: 'app_calibrate_spend',
        arguments: { external_spend_twd: offsetTwd, note },
      });
      const state = extractDashboardState(res);
      if (!state) throw new Error('校正回傳格式異常');
      renderDashboard(state);
    } else {
      const resp = await fetch('/api/calibrate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ external_spend_twd: offsetTwd, note }),
      });
      if (!resp.ok) {
        const detail = await resp.text();
        throw new Error(`HTTP ${resp.status} ${detail}`);
      }
      const data = (await resp.json()) as DashboardState;
      renderDashboard(data);
    }
    showToast(`已套用 AI Studio 外部花費校正：${fmtTwd(offsetTwd)}`);
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    showToast(`套用校正失敗：${msg}`, true);
  } finally {
    setBusy(false);
  }
}

async function openExternalUrl(url: string): Promise<void> {
  if (!url || !/^https?:\/\//i.test(url)) return;
  if (runtimeMode === 'mcp' && mcpApp) {
    try {
      const caps = mcpApp.getHostCapabilities();
      if (caps?.openLinks) {
        await mcpApp.openLink({ url });
        return;
      }
      await mcpApp.openLink({ url });
      return;
    } catch {
      // Fall through to window.open if host rejects
    }
  }
  window.open(url, '_blank', 'noopener,noreferrer');
}

function applyHostContext(ctx: ReturnType<App['getHostContext']>): void {
  if (!ctx) return;
  if (ctx.theme) {
    applyDocumentTheme(ctx.theme);
    document.documentElement.setAttribute('data-theme', ctx.theme);
  }
  if (ctx.styles?.variables) {
    applyHostStyleVariables(ctx.styles.variables);
  }
}

function wireEvents(): void {
  $('btn-refresh').addEventListener('click', () => {
    void fetchDashboardState();
  });

  $('btn-stage-1').addEventListener('click', () => {
    void switchBudgetStage('stage1_credits_burn_down');
  });

  $('btn-stage-2').addEventListener('click', () => {
    void switchBudgetStage('stage2_monthly_free_grant');
  });

  $('btn-route-off').addEventListener('click', () => {
    void switchRoutingMode('off');
  });
  $('btn-route-rules').addEventListener('click', () => {
    void switchRoutingMode('rules');
  });
  $('btn-route-smart').addEventListener('click', () => {
    void switchRoutingMode('smart');
  });

  $('calibrate-form').addEventListener('submit', (ev) => {
    ev.preventDefault();
    const raw = ($('input-offset') as HTMLInputElement).value.trim();
    const val = Number(raw);
    if (raw === '' || !Number.isFinite(val) || val < 0) {
      showToast('請輸入大於或等於 0 的外部花費校正金額（NT$）。', true);
      return;
    }
    const note = ($('input-note') as HTMLInputElement).value.trim();
    void submitCalibration(val, note);
  });

  $('btn-theme').addEventListener('click', () => {
    const cur = document.documentElement.getAttribute('data-theme');
    const next = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
  });

  document.querySelectorAll<HTMLButtonElement>('.link-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const url = btn.dataset.url || '';
      void openExternalUrl(url);
    });
  });
}

async function initStandaloneMode(): Promise<void> {
  runtimeMode = 'standalone';
  mcpApp = null;
  setPill($('mode-badge'), '本機瀏覽器模式 (127.0.0.1)', 'info');
  $('btn-theme').classList.remove('hidden');

  const prefersDark =
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.setAttribute('data-theme', prefersDark ? 'dark' : 'light');

  await fetchDashboardState();
}

async function initMcpAppMode(): Promise<boolean> {
  const app = new App({ name: 'Google AI 資源中心', version: '1.0.0' }, {});

  // Register ALL handlers BEFORE connect() so no initial notification is missed
  app.ontoolinput = () => {
    $('alert-title').textContent = '正在載入最新 Google AI 資源狀態…';
  };

  app.ontoolresult = (result) => {
    const state = extractDashboardState(result);
    if (state) {
      receivedInitialToolResult = true;
      renderDashboard(state);
    }
  };

  app.ontoolcancelled = () => {
    showToast('工具請求已取消。', true);
  };

  app.onhostcontextchanged = (ctx) => {
    if (ctx.theme) {
      applyDocumentTheme(ctx.theme);
      document.documentElement.setAttribute('data-theme', ctx.theme);
    }
    if (ctx.styles?.variables) {
      applyHostStyleVariables(ctx.styles.variables);
    }
  };

  // Connect with a safety timeout so non-MCP iframe embeds fall back gracefully
  const connectTimeout = new Promise<never>((_, reject) => {
    window.setTimeout(() => reject(new Error('MCP host handshake timeout')), 2500);
  });

  try {
    await Promise.race([app.connect(), connectTimeout]);
  } catch {
    return false;
  }

  mcpApp = app;
  runtimeMode = 'mcp';
  setPill($('mode-badge'), 'Antigravity MCP App', 'ok');
  applyHostContext(app.getHostContext());

  // If ontoolresult didn't immediately deliver data (e.g. direct reload), pull via app-only tool
  window.setTimeout(() => {
    if (!receivedInitialToolResult && !latestState) {
      void fetchDashboardState();
    }
  }, 250);

  return true;
}

async function boot(): Promise<void> {
  wireEvents();

  const isEmbedded = window.parent !== window;
  if (isEmbedded) {
    const connected = await initMcpAppMode();
    if (connected) return;
  }

  await initStandaloneMode();
}

void boot();
