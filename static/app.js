/**
 * Game Companion — Frontend Logic
 * WebSocket 连接 + UI 交互
 */

// ── 状态 ────────────────────────────
const state = {
  running: false,
  mode: 'coach',
  ws: null,
  gameName: null,
};

// ── DOM 引用 ─────────────────────────
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

const dom = {
  statusDot: $('#status-dot'),
  gameBar: $('#game-bar'),
  gameName: $('#game-name'),
  gameStats: $('#game-stats'),
  stream: $('#commentary-stream'),
  btnToggle: $('#btn-toggle'),
  chatInput: $('#chat-input'),
  btnSend: $('#btn-send'),
  modeBtns: $$('.mode-btn'),
  btnMini: $('#btn-mini'),
  btnClose: $('#btn-close'),
  btnAuto: $('#btn-autoplay'),
  btnSettings: $('#btn-settings'),
};

// ── WebSocket ────────────────────────

function connect() {
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${location.host}/ws/live`;

  state.ws = new WebSocket(wsUrl);

  state.ws.onopen = () => {
    console.log('WebSocket connected');
    dom.btnToggle.disabled = false;
    dom.chatInput.disabled = false;
    dom.btnSend.disabled = false;
    requestStats();
  };

  state.ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);

    switch (msg.type) {
      case 'commentary':
        addCommentary(msg);
        break;
      case 'answer':
        addUserBubble(msg.message);
        break;
      case 'status':
        updateRunning(msg.running);
        break;
      case 'stats':
        updateStats(msg.data);
        break;
    }
  };

  state.ws.onclose = () => {
    console.log('WebSocket disconnected, reconnecting...');
    dom.btnToggle.disabled = true;
    dom.chatInput.disabled = true;
    dom.btnSend.disabled = true;
    updateRunning(false);
    setTimeout(connect, 2000);
  };

  state.ws.onerror = (err) => {
    console.error('WebSocket error:', err);
  };
}

function send(msg) {
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify(msg));
  }
}

function requestStats() {
  send({ command: 'stats' });
}

// ── UI 更新 ──────────────────────────

function updateRunning(running) {
  state.running = running;

  if (running) {
    dom.statusDot.className = 'status-dot running';
    dom.btnToggle.textContent = '■ 停止';
    dom.btnToggle.classList.add('running');
    dom.gameBar.classList.remove('hidden');
  } else {
    dom.statusDot.className = 'status-dot';
    dom.btnToggle.textContent = '▶ 开始';
    dom.btnToggle.classList.remove('running');
    dom.gameBar.classList.add('hidden');
  }
}

function updateStats(data) {
  if (!data) return;

  if (data.game_name) {
    if (data.focused) {
      dom.gameName.textContent = '\u25CF ' + data.game_name;
      dom.statusDot.className = 'status-dot running';
    } else {
      dom.gameName.textContent = '\u25CB ' + data.game_name + ' (\u5207\u51fa)';
      dom.statusDot.className = 'status-dot';
    }
    dom.gameBar.classList.remove('hidden');
  } else if (state.running) {
    dom.gameName.textContent = '\u25CB \u68c0\u6d4b\u4e2d...';
    dom.statusDot.className = 'status-dot';
  } else {
    dom.gameBar.classList.add('hidden');
  }

  dom.gameStats.textContent =
    `\u622a\u5c4f${data.captures || 0} \u00b7 \u53d1\u8a00${data.speeches || 0}`;
}
function addCommentary(msg) {
  // 隐藏空状态
  const empty = dom.stream.querySelector('.empty-state');
  if (empty) empty.remove();

  const tagLabels = {
    danger: '⚠ 危险',
    resource: '💎 发现',
    progress: '📍 进度',
    opportunity: '✨ 机会',
    death: '💀 死亡',
    status: '📊 状态',
    general: '',
  };

  const tag = tagLabels[msg.type] || '';
  const time = new Date(msg.timestamp * 1000).toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
  });

  const bubble = document.createElement('div');
  bubble.className = 'commentary-bubble';
  bubble.innerHTML = `
    <div class="bubble-avatar">🎙</div>
    <div class="bubble-content">
      <div class="bubble-header">
        ${tag ? `<span class="bubble-tag ${msg.type}">${tag}</span>` : ''}
        <span class="bubble-time">${time}</span>
      </div>
      <div class="bubble-text">${escapeHtml(msg.message)}</div>
    </div>
  `;

  dom.stream.appendChild(bubble);
  dom.stream.scrollTop = dom.stream.scrollHeight;

  // 闪烁状态灯
  dom.statusDot.classList.add('speaking');
  setTimeout(() => {
    if (state.running) {
      dom.statusDot.classList.remove('speaking');
      dom.statusDot.classList.add('running');
    }
  }, 2000);

  // 限制气泡数量
  while (dom.stream.children.length > 50) {
    dom.stream.firstChild.remove();
  }
}

function addUserBubble(text) {
  const empty = dom.stream.querySelector('.empty-state');
  if (empty) empty.remove();

  const bubble = document.createElement('div');
  bubble.className = 'commentary-bubble bubble-user';
  bubble.innerHTML = `
    <div class="bubble-avatar">👤</div>
    <div class="bubble-content">
      <div class="bubble-text">${escapeHtml(text)}</div>
    </div>
  `;

  dom.stream.appendChild(bubble);
  dom.stream.scrollTop = dom.stream.scrollHeight;
}

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

// ── 事件处理 ─────────────────────────

dom.btnToggle.addEventListener('click', () => {
  if (state.running) {
    send({ command: 'stop' });
  } else {
    send({
      command: 'start',
      interval: 2.0,
      mode: state.mode,
    });
  }
});

dom.modeBtns.forEach((btn) => {
  btn.addEventListener('click', () => {
    dom.modeBtns.forEach((b) => b.classList.remove('active'));
    btn.classList.add('active');
    state.mode = btn.dataset.mode;
    send({ command: 'mode', mode: state.mode });
  });
});

dom.btnSend.addEventListener('click', sendChat);
dom.chatInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') sendChat();
});

// AutoPlay
let autoPlaying = false;
dom.btnAuto.addEventListener('click', () => {
  autoPlaying = !autoPlaying;
  if (autoPlaying) {
    dom.btnAuto.textContent = '⏹ 停止托管';
    dom.btnAuto.classList.add('active');
    send({ command: 'autoplay_start' });
  } else {
    dom.btnAuto.textContent = '🤖 托管';
    dom.btnAuto.classList.remove('active');
    send({ command: 'autoplay_stop' });
  }
});

// Settings panel
dom.btnSettings.addEventListener('click', () => {
  const panel = document.getElementById('settings-panel');
  panel.classList.toggle('hidden');
});

document.getElementById('btn-settings-close').addEventListener('click', () => {
  document.getElementById('settings-panel').classList.add('hidden');
  document.getElementById('confirm-box').classList.add('hidden');
});

document.getElementById('btn-delete-memory').addEventListener('click', () => {
  document.getElementById('confirm-box').classList.remove('hidden');
});

document.getElementById('btn-confirm-no').addEventListener('click', () => {
  document.getElementById('confirm-box').classList.add('hidden');
});

document.getElementById('btn-confirm-yes').addEventListener('click', async () => {
  try {
    const resp = await fetch('/api/memory/delete', { method: 'POST' });
    if (resp.ok) {
      document.getElementById('confirm-box').classList.add('hidden');
      document.getElementById('settings-panel').classList.add('hidden');
      addUserBubble('记忆已删除');
    }
  } catch(e) {
    console.error('Delete memory failed:', e);
  }
});

function sendChat() {
  const text = dom.chatInput.value.trim();
  if (!text) return;

  addUserBubble(text);
  send({ command: 'ask', question: text });
  dom.chatInput.value = '';
}

// 最小化按钮 — 通过 pywebview API
dom.btnMini.addEventListener('click', () => {
  if (window.pywebview) {
    window.pywebview.api.minimize();
  }
});

// 关闭按钮
dom.btnClose.addEventListener('click', () => {
  if (state.running) {
    send({ command: 'stop' });
  }
  if (window.pywebview) {
    window.pywebview.api.close();
  } else {
    window.close();
  }
});

// ── 键盘快捷键 ───────────────────────

document.addEventListener('keydown', (e) => {
  // Ctrl+Shift+G: 切换显示/隐藏
  if (e.ctrlKey && e.shiftKey && e.key === 'G') {
    if (window.pywebview) {
      window.pywebview.api.toggle();
    }
  }
});

// ── 启动 ─────────────────────────────

connect();
