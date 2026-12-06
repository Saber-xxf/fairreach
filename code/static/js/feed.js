(() => {
  const grid = document.getElementById('feed-grid');
  if (!grid) return;

  const status = document.getElementById('feed-result-status');
  const moreButton = document.getElementById('load-more');
  const searchForm = document.getElementById('feed-search');
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
  const authenticated = document.body.dataset.authenticated === 'true';
  const state = { category: '', mode: 'recommended', query: '', cursor: '', loading: false, controller: null };
  const sentEvents = new Set();
  let observer;
  let lastResponse = null;

  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const externalIcon = () => {
    const wrapper = document.createElement('span');
    wrapper.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 5h5v5M19 5l-9 9M19 14v5H5V5h5"/></svg>';
    return wrapper.firstElementChild;
  };

  const reasonLabels = {
    NEW_IN_YOUR_CATEGORY: '新人探索 · 同垂类机会',
    MATCHES_YOUR_INTEREST: '相关推荐 · 质量与兴趣匹配',
    LATEST_APPROVED: '最新通过 · 新鲜内容',
  };

  const createCard = (item) => {
    const post = item.post;
    const card = element('article', 'feed-card');
    card.dataset.feedItemId = item.feed_item_id;

    const cover = element('div', 'feed-cover');
    const image = new Image();
    image.src = post.cover_url;
    image.alt = `${post.title}的生成式封面`;
    image.loading = 'lazy';
    image.width = 800;
    image.height = 460;
    cover.append(image);
    const badges = element('div', 'feed-badges');
    badges.append(element('span', `pool-badge ${item.pool}`, item.pool === 'explore' ? '新人探索' : '相关推荐'));
    badges.append(element('span', 'platform-badge', post.platform === 'bilibili' ? 'B站' : post.platform === 'douyin' ? '抖音' : '小红书'));
    cover.append(badges);
    card.append(cover);

    const body = element('div', 'feed-card-body');
    body.append(element('span', 'feed-reason', reasonLabels[item.reason_code] || '合格内容推荐'));
    const title = element('h3');
    const titleLink = element('a', '', post.title);
    titleLink.href = post.detail_url;
    title.append(titleLink);
    body.append(title);
    body.append(element('p', 'feed-description', post.description));
    const tags = element('div', 'tag-list');
    post.tags.forEach((tag) => tags.append(element('span', '', tag)));
    body.append(tags);
    const creator = element('div', 'creator-line');
    creator.append(element('span', 'creator-avatar', post.creator.display_name.slice(0, 1)));
    const creatorMeta = element('div');
    creatorMeta.append(element('strong', '', post.creator.display_name));
    creatorMeta.append(element('small', '', `${post.category.name}${post.is_demo ? ' · 演示作品' : ''}`));
    creator.append(creatorMeta);
    body.append(creator);

    const actions = element('div', 'feed-card-actions');
    const outbound = element('a', 'button button-outline', '去原作品');
    outbound.href = post.outbound_url;
    outbound.target = '_blank';
    outbound.rel = 'noopener noreferrer';
    outbound.append(externalIcon());
    actions.append(outbound);
    if (authenticated) {
      const report = element('button', 'report-button', '举报');
      report.type = 'button';
      report.dataset.reportId = post.id;
      report.setAttribute('aria-label', `举报${post.title}`);
      actions.append(report);
    } else {
      const login = element('a', 'report-button', '登录后举报');
      login.href = '/login';
      actions.append(login);
    }
    body.append(actions);
    card.append(body);
    return card;
  };

  const observeCards = () => {
    observer?.disconnect();
    if (!('IntersectionObserver' in window)) return;
    const timers = new Map();
    observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        const id = entry.target.dataset.feedItemId;
        if (entry.isIntersecting && entry.intersectionRatio >= 0.5 && !sentEvents.has(id)) {
          if (timers.has(id)) return;
          const timer = window.setTimeout(() => {
            timers.delete(id);
            sentEvents.add(id);
            const clientEventId = crypto.randomUUID();
            fetch('/api/v1/events/impression', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
              body: JSON.stringify({ feed_item_id: id, client_event_id: clientEventId, visible_ms: 1100 }),
              keepalive: true,
            }).then(async (response) => {
              const result = await response.json();
              entry.target.dataset.eventState = response.ok && result.accepted ? 'recorded' : 'filtered';
            }).catch(() => {
              sentEvents.delete(id);
              entry.target.dataset.eventState = 'retry-later';
            });
          }, 1050);
          timers.set(id, timer);
        } else if (timers.has(id)) {
          window.clearTimeout(timers.get(id));
          timers.delete(id);
        }
      });
    }, { threshold: [0, 0.5, 1] });
    grid.querySelectorAll('[data-feed-item-id]').forEach((card) => observer.observe(card));
  };

  const showSkeleton = () => {
    grid.replaceChildren();
    for (let index = 0; index < 6; index += 1) {
      const card = element('div', 'skeleton-card');
      card.setAttribute('aria-hidden', 'true');
      card.append(element('div', 'skeleton-cover'), element('div', 'skeleton-line wide'), element('div', 'skeleton-line'));
      grid.append(card);
    }
    grid.setAttribute('aria-busy', 'true');
  };

  const showError = (message) => {
    grid.replaceChildren();
    const empty = element('div', 'empty-state');
    empty.append(element('h3', '', '暂时无法连接推荐引擎'), element('p', '', message));
    const retry = element('button', 'button button-outline', '重新加载');
    retry.type = 'button';
    retry.addEventListener('click', () => loadFeed(true));
    empty.append(retry);
    grid.append(empty);
    grid.setAttribute('aria-busy', 'false');
  };

  async function loadFeed(reset = true) {
    if (state.loading) state.controller?.abort();
    if (reset) {
      state.cursor = '';
      showSkeleton();
    }
    state.loading = true;
    moreButton.disabled = true;
    const controller = new AbortController();
    state.controller = controller;
    const params = new URLSearchParams({ category: state.category, mode: state.mode, q: state.query, page_size: '12' });
    if (!reset && state.cursor) params.set('cursor', state.cursor);
    status.textContent = '正在计算候选与探索位…';
    try {
      const response = await fetch(`/api/v1/feed?${params}`, { signal: controller.signal });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error?.message || '推荐服务返回异常');
      if (reset) grid.replaceChildren();
      data.items.forEach((item) => grid.append(createCard(item)));
      lastResponse = data;
      state.cursor = data.next_cursor;
      moreButton.hidden = !data.next_cursor;
      moreButton.disabled = false;
      status.textContent = `本页 ${data.items.length} 件作品 · ${data.explore_count} 件来自新人探索 · ${data.rule_public_version}`;
      grid.setAttribute('aria-busy', 'false');
      observeCards();
      window.__fairreachFeed = { lastResponse, sentEvents };
    } catch (error) {
      if (error.name !== 'AbortError') {
        status.textContent = '推荐加载失败';
        showError(error.message);
      }
    } finally {
      if (state.controller === controller) state.loading = false;
    }
  }

  document.querySelectorAll('[data-mode]').forEach((button) => {
    button.addEventListener('click', () => {
      document.querySelectorAll('[data-mode]').forEach((peer) => {
        const active = peer === button;
        peer.classList.toggle('active', active);
        peer.setAttribute('aria-pressed', String(active));
      });
      state.mode = button.dataset.mode;
      loadFeed(true);
    });
  });
  document.querySelectorAll('[data-category]').forEach((button) => {
    button.addEventListener('click', () => {
      document.querySelectorAll('[data-category]').forEach((peer) => {
        const active = peer === button;
        peer.classList.toggle('active', active);
        peer.setAttribute('aria-pressed', String(active));
      });
      state.category = button.dataset.category;
      loadFeed(true);
    });
  });
  searchForm.addEventListener('submit', (event) => {
    event.preventDefault();
    state.query = new FormData(searchForm).get('q').trim();
    loadFeed(true);
  });
  moreButton.addEventListener('click', () => loadFeed(false));
  loadFeed(true);
})();
