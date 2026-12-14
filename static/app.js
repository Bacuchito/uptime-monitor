(() => {
  const grid = document.getElementById('targetsGrid');
  const emptyState = document.getElementById('emptyState');
  const overallPill = document.getElementById('overallPill');
  const overallHeading = document.getElementById('overallHeading');
  const overallMeta = document.getElementById('overallMeta');
  const kpiTargetsUp = document.getElementById('kpiTargetsUp');
  const kpiAvgLatency = document.getElementById('kpiAvgLatency');
  const kpiRefreshed = document.getElementById('kpiRefreshed');
  const runAllBtn = document.getElementById('runAllBtn');
  const openAddBtn = document.getElementById('openAddBtn');

  const dialog = document.getElementById('addTargetDialog');
  const closeDialogBtn = document.getElementById('closeDialogBtn');
  const cancelDialogBtn = document.getElementById('cancelDialogBtn');
  const form = document.getElementById('addTargetForm');
  const formServerError = document.getElementById('formServerError');

  // Light-dismiss fallback for browsers without <dialog closedby> support
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    dialog.addEventListener('click', (event) => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      const inside =
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width;
      if (!inside) dialog.close();
    });
  }

  // Accessible post-interaction validation announcer
  const announcer = document.createElement('div');
  announcer.setAttribute('aria-live', 'polite');
  announcer.className = 'visually-hidden';
  document.body.append(announcer);

  const linkError = (el, shown) => {
    const errorId = el.dataset.error;
    if (!errorId) return;
    const ids = (el.getAttribute('aria-describedby') || '')
      .split(/\s+/)
      .filter((id) => id && id !== errorId);
    if (shown) ids.push(errorId);
    if (ids.length) el.setAttribute('aria-describedby', ids.join(' '));
    else el.removeAttribute('aria-describedby');
  };

  const supportsUserInvalid = CSS.supports('selector(:user-invalid)');
  const dirtyFields = new WeakSet();

  const syncFieldAria = (el, announce = false) => {
    if (!el.matches?.('input')) return;
    const isInvalid = supportsUserInvalid
      ? el.matches(':user-invalid')
      : dirtyFields.has(el) && !el.validity.valid;

    if (!supportsUserInvalid) {
      el.classList.toggle('user-invalid-fallback', isInvalid);
    }
    el.setAttribute('aria-invalid', isInvalid ? 'true' : 'false');
    linkError(el, isInvalid);

    if (isInvalid && announce) {
      const errorEl = document.getElementById(el.dataset.error);
      if (errorEl) announcer.textContent = errorEl.textContent.trim();
    }
  };

  form.querySelectorAll('input').forEach((el) => el.setAttribute('aria-invalid', 'false'));
  form.addEventListener('blur', (e) => {
    if (e.target.matches?.('input')) {
      dirtyFields.add(e.target);
      syncFieldAria(e.target, true);
    }
  }, true);
  form.addEventListener('input', (e) => {
    if (e.target.matches?.('input')) syncFieldAria(e.target, false);
  });

  function formatRelativeTime(iso) {
    if (!iso) return 'Never probed';
    const diffSec = Math.round((new Date(iso).getTime() - Date.now()) / 1000);
    const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
    if (Math.abs(diffSec) < 60) return rtf.format(diffSec, 'second');
    const diffMin = Math.round(diffSec / 60);
    if (Math.abs(diffMin) < 60) return rtf.format(diffMin, 'minute');
    return rtf.format(Math.round(diffMin / 60), 'hour');
  }

  function createMetricCell(label, value) {
    const cell = document.createElement('div');
    cell.className = 'metric-cell';
    const span = document.createElement('span');
    span.textContent = label;
    const strong = document.createElement('strong');
    strong.textContent = value;
    cell.append(span, strong);
    return cell;
  }

  function renderTargetCard(target) {
    const card = document.createElement('article');
    card.className = 'target-card';

    const head = document.createElement('div');
    head.className = 'target-head';

    const info = document.createElement('div');
    const title = document.createElement('h3');
    title.className = 'target-title';
    title.textContent = target.name;

    const urlLink = document.createElement('a');
    urlLink.className = 'target-url';
    urlLink.href = target.url;
    urlLink.target = '_blank';
    urlLink.rel = 'noopener noreferrer';
    urlLink.textContent = target.url;

    info.append(title, urlLink);

    const latest = target.latest_check;
    const pill = document.createElement('span');
    if (!latest) {
      pill.className = 'status-pill status-unknown';
      pill.textContent = 'PENDING';
    } else if (latest.is_up) {
      pill.className = 'status-pill status-up';
      pill.textContent = `UP · ${latest.status_code ?? ''}`;
    } else {
      pill.className = 'status-pill status-down';
      pill.textContent = latest.status_code ? `DOWN · ${latest.status_code}` : 'DOWN';
    }

    head.append(info, pill);

    const metrics = document.createElement('div');
    metrics.className = 'target-metrics';
    metrics.append(
      createMetricCell('24h Uptime', target.uptime_24h_pct !== null ? `${target.uptime_24h_pct}%` : '—'),
      createMetricCell('Latency', latest ? `${latest.latency_ms} ms` : '—'),
      createMetricCell('Avg (24h)', target.avg_latency_ms !== null ? `${target.avg_latency_ms} ms` : '—')
    );

    const bars = document.createElement('div');
    bars.className = 'bars-row';
    bars.setAttribute('aria-label', 'Recent check history');
    const recent = target.recent_checks || [];
    const padCount = Math.max(0, 24 - recent.length);
    for (let i = 0; i < padCount; i += 1) {
      const bar = document.createElement('span');
      bar.className = 'bar';
      bars.append(bar);
    }
    for (const chk of recent) {
      const bar = document.createElement('span');
      bar.className = `bar ${chk.is_up ? 'up' : 'down'}`;
      bar.title = `${chk.is_up ? 'UP' : 'DOWN'} · ${chk.latency_ms} ms (${chk.checked_at})`;
      bars.append(bar);
    }

    card.append(head, metrics, bars);

    if (latest && latest.error) {
      const err = document.createElement('p');
      err.className = 'target-error';
      err.textContent = latest.error;
      card.append(err);
    }

    const actions = document.createElement('div');
    actions.className = 'target-actions';

    const checkedAt = document.createElement('span');
    checkedAt.className = 'muted';
    checkedAt.textContent = latest ? `Checked ${formatRelativeTime(latest.checked_at)}` : 'Waiting for first check';

    const btnGroup = document.createElement('div');
    btnGroup.style.display = 'flex';
    btnGroup.style.gap = '0.4rem';

    const checkBtn = document.createElement('button');
    checkBtn.type = 'button';
    checkBtn.className = 'btn btn-secondary';
    checkBtn.textContent = 'Check';
    checkBtn.addEventListener('click', async () => {
      checkBtn.disabled = true;
      await fetch(`/api/targets/${target.id}/check`, { method: 'POST' });
      await loadTargets();
    });

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'btn btn-danger';
    delBtn.textContent = 'Remove';
    delBtn.addEventListener('click', async () => {
      delBtn.disabled = true;
      await fetch(`/api/targets/${target.id}`, { method: 'DELETE' });
      await loadTargets();
    });

    btnGroup.append(checkBtn, delBtn);
    actions.append(checkedAt, btnGroup);
    card.append(actions);

    return card;
  }

  async function loadTargets() {
    const res = await fetch('/api/targets');
    const data = await res.json();

    grid.replaceChildren();
    if (!data.targets.length) {
      emptyState.hidden = false;
    } else {
      emptyState.hidden = true;
      data.targets.forEach((t) => grid.append(renderTargetCard(t)));
    }

    const allOperational = data.overall_status === 'operational';
    overallPill.className = `status-pill ${allOperational ? 'status-up' : 'status-down'}`;
    overallPill.textContent = allOperational ? 'OPERATIONAL' : 'DEGRADED';
    overallHeading.textContent = allOperational
      ? 'All Monitored Systems Operational'
      : 'Service Degradation Detected';
    overallMeta.textContent = `${data.targets_up} of ${data.total_targets} endpoints passing health checks`;

    kpiTargetsUp.textContent = `${data.targets_up}/${data.total_targets}`;
    const latencies = data.targets
      .map((t) => t.latest_check?.latency_ms)
      .filter((v) => typeof v === 'number');
    kpiAvgLatency.textContent = latencies.length
      ? `${(latencies.reduce((a, b) => a + b, 0) / latencies.length).toFixed(1)} ms`
      : '—';
    kpiRefreshed.textContent = new Date().toLocaleTimeString();
  }

  runAllBtn.addEventListener('click', async () => {
    runAllBtn.disabled = true;
    runAllBtn.textContent = 'Running…';
    try {
      await fetch('/api/checks/run', { method: 'POST' });
      await loadTargets();
    } finally {
      runAllBtn.disabled = false;
      runAllBtn.textContent = 'Run All Checks';
    }
  });

  openAddBtn.addEventListener('click', () => {
    form.reset();
    formServerError.hidden = true;
    form.querySelectorAll('input').forEach((el) => {
      el.classList.remove('user-invalid-fallback');
      el.setAttribute('aria-invalid', 'false');
      linkError(el, false);
    });
    dialog.showModal();
  });

  closeDialogBtn.addEventListener('click', () => dialog.close());
  cancelDialogBtn.addEventListener('click', () => dialog.close());

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    formServerError.hidden = true;

    let valid = true;
    form.querySelectorAll('input').forEach((el) => {
      dirtyFields.add(el);
      if (!el.checkValidity()) valid = false;
      syncFieldAria(el, false);
    });
    if (!valid) {
      form.querySelector('[aria-invalid="true"]')?.focus();
      return;
    }

    const payload = {
      name: form.elements.name.value.trim(),
      url: form.elements.url.value.trim(),
      expected_status: Number(form.elements.expected_status.value),
    };

    const res = await fetch('/api/targets', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Failed to create target' }));
      formServerError.textContent = err.detail || 'Failed to create target';
      formServerError.hidden = false;
      return;
    }

    dialog.close();
    await loadTargets();
  });

  loadTargets();
  setInterval(loadTargets, 30000);
})();
