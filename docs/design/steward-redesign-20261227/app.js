/* Node Steward 重设计原型 — 交互与渲染 */
(function () {
  const SD = window.SD;
  const NOW = SD.now;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) =>
    String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  const ICON = {
    overview:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M4 13h6V4H4zM14 20h6v-9h-6zM4 20h6v-3H4zM14 7h6V4h-6z"/></svg>',
    subscriptions:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3 3 8l9 5 9-5-9-5Z"/><path d="m3 13 9 5 9-5"/></svg>',
    nodes:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="5" r="2.2"/><circle cx="5" cy="19" r="2.2"/><circle cx="19" cy="19" r="2.2"/><path d="M12 7.2 6 17M12 7.2 18 17"/></svg>',
    publish:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12 20 4l-5 16-4-6-7-2Z"/></svg>',
    settings:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/></svg>',
    refresh:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/></svg>',
    trash:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M9 7V5h6v2M7 7l1 12h8l1-12"/></svg>',
    bolt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><path d="M13 3 5 13h5l-1 8 8-10h-5l1-8Z"/></svg>',
    search:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/></svg>',
    alert:
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M12 4 3 20h18L12 4Z"/><path d="M12 10v4M12 17.2v.2"/></svg>',
    arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>',
    moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/></svg>',
    sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M19 5l-1.5 1.5M6.5 17.5 5 19"/></svg>',
    lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
  };

  const NAV = [
    { id: 'overview', href: '#/', label: '总览', icon: 'overview' },
    { id: 'subscriptions', href: '#/subscriptions', label: '订阅', icon: 'subscriptions' },
    { id: 'nodes', href: '#/nodes', label: '节点', icon: 'nodes' },
    { id: 'publish', href: '#/publish', label: '发布', icon: 'publish' },
    { id: 'settings', href: '#/settings', label: '设置', icon: 'settings' },
  ];

  const STATE_LABEL = { ok: '可用', degraded: '低可用', dead: '无可用节点', expired: '已过期' };
  const BIZ_LABEL = { AI: 'AI', YOUTUBE: 'YouTube', SPOTIFY: 'Spotify', X: 'X' };
  const BIZ_ORDER = ['AI', 'YOUTUBE', 'SPOTIFY', 'X'];

  const state = { subTab: 'all', subQ: '', nodeQ: '', nodeBiz: 'all', nodeGrade: 'all', nodeSrc: 'all' };

  // ───────── helpers ─────────
  function ago(ts) {
    const d = NOW - ts;
    if (d < 60) return '刚刚';
    if (d < 3600) return Math.round(d / 60) + ' 分钟前';
    if (d < 86400) return Math.round(d / 3600) + ' 小时前';
    return Math.round(d / 86400) + ' 天前';
  }
  function clock(ts) {
    const d = new Date(ts * 1000);
    return String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
  }
  function pct(a, b) {
    return b > 0 ? Math.round((a / b) * 100) : 0;
  }
  function bizChips(biz) {
    return (
      '<span class="biz">' +
      BIZ_ORDER.map((k) => {
        const n = (biz && biz[k]) || 0;
        return n ? `<span class="hot">${BIZ_LABEL[k]} ${n}</span>` : `<span class="zero">${BIZ_LABEL[k]}</span>`;
      }).join('') +
      '</span>'
    );
  }
  function spark(arr, accent) {
    const max = Math.max(1, ...arr);
    return (
      '<span class="spark">' +
      arr
        .map((v) => `<i class="${v > 0 ? (accent ? 'acc' : 'on') : ''}" style="height:${Math.max(2, Math.round((v / max) * 22))}px"></i>`)
        .join('') +
      '</span>'
    );
  }
  function ratio(a, b, accent) {
    const p = pct(a, b);
    return `<span class="ratio"><span class="bar ${accent ? 'accent' : ''}"><i style="width:${p}%"></i></span><span class="val">${a}/${b}</span></span>`;
  }
  function nameHtml(name) {
    const [body, biz] = name.split(' · ');
    const parts = body.split('-');
    let feat = null;
    let region;
    if (parts.length > 1 && !/\d{2}$/.test(parts[parts.length - 1])) {
      feat = parts.pop();
    }
    region = parts.pop();
    const src = parts.join('-');
    return (
      `<span class="n-src">${esc(src)}</span><span class="n-region">-${esc(region)}</span>` +
      (feat ? `<span class="n-feat">-${esc(feat)}</span>` : '') +
      (biz ? `<span class="n-biz"> · ${esc(biz)}</span>` : '')
    );
  }
  function expireCell(s) {
    if (s.expire) {
      const days = Math.round((s.expire - NOW) / 86400);
      return `<span class="num">${days > 0 ? days + ' 天' : '已过期'}</span>` + (s.traffic_pct != null ? `<span class="num" style="color:var(--muted);margin-left:6px">${s.traffic_pct}%</span>` : '');
    }
    if (s.traffic_pct != null) return `<span class="num">${s.traffic_pct}% 流量</span>`;
    return '<span class="num" style="color:var(--faint)">—</span>';
  }

  // ───────── mobile cards（≤900px 用卡片代替表格） ─────────
  function nodeBiz(n) {
    return bizChips(Object.fromEntries(n.business.map((b) => [b.toUpperCase(), 1])));
  }
  function mSubCard(s) {
    return `<div class="mcard" data-sub="${esc(s.id)}">
      <div class="mc-top"><b>${esc(s.name)}</b><span class="st ${s.state}"><i></i>${STATE_LABEL[s.state]}</span></div>
      <div class="mc-host">${esc(s.host)} · ${s.kind === 'public' ? 'Steward 源' : 'Open-Box'}</div>
      <div class="mc-row"><span class="mc-k">可用率</span>${ratio(s.healthy, s.tested)}<span class="mc-k" style="margin-left:auto">7 日</span>${spark(s.week, s.state === 'ok')}</div>
      <div class="mc-biz">${bizChips(s.business)}</div>
      <div class="mc-foot"><span class="mc-meta">${s.nodes} 节点 · ${expireCell(s)}</span>
        <span class="mc-acts">
          <button class="icon-btn" data-act="refresh" data-id="${esc(s.id)}" aria-label="刷新">${ICON.refresh}</button>
          <button class="icon-btn" data-act="delete" data-id="${esc(s.id)}" aria-label="删除" style="color:var(--bad)">${ICON.trash}</button>
        </span></div>
    </div>`;
  }
  function mNodeCard(n) {
    return `<div class="mcard">
      <div class="mc-top"><span class="mc-name">${nameHtml(n.name)}</span><span class="st ${n.grade === 'S' ? 'ok' : 'muted'}"><i></i>${n.grade}</span></div>
      <div class="mc-row"><span class="num">${n.delay} ms</span><span class="num">${Math.round((n.rate || 0) * 100)}%</span><span class="num">${esc(n.region)}</span></div>
      <div class="mc-biz">${nodeBiz(n)}</div>
      <div class="mc-foot"><span class="mc-meta">${esc(n.proto)} · ${n.attempts || 0} 次探测</span>
        <button class="btn sm" data-act="retest">${ICON.bolt}复测</button></div>
    </div>`;
  }

  // ───────── shell ─────────
  function theme() {
    return localStorage.getItem('sd-theme') || 'light';
  }
  function setTheme(t) {
    localStorage.setItem('sd-theme', t);
    document.documentElement.setAttribute('data-theme', t);
  }
  function shell(active, body) {
    const nav = NAV.map(
      (n) => `<a href="${n.href}" class="${n.id === active ? 'active' : ''}">${ICON[n.icon]}<span>${n.label}</span></a>`
    ).join('');
    const bottom = NAV.map(
      (n) => `<a href="${n.href}" class="${n.id === active ? 'active' : ''}">${ICON[n.icon]}<span>${n.label}</span></a>`
    ).join('');
    return `
    <div class="app">
      <aside class="side">
        <a class="brand" href="#/">
          <span class="brand-mark">${ICON.nodes}</span>
          <span class="brand-text"><b>Node Steward</b><span>节点治理</span></span>
        </a>
        <nav class="nav">
          <div class="nav-label">Workspace</div>
          ${nav}
        </nav>
        <div class="side-foot">
          <div class="row">
            <button class="icon-btn" id="themeBtn" aria-label="切换深浅色">${theme() === 'dark' ? ICON.sun : ICON.moon}</button>
            <a class="icon-btn" href="login.html" aria-label="锁定">${ICON.lock}</a>
          </div>
          <div class="meta">rev ${esc(SD.publication.revision.slice(0, 8))}<br>${esc(SD.snapshotAt)}</div>
        </div>
      </aside>
      <main class="main"><div class="wrap">${body}</div>
        <div class="footnote">原型 · ${esc(SD.note)}</div>
      </main>
      <nav class="bottom-nav">${bottom}</nav>
    </div>`;
  }
  function pageHead(eyebrow, title, sub, actions) {
    return `<header class="head">
      <div><p class="eyebrow">${esc(eyebrow)}</p><h1>${esc(title)}</h1>${sub ? `<p class="sub">${sub}</p>` : ''}</div>
      <div class="head-actions">${actions || ''}</div>
    </header>`;
  }

  // ───────── overview ─────────
  function viewOverview() {
    const subs = SD.subscriptions;
    const healthySubs = subs.filter((s) => s.state === 'ok' || s.state === 'degraded').length;
    const deadSubs = subs.filter((s) => s.state === 'dead' || s.state === 'expired').length;
    const pub = SD.publication;
    const bizTotal = BIZ_ORDER.filter((k) => (pub.counts[k] || 0) > 0).length;
    const band = `
      <div class="band">
        <div class="cell"><div class="k">发布节点</div><div class="v">${pub.total}<small>个</small></div><div class="c">ALL 达标 ${pub.counts.ALL || 0} · 待命 10</div></div>
        <div class="cell"><div class="k">业务覆盖</div><div class="v">${bizTotal}<small>/ 4</small></div><div class="c">AI ${pub.counts.AI} · YouTube ${pub.counts.YOUTUBE} · Spotify ${pub.counts.SPOTIFY} · X ${pub.counts.X}</div></div>
        <div class="cell"><div class="k">订阅健康</div><div class="v">${healthySubs}<small>/ ${subs.length}</small></div><div class="c">${deadSubs} 条没有可用节点</div></div>
        <div class="cell"><div class="k">7 日稳定率</div><div class="v">96<small>%</small></div><div class="c">${spark([18, 19, 21, 22, 24, 25, 25], true)} <span>较上周 +2</span></div></div>
      </div>`;

    const top = subs
      .slice()
      .sort((a, b) => {
        const rank = { ok: 0, degraded: 1, expired: 2, dead: 3 };
        return rank[a.state] - rank[b.state] || b.healthy - a.healthy;
      })
      .slice(0, 6);
    const rows = top
      .map(
        (s) => `<tr class="click" data-sub="${esc(s.id)}">
          <td><div class="sub-name"><b>${esc(s.name)}</b><span>${esc(s.host)}</span></div></td>
          <td>${ratio(s.healthy, s.tested)}</td>
          <td>${spark(s.week, s.state === 'ok')}</td>
          <td>${bizChips(s.business)}</td>
          <td><span class="st ${s.state}"><i></i>${STATE_LABEL[s.state]}</span></td>
        </tr>`
      )
      .join('');

    const todo = [
      { ic: 'alert', t: `${deadSubs} 条订阅没有可用节点`, s: '含拉取失败（一元 / 虾120 / 1208）与全部探测失败', href: '#/subscriptions', btn: '查看订阅' },
      { ic: 'alert', t: '台湾-自动 0 个节点', s: '该策略组为空，回退到 所有-自动', href: '#/publish', btn: '查看发布' },
      { ic: 'bolt', t: '待命节点 10 个', s: '5 个 / 来源 · 可在节点页复测或屏蔽', href: '#/nodes', btn: '查看节点' },
    ]
      .map(
        (x) => `<div class="todo"><span class="ic">${ICON[x.ic]}</span><div class="t"><b>${esc(x.t)}</b><span>${esc(x.s)}</span></div><a class="link" href="${x.href}">${x.btn} ${ICON.arrow}</a></div>`
      )
      .join('');

    const act = SD.activity
      .map(
        (a) => `<div class="item"><span class="dot ${a.kind}"></span><div class="txt"><b>${esc(a.text)}</b><span>${esc(a.sub)}</span></div><span class="when">${clock(a.at)}</span></div>`
      )
      .join('');

    return (
      pageHead(
        'Overview',
        '今天的节点池',
        `发布有效至 ${clock(pub.expires)} · 最近更新 ${ago(pub.at)} · revision ${esc(pub.revision.slice(0, 12))}`,
        `<button class="btn" id="refreshBtn">${ICON.refresh}刷新状态</button><a class="btn primary" href="#/subscriptions">查看订阅 ${ICON.arrow}</a>`
      ) +
      band +
      `<div class="grid-2">
        <div class="panel">
          <div class="panel-head"><h2>订阅健康</h2><span class="hint">按状态与可用节点排序 · 共 ${subs.length} 条</span></div>
          <div class="desk-only tbl-wrap"><table class="tbl">
            <thead><tr><th>订阅</th><th>可用率</th><th>7 日</th><th>业务</th><th>状态</th></tr></thead>
            <tbody>${rows}</tbody>
          </table></div>
          <div class="mob-only">${top.map(mSubCard).join('')}</div>
          <div class="panel-head" style="border-top:1px solid var(--line);border-bottom:0"><a class="link" href="#/subscriptions">查看全部 ${subs.length} 条订阅 ${ICON.arrow}</a></div>
        </div>
        <div class="stack">
          <div class="panel">
            <div class="panel-head"><h2>待处理</h2><span class="hint">${3} 项</span></div>
            <div class="list">${todo}</div>
          </div>
          <div class="panel">
            <div class="panel-head"><h2>最近活动</h2><span class="hint">今日</span></div>
            <div class="list">${act}</div>
          </div>
        </div>
      </div>`
    );
  }

  // ───────── subscriptions ─────────
  function subsFiltered() {
    let list = SD.subscriptions.slice();
    const tab = state.subTab;
    if (tab === 'ok') list = list.filter((s) => s.state === 'ok');
    if (tab === 'degraded') list = list.filter((s) => s.state === 'degraded');
    if (tab === 'bad') list = list.filter((s) => s.state === 'dead' || s.state === 'expired');
    if (state.subQ) {
      const q = state.subQ.toLowerCase();
      list = list.filter((s) => (s.name + ' ' + s.host).toLowerCase().includes(q));
    }
    return list;
  }
  function viewSubscriptions() {
    const all = SD.subscriptions;
    const counts = {
      all: all.length,
      ok: all.filter((s) => s.state === 'ok').length,
      degraded: all.filter((s) => s.state === 'degraded').length,
      bad: all.filter((s) => s.state === 'dead' || s.state === 'expired').length,
    };
    const tabs = [
      ['all', '全部'],
      ['ok', '可用'],
      ['degraded', '低可用'],
      ['bad', '无可用节点'],
    ]
      .map(([k, label]) => `<button data-tab="${k}" class="${state.subTab === k ? 'active' : ''}">${label}<b>${counts[k]}</b></button>`)
      .join('');
    const list = subsFiltered();
    const rows = list
      .map(
        (s) => `<tr class="click" data-sub="${esc(s.id)}">
          <td><div class="sub-name"><b>${esc(s.name)}</b><span>${esc(s.host)} · ${s.kind === 'public' ? 'Steward 源' : 'Open-Box'}</span></div></td>
          <td class="num">${s.nodes}</td>
          <td>${ratio(s.healthy, s.tested)}</td>
          <td>${spark(s.week, s.state === 'ok')}<span class="num" style="margin-left:6px">${s.week[s.week.length - 1]}</span></td>
          <td>${bizChips(s.business)}</td>
          <td>${expireCell(s)}</td>
          <td><span class="st ${s.state}"><i></i>${STATE_LABEL[s.state]}</span></td>
          <td class="nowrap">
            <button class="icon-btn" data-act="refresh" data-id="${esc(s.id)}" aria-label="刷新" title="刷新">${ICON.refresh}</button>
            <button class="icon-btn" data-act="delete" data-id="${esc(s.id)}" aria-label="删除" title="删除" style="color:var(--bad)">${ICON.trash}</button>
          </td>
        </tr>`
      )
      .join('');

    return (
      pageHead(
        'Subscriptions',
        '订阅',
        `上游订阅的健康、长期稳定性与业务覆盖 · 数据来自 2026-12-27 22:40 快照`,
        `<button class="btn">${ICON.plus}添加订阅</button>`
      ) +
      `<div class="panel">
        <div class="toolbar">
          <div class="left"><div class="tabs">${tabs}</div></div>
          <label class="search">${ICON.search}<input id="subSearch" placeholder="搜索名称或域名" value="${esc(state.subQ)}" /></label>
        </div>
        <div class="desk-only tbl-wrap"><table class="tbl">
          <thead><tr><th>订阅</th><th>节点</th><th>可用率</th><th>7 日稳定</th><th>业务高可用</th><th>到期 / 流量</th><th>状态</th><th></th></tr></thead>
          <tbody>${rows || '<tr><td colspan="8"><div class="empty">没有符合条件的订阅</div></td></tr>'}</tbody>
        </table></div>
        <div class="mob-only">${list.length ? list.map(mSubCard).join('') : '<div class="empty">没有符合条件的订阅</div>'}</div>
      </div>
      <div class="footnote" style="padding:14px 0 0;margin:0;max-width:none">「7 日稳定」= 近 7 天有稳定档节点的天数比例 · 「业务高可用」= 通过 AI / YouTube / Spotify / X 验证的节点数 · 删除会同时从 Open-Box 移除该订阅。</div>`
    );
  }

  // ───────── subscription detail ─────────
  function viewSubscription(id) {
    const s = SD.subscriptions.find((x) => x.id === id);
    if (!s) return pageHead('Subscriptions', '找不到订阅', '', '<a class="btn" href="#/subscriptions">返回订阅</a>');
    const nodes = SD.nodes.filter(
      (n) => n.source === s.name || (s.kind === 'public' && n.source.indexOf('公益-') === 0)
    );
    const trend = Array.from({ length: 30 }, (_, i) => {
      const base = s.week[i % 7];
      return Math.max(0, base + ((i * 7) % 5) - 2);
    });
    const max = Math.max(1, ...trend);
    const bars = trend
      .map((v) => `<i style="height:${Math.max(2, Math.round((v / max) * 64))}px"></i>`)
      .join('');

    const bizRows = BIZ_ORDER.map((k) => {
      const n = (s.business && s.business[k]) || 0;
      return `<div style="display:flex;align-items:center;gap:12px;padding:8px 0;border-bottom:1px solid var(--line)">
        <span style="width:64px;font-size:12.5px">${BIZ_LABEL[k]}</span>
        <span class="ratio" style="flex:1"><span class="bar accent"><i style="width:${pct(n, Math.max(1, s.healthy))}%"></i></span><span class="val">${n} 个节点</span></span>
      </div>`;
    }).join('');

    const nodeRows = nodes.length
      ? nodes
          .map(
            (n) => `<tr>
              <td>${nameHtml(n.name)}</td>
              <td class="num">${n.delay} ms</td>
              <td class="num">${Math.round((n.rate || 0) * 100)}%</td>
              <td><span class="st ${n.grade === 'S' ? 'ok' : 'muted'}"><i></i>${n.grade}</span></td>
              <td>${bizChips(Object.fromEntries(n.business.map((b) => [b.toUpperCase(), 1])))}</td>
            </tr>`
          )
          .join('')
      : '<tr><td colspan="5"><div class="empty">这条订阅当前没有已发布节点</div></td></tr>';

    return `
      <a class="back" href="#/subscriptions">${ICON.back}订阅</a>
      ${pageHead(
        s.kind === 'public' ? 'Steward 源' : 'Open-Box 订阅',
        s.name,
        `<span style="font-family:var(--font-mono);font-size:12px">${esc(s.host)}</span> · 更新于 ${ago(s.updated)} · <span class="st ${s.state}"><i></i>${STATE_LABEL[s.state]}</span>`,
        `<button class="btn">${ICON.refresh}刷新</button><button class="btn">${ICON.bolt}测速整条订阅</button><button class="btn danger" id="delTop">${ICON.trash}删除</button>`
      )}
      <div class="panel"><div class="panel-body">
        <div class="kv">
          <div><div class="k">节点数</div><div class="v">${s.nodes}</div></div>
          <div><div class="k">已测</div><div class="v">${s.tested}</div></div>
          <div><div class="k">可用</div><div class="v">${s.healthy}<small>/ ${s.tested}</small></div></div>
          <div><div class="k">业务可用</div><div class="v">${Object.values(s.business).filter((n) => n > 0).length}<small>/ 4 类</small></div></div>
        </div>
      </div></div>

      <div class="grid-2" style="margin-top:18px">
        <div class="panel">
          <div class="panel-head"><h2>30 日稳定趋势</h2><span class="hint">每日稳定档节点数（示意）</span></div>
          <div class="panel-body">
            <div class="spark" style="height:64px;gap:3px;align-items:flex-end">${bars.replace(/width:4px/g, 'width:6px')}</div>
            <div style="display:flex;justify-content:space-between;font-family:var(--font-mono);font-size:10px;color:var(--faint);margin-top:8px"><span>11-28</span><span>12-12</span><span>今天</span></div>
          </div>
          <div class="panel-head" style="border-top:1px solid var(--line);border-bottom:0"><h2>业务高可用</h2><span class="hint">通过验证的节点数</span></div>
          <div class="panel-body" style="padding-top:4px">${bizRows}</div>
        </div>
        <div class="panel">
          <div class="panel-head"><h2>订阅信息</h2></div>
          <div class="panel-body" style="display:flex;flex-direction:column;gap:10px">
            <div><div class="k" style="font-family:var(--font-mono);font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--faint)">到期</div><div>${s.expire ? new Date(s.expire * 1000).toLocaleDateString('zh-CN') : '未提供'}</div></div>
            <div><div class="k" style="font-family:var(--font-mono);font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--faint)">流量</div><div>${s.traffic_pct != null ? s.traffic_pct + '% 已用' : '未提供'}</div></div>
            <div><div class="k" style="font-family:var(--font-mono);font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--faint)">节点命名前缀</div><div>${esc(s.name)}-地区序号 · 业务</div></div>
            <div><div class="k" style="font-family:var(--font-mono);font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--faint)">最近更新</div><div>${ago(s.updated)}</div></div>
          </div>
        </div>
      </div>

      <div class="panel" style="margin-top:18px">
        <div class="panel-head"><h2>已发布节点</h2><span class="hint">${nodes.length} 个</span></div>
        <div class="desk-only tbl-wrap"><table class="tbl">
          <thead><tr><th>节点名称</th><th>延迟</th><th>成功率</th><th>等级</th><th>业务</th></tr></thead>
          <tbody>${nodeRows}</tbody>
        </table></div>
        <div class="mob-only">${nodes.length ? nodes.map(mNodeCard).join('') : '<div class="empty">这条订阅当前没有已发布节点</div>'}</div>
      </div>

      <div class="panel danger" style="margin-top:18px">
        <div class="panel-head"><h2>危险操作</h2><span class="hint">直接影响 Open-Box 与已发布节点</span></div>
        <div class="danger-row">
          <div class="t"><b>删除这条订阅</b><span>从 Open-Box 删除该订阅记录，其节点立即退出候选池；已发布节点会在下一轮发布时移除。</span></div>
          <button class="btn danger" id="delBtn">${ICON.trash}删除订阅</button>
        </div>
      </div>`;
  }

  // ───────── nodes ─────────
  function nodesFiltered() {
    return SD.nodes.filter((n) => {
      if (state.nodeBiz !== 'all' && !n.business.includes(state.nodeBiz)) return false;
      if (state.nodeGrade !== 'all' && n.grade !== state.nodeGrade) return false;
      if (state.nodeSrc !== 'all' && n.source !== state.nodeSrc) return false;
      if (state.nodeQ && !(n.name + ' ' + n.old).toLowerCase().includes(state.nodeQ.toLowerCase())) return false;
      return true;
    });
  }
  function viewNodes() {
    const list = nodesFiltered();
    const sources = Array.from(new Set(SD.nodes.map((n) => n.source)));
    const rows = list
      .map(
        (n) => `<tr>
          <td style="min-width:280px">${nameHtml(n.name)}</td>
          <td><span class="num">${esc(n.region)}</span></td>
          <td class="num">${n.delay} ms</td>
          <td class="num">${Math.round((n.rate || 0) * 100)}%</td>
          <td><span class="st ${n.grade === 'S' ? 'ok' : 'muted'}"><i></i>${n.grade}</span></td>
          <td>${bizChips(Object.fromEntries(n.business.map((b) => [b.toUpperCase(), 1])))}</td>
          <td class="nowrap"><button class="btn sm" data-act="retest">${ICON.bolt}复测</button></td>
        </tr>`
      )
      .join('');
    const bizBtns = ['all', ...BIZ_ORDER]
      .map((k) => `<button class="filter-chip ${state.nodeBiz === k ? 'on' : ''}" data-biz="${k}">${k === 'all' ? '全部' : BIZ_LABEL[k]}</button>`)
      .join('');
    const gradeBtns = ['all', 'S', 'A']
      .map((k) => `<button class="filter-chip ${state.nodeGrade === k ? 'on' : ''}" data-grade="${k}">${k === 'all' ? '全部等级' : k + ' 级'}</button>`)
      .join('');
    const srcOpts = ['all', ...sources]
      .map((k) => `<option value="${esc(k)}" ${state.nodeSrc === k ? 'selected' : ''}>${k === 'all' ? '全部来源' : esc(k)}</option>`)
      .join('');

    return (
      pageHead(
        'Nodes',
        '暴露节点',
        `${SD.nodes.length} 个已发布节点 · 命名规则 v2：来源-地区序号-特征 · 业务`,
        `<button class="btn">${ICON.bolt}整批复测</button>`
      ) +
      `<div class="panel">
        <div class="anatomy">
          <span class="sample"><span class="n-src">防失联</span><span class="n-region">-香港01</span><span class="n-feat">-家宽</span><span class="n-biz"> · X+YouTube</span></span>
          <span class="legend">
            <span><b>来源</b> 订阅别名</span><span><b>地区序号</b> 稳定编号</span><span><b>特征</b> 可选</span><span><b>业务</b> 本轮已验证</span>
          </span>
        </div>
        <div class="toolbar">
          <div class="left">${bizBtns}<span style="width:1px;height:18px;background:var(--line)"></span>${gradeBtns}<select id="srcSel" class="filter-chip" style="height:28px">${srcOpts}</select></div>
          <label class="search">${ICON.search}<input id="nodeSearch" placeholder="搜索节点名" value="${esc(state.nodeQ)}" /></label>
        </div>
        <div class="desk-only tbl-wrap"><table class="tbl">
          <thead><tr><th>节点名称</th><th>地区</th><th>延迟</th><th>成功率</th><th>等级</th><th>业务</th><th></th></tr></thead>
          <tbody>${rows || '<tr><td colspan="7"><div class="empty">没有符合条件的节点</div></td></tr>'}</tbody>
        </table></div>
        <div class="mob-only">${list.length ? list.map(mNodeCard).join('') : '<div class="empty">没有符合条件的节点</div>'}</div>
      </div>`
    );
  }

  // ───────── publish ─────────
  function viewPublish() {
    const pub = SD.publication;
    const cards = SD.policies
      .map((p) => {
        const members = SD.groups[p.id] || [];
        const shown = members.slice(0, 3);
        return `<div class="gcard ${members.length ? '' : 'zero'}">
          <h3>${esc(p.name)}<em>${members.length}${p.keep ? ' / ' + p.keep : ''}</em></h3>
          <div class="meta">${esc(p.id)}${p.services && p.services.length ? ' · ' + p.services.join(' / ') : ''}</div>
          <div class="members">${shown.map((m) => `<span>${esc(m)}</span>`).join('')}${members.length > 3 ? `<span class="more">+ ${members.length - 3} 个</span>` : ''}${members.length === 0 ? '<span class="more">空 · 回退到 所有-自动</span>' : ''}</div>
        </div>`;
      })
      .join('');

    return (
      pageHead(
        'Publish',
        '发布',
        `revision ${esc(pub.revision)} · 更新 ${ago(pub.at)} · 有效至 ${clock(pub.expires)}`,
        `<button class="btn">${ICON.refresh}同步下游</button><button class="btn primary">${ICON.bolt}立即测速一轮</button>`
      ) +
      `<div class="band">
        <div class="cell"><div class="k">发布节点</div><div class="v">${pub.total}</div><div class="c">ALL ${pub.counts.ALL || 0}</div></div>
        <div class="cell"><div class="k">策略组</div><div class="v">${SD.policies.length}</div><div class="c">10 个消费组</div></div>
        <div class="cell"><div class="k">待命</div><div class="v">10</div><div class="c">每来源 5 个</div></div>
        <div class="cell"><div class="k">冷却来源</div><div class="v">0</div><div class="c">熔断器正常</div></div>
      </div>
      <div class="panel">
        <div class="panel-head"><h2>策略组与成员</h2><span class="hint">成员名已按 v2 命名展示</span></div>
        <div class="panel-body"><div class="groups">${cards}</div></div>
      </div>
      <div class="panel">
        <div class="panel-head"><h2>下游</h2><span class="hint">发布消费方</span></div>
        <div class="list">
          <div class="item"><span class="dot ok"></span><div class="txt"><b>Open-Box 分组同步</b><span>dangling=0 · raw=0 · mismatch=0 · 每分钟 :20 对账</span></div><span class="when">${clock(NOW - 420)}</span></div>
          <div class="item"><span class="dot ok"></span><div class="txt"><b>Subgate 订阅（手机）</b><span>读取同一份 publication，35 节点 · HTTP 200</span></div><span class="when">${clock(NOW - 480)}</span></div>
        </div>
      </div>`
    );
  }

  // ───────── settings ─────────
  function viewSettings() {
    const aliasRows = SD.subscriptions
      .filter((s) => s.kind === 'openbox')
      .slice(0, 8)
      .map(
        (s) => `<tr><td><b>${esc(s.name)}</b></td><td><input value="${esc(s.name)}" style="height:32px;border:1px solid var(--line);border-radius:7px;background:var(--paper);padding:0 8px;width:140px" /></td><td class="num">${esc(s.name)}-${'地区'}01 · 业务</td></tr>`
      )
      .join('');
    return (
      pageHead('Settings', '设置', '命名规则、探测预算与访问控制', '') +
      `<div class="panel">
        <div class="panel-head"><h2>命名规则 v2</h2><span class="hint">预览 · 尚未启用</span></div>
        <div class="panel-body" style="padding-bottom:8px">
          <p style="margin:0 0 14px;color:var(--muted);font-size:13px">名称 = <b>来源</b>-<b>地区序号</b>[-特征] · <b>业务</b>。来源取订阅别名；特征从原始节点名识别（家宽 / IPv6 / 专线 / 0.5x）；业务只写本轮验证通过的策略。</p>
          <div class="desk-only tbl-wrap"><table class="tbl">
            <thead><tr><th>订阅</th><th>别名</th><th>示例名称</th></tr></thead>
            <tbody>${aliasRows}</tbody>
          </table></div>
          <div class="mob-only">${SD.subscriptions
            .filter((s) => s.kind === 'openbox')
            .slice(0, 8)
            .map(
              (s) => `<div class="mfield"><label>${esc(s.name)}</label><input value="${esc(s.name)}" /><span class="num">${esc(s.name)}-地区01 · 业务</span></div>`
            )
            .join('')}</div>
        </div>
      </div>
      <div class="panel">
        <div class="panel-head"><h2>探测预算</h2><span class="hint">当前生效值</span></div>
        <div class="panel-body"><div class="form-grid">
          <div class="field"><label>发现间隔（秒）</label><input value="60" /></div>
          <div class="field"><label>每分钟请求</label><input value="24" /></div>
          <div class="field"><label>并发探测</label><input value="2" /></div>
          <div class="field"><label>候选上限 / 轮</label><input value="6" /></div>
        </div></div>
      </div>
      <div class="panel">
        <div class="panel-head"><h2>外观与访问</h2></div>
        <div class="panel-body" style="display:flex;gap:12px;flex-wrap:wrap;align-items:center">
          <button class="btn" id="themeBtn2">${theme() === 'dark' ? ICON.sun + '浅色主题' : ICON.moon + '深色主题'}</button>
          <button class="btn">${ICON.lock}更换管理令牌</button>
          <span class="hint" style="color:var(--muted);font-size:12px">令牌仅存于本机，登出后需重新输入。</span>
        </div>
      </div>`
    );
  }

  // ───────── dialog / toast ─────────
  function toast(msg) {
    let el = $('#toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'toast';
      el.className = 'toast';
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove('show'), 2600);
  }
  function confirmDelete(s) {
    const dlg = document.createElement('dialog');
    dlg.className = 'confirm';
    dlg.innerHTML = `
      <div class="d-head"><p class="eyebrow">Danger · 删除订阅</p><h3>删除「${esc(s.name)}」？</h3></div>
      <div class="d-body">
        <div class="warn-box">将从 Open-Box 删除这条订阅记录（${s.nodes} 个节点），并停止 Steward 对它的探测。已发布节点会在下一轮发布时移除，使用这些节点的策略组会重新选人。</div>
        <div class="field"><label>输入订阅名确认</label><input id="confirmName" placeholder="${esc(s.name)}" autocomplete="off" /></div>
      </div>
      <div class="d-foot"><button class="btn" data-close>取消</button><button class="btn danger" id="confirmDel" disabled>删除订阅</button></div>`;
    document.body.appendChild(dlg);
    dlg.showModal();
    const input = $('#confirmName', dlg);
    const btn = $('#confirmDel', dlg);
    input.addEventListener('input', () => {
      btn.disabled = input.value.trim() !== s.name;
    });
    btn.addEventListener('click', () => {
      dlg.close();
      toast(`原型：已确认删除「${s.name}」（未执行真实删除）`);
    });
    dlg.addEventListener('click', (e) => {
      if (e.target === dlg || e.target.hasAttribute('data-close')) dlg.close();
    });
    dlg.addEventListener('close', () => dlg.remove());
  }

  // ───────── router ─────────
  function route() {
    const h = location.hash.replace(/^#\/?/, '');
    const [page, arg] = h.split('/');
    let html;
    let active = page || 'overview';
    if (!page) html = viewOverview();
    else if (page === 'subscriptions' && arg) {
      html = viewSubscription(decodeURIComponent(arg));
      active = 'subscriptions';
    } else if (page === 'subscriptions') html = viewSubscriptions();
    else if (page === 'nodes') html = viewNodes();
    else if (page === 'publish') html = viewPublish();
    else if (page === 'settings') html = viewSettings();
    else {
      html = viewOverview();
      active = 'overview';
    }
    $('#app').innerHTML = shell(active, html);
    bind();
  }

  function bind() {
    const tb = $('#themeBtn');
    if (tb) tb.addEventListener('click', () => { setTheme(theme() === 'dark' ? 'light' : 'dark'); route(); });
    const tb2 = $('#themeBtn2');
    if (tb2) tb2.addEventListener('click', () => { setTheme(theme() === 'dark' ? 'light' : 'dark'); route(); });
    $$('tr.click[data-sub], .mcard[data-sub]').forEach((tr) =>
      tr.addEventListener('click', (e) => {
        if (e.target.closest('button')) return;
        location.hash = '#/subscriptions/' + encodeURIComponent(tr.dataset.sub);
      })
    );
    $$('[data-act="delete"]').forEach((b) =>
      b.addEventListener('click', (e) => {
        e.stopPropagation();
        const s = SD.subscriptions.find((x) => x.id === b.dataset.id);
        if (s) confirmDelete(s);
      })
    );
    $$('[data-act="refresh"]').forEach((b) => b.addEventListener('click', (e) => { e.stopPropagation(); toast('原型：已触发刷新（未执行）'); }));
    $$('[data-act="retest"]').forEach((b) => b.addEventListener('click', () => toast('原型：已提交复测批次（未执行）')));
    const delTop = $('#delTop');
    if (delTop) delTop.addEventListener('click', () => {
      const id = location.hash.split('/')[2];
      const s = SD.subscriptions.find((x) => x.id === decodeURIComponent(id));
      if (s) confirmDelete(s);
    });
    const delBtn = $('#delBtn');
    if (delBtn) delBtn.addEventListener('click', () => {
      const id = location.hash.split('/')[2];
      const s = SD.subscriptions.find((x) => x.id === decodeURIComponent(id));
      if (s) confirmDelete(s);
    });
    const ss = $('#subSearch');
    if (ss) ss.addEventListener('input', () => { state.subQ = ss.value; const p = ss.selectionStart; route(); const el = $('#subSearch'); if (el) { el.focus(); el.setSelectionRange(p, p); } });
    $$('.tabs button[data-tab]').forEach((b) => b.addEventListener('click', () => { state.subTab = b.dataset.tab; route(); }));
    const ns = $('#nodeSearch');
    if (ns) ns.addEventListener('input', () => { state.nodeQ = ns.value; route(); });
    $$('[data-biz]').forEach((b) => b.addEventListener('click', () => { state.nodeBiz = b.dataset.biz; route(); }));
    $$('[data-grade]').forEach((b) => b.addEventListener('click', () => { state.nodeGrade = b.dataset.grade; route(); }));
    const srcSel = $('#srcSel');
    if (srcSel) srcSel.addEventListener('change', () => { state.nodeSrc = srcSel.value; route(); });
    const rb = $('#refreshBtn');
    if (rb) rb.addEventListener('click', () => toast('原型：已刷新状态'));
  }

  document.documentElement.setAttribute('data-theme', theme());
  window.addEventListener('hashchange', route);
  route();
})();
