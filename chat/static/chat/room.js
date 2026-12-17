function chatRoom(cfg) {
  cfg = cfg || {};
  function loadJson(scriptId, fallback) {
    if (!scriptId) return fallback || [];
    const el = document.getElementById(scriptId);
    if (!el) return fallback || [];
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return fallback || [];
    }
  }
  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }
  // Aligné sur django.utils.text.slugify : NFKD, ASCII, minuscules.
  function tagSlug(raw) {
    let value = String(raw || '').normalize('NFKD').replace(/\p{M}/gu, '');
    value = value.replace(/[^\x00-\x7F]/g, '');
    value = value.toLowerCase().replace(/[^\w\s-]/g, '');
    value = value.replace(/[-\s]+/g, '-').replace(/^[-_]+|[-_]+$/g, '');
    return value.slice(0, 80);
  }
  return {
    messages: loadJson(cfg.messagesScriptId, cfg.messages || []).map(function (m) {
      return Object.assign({
        likes: 0, mine: null, hidden: false, reply_to: null,
        author_username: '', author_avatar_url: '', author_tint: '', edited_at: null,
        replies_count: 0, first_reply_id: null,
        pinned: false, pinned_at: null, pinned_by_name: '',
      }, m);
    }),
    members: loadJson(cfg.membersScriptId, cfg.members || []),
    readCursors: loadJson(cfg.readCursorsScriptId, cfg.readCursors || []),
    currentUserId: cfg.currentUserId,
    myName: cfg.myName || '',
    myAvatarUrl: cfg.myAvatarUrl || '',
    avatarUploadUrl: cfg.avatarUploadUrl || '',
    avatarSheet: null,
    avatarError: '',
    avatarBusy: false,
    wsUrl: cfg.wsUrl,
    apiSendUrl: cfg.apiSendUrl || '',
    apiPollUrl: cfg.apiPollUrl || '',
    apiPollsUrl: cfg.apiPollsUrl || '',
    apiReactUrl: cfg.apiReactUrl || '',
    apiPinUrl: cfg.apiPinUrl || '',
    apiPinsUrl: cfg.apiPinsUrl || '',
    apiEditUrl: cfg.apiEditUrl || '',
    apiDeleteUrl: cfg.apiDeleteUrl || '',
    apiRenameUrl: cfg.apiRenameUrl || '',
    canRenameTitle: !!cfg.canRenameTitle,
    roomTitle: cfg.roomTitle || '',
    apiMembersUrl: cfg.apiMembersUrl || '',
    apiReadUrl: cfg.apiReadUrl || '',
    apiArchiveUrl: cfg.apiArchiveUrl || '',
    apiPersonalUrl: cfg.apiPersonalUrl || '',
    archiveEnabled: !!cfg.archiveEnabled,
    archiveFocusId: cfg.archiveFocusId != null ? cfg.archiveFocusId : null,
    pins: loadJson(cfg.pinsScriptId, []).map(function (p) {
      return Object.assign({
        pinned: true, pinned_at: null, pinned_by_name: '',
        author_name: '', body_preview: '', created_at: null, thread_event_id: null,
      }, p);
    }),
    pinsOpen: false,
    pinsBusy: false,
    pinsMissId: null,
    csrfToken: cfg.csrfToken || '',
    embedded: !!cfg.embedded,
    initialLastReadAt: cfg.initialLastReadAt || null,
    composerPlaceholder: cfg.composerPlaceholder || 'Message… — @ pour mentionner',
    attachmentMaxBytes: Number(cfg.attachmentMaxBytes) || (20 * 1024 * 1024),
    thematicSpaces: loadJson(cfg.thematicSpacesScriptId, []),
    spaceDepositUrl: cfg.spaceDepositUrl || '',
    spaceOpen: false,
    spaceAtt: null,
    spaceRoomId: null,
    spaceTags: '',
    spaceBusy: false,
    spaceError: '',
    spaceOk: '',
    spaceUrl: '',
    isRehearsalRoom: !!cfg.isRehearsalRoom,
    threadsMode: !!cfg.threadsMode,
    activeThreadEventId: cfg.activeThreadEventId != null ? cfg.activeThreadEventId : null,
    roomId: cfg.roomId || null,
    titleEditing: false,
    titleBusy: false,
    _titleFocusValue: '',
    setlistTipVisible: false,
    membersLoaded: false,
    body: '',
    busy: false,
    busyReact: null,
    busyDelete: null,
    busyPersonal: null,
    busyPin: null,
    status: 'connecting',
    displayStatus: 'connecting',
    menuOpen: false,
    pendingFiles: [],
    editingAttachments: [],
    dragOver: false,
    _dragDepth: 0,
    attZoom: null,
    attZoomStyle: '',
    pdfViewer: null,
    pdfShareBusy: false,
    pdfShareError: '',
    emojiOpen: false,
    pollOpen: false,
    pollBusy: false,
    pollError: '',
    pollTitle: '',
    pollDescription: '',
    pollKind: 'text',
    pollAudience: 'room',
    pollDeadline: '',
    pollOptions: [],
    _pollOptSeq: 0,
    roomPolls: loadJson(cfg.roomPollsScriptId, []),
    pollSummaryOpen: false,
    pollSummaryId: null,
    pollSummaryEditing: false,
    pollSummaryBusy: false,
    pollSummaryAction: '',
    pollSummaryError: '',
    pollEdit: { title: '', description: '', audience: 'room', deadline: '', kind: 'text', options: [] },
    _pollEditSeq: 0,
    _pollSummaryTimer: null,
    replyTo: null,
    editingId: null,
    editPreview: '',
    composerToolsOpen: false,
    keyboardOpen: false,
    keyboardInset: 0,
    _composerBlurTimer: null,
    _enterHandled: false,
    mentionOpen: false,
    mentionQuery: '',
    mentionStart: -1,
    mentionIndex: 0,
    mentionSuggestions: [],
    readDetailsId: null,
    showJumpBottom: false,
    archiveOpen: false,
    archiveMessages: [],
    archiveHasMore: false,
    archiveBusy: false,
    archiveError: '',
    _archiveEscHandler: null,
    ws: null,
    _wsReconnectTimer: null,
    _wsStatusTimer: null,
    _wsPendingStatus: null,
    _wsRetryMs: 1000,
    _vvHandler: null,
    _winResize: null,
    _visHandler: null,
    _scrollHandler: null,
    _jumpRaf: null,
    _readTimer: null,
    _lastReadSentAt: 0,
    _readIo: null,
    _readMo: null,
    _readObservedEls: null,
    _readDwellTimers: null,
    _queuedReadMsg: null,
    READ_DWELL_MS: 5000,
    _memberByUser: null,
    get threadList() {
      return this.archiveOpen ? this.archiveMessages : this.messages;
    },
    get statusLabel() {
      // Affichage sticky (displayStatus) : « En direct » reste visible pendant
      // les micro-coupures ; « Hors ligne… » seulement après stabilisation.
      return {
        connecting: 'Connexion…',
        live: 'En direct',
        offline: 'Hors ligne — envoi possible',
        error: 'Connexion interrompue'
      }[this.displayStatus] || '';
    },
    get statusClass() {
      return { live: 'is-live', error: 'is-err', offline: 'is-err' }[this.displayStatus] || '';
    },
    get composerToolsVisible() {
      /* Barre toujours là clavier ouvert : une ligne, scroll si ça dépasse. */
      if (this._isWideComposer()) return true;
      if (this.keyboardInset > 80) return true;
      return !!(
        this.composerToolsOpen
        || this.replyTo
        || this.editingId
        || (this.pendingFiles && this.pendingFiles.length)
        || (this.editingAttachments && this.editingAttachments.length)
      );
    },
    _isWideComposer() {
      try {
        return window.matchMedia('(min-width: 768px)').matches;
      } catch (_) {
        return false;
      }
    },
    _isDesktopKeyboard() {
      try {
        return window.matchMedia('(hover: hover) and (pointer: fine)').matches;
      } catch (_) {
        return false;
      }
    },
    _isImeComposing(ev) {
      return !!(ev && (ev.isComposing || ev.keyCode === 229));
    },
    _enterSendsMessage(ev) {
      /* Entrée = nouvelle ligne partout (mobile inclus).
         Envoi : bouton Envoyer, ou Ctrl/Cmd+Entrée sur clavier. */
      return !!(ev && (ev.ctrlKey || ev.metaKey) && !this._isImeComposing(ev));
    },
    onComposerSubmit(ev) {
      /* Ignore la soumission implicite (Entrée clavier mobile). */
      const btn = ev && ev.submitter;
      if (!btn || !btn.classList || !btn.classList.contains('chat-send')) return;
      this.send();
    },
    setStatus(next) {
      if (!next) return;
      this.status = next;
      if (next === 'live' || next === 'connecting') {
        if (this._wsStatusTimer) {
          clearTimeout(this._wsStatusTimer);
          this._wsStatusTimer = null;
        }
        this._wsPendingStatus = null;
        this.displayStatus = next;
        return;
      }
      // Hors ligne / erreur : n’afficher qu’après 2 s stables (pas de flash).
      if (next === 'offline' || next === 'error') {
        if (next === 'offline' || !this._wsPendingStatus) {
          this._wsPendingStatus = next;
        }
        if (this._wsStatusTimer) return;
        this._wsStatusTimer = setTimeout(() => {
          this._wsStatusTimer = null;
          const pending = this._wsPendingStatus || 'offline';
          this._wsPendingStatus = null;
          if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.status = 'live';
            this.displayStatus = 'live';
            return;
          }
          if (this.status !== 'live' && this.status !== 'connecting') {
            this.displayStatus = pending;
          }
        }, 2000);
        return;
      }
      this.displayStatus = next;
    },
    memberMap() {
      if (this._memberByUser) return this._memberByUser;
      const map = {};
      (this.members || []).forEach(function (m) {
        if (!m) return;
        if (m.username) map[String(m.username).toLowerCase()] = m;
        if (m.handle) map[String(m.handle).toLowerCase()] = m;
      });
      this._memberByUser = map;
      return map;
    },
    mentionHandle(mem) {
      if (!mem) return '';
      return String(mem.handle || mem.username || '').trim();
    },
    mentionTokensSorted() {
      const tokens = [];
      const seen = {};
      (this.members || []).forEach((m) => {
        const handle = this.mentionHandle(m);
        if (handle) {
          const k = handle.toLowerCase();
          if (!seen[k]) { seen[k] = true; tokens.push(handle); }
        }
        if (m && m.username) {
          const k = String(m.username).toLowerCase();
          if (!seen[k]) { seen[k] = true; tokens.push(m.username); }
        }
      });
      tokens.sort(function (a, b) { return b.length - a.length; });
      return tokens;
    },
    formatBodyHtml(body) {
      if (!body) return '';
      const map = this.memberMap();
      const mentionTokens = this.mentionTokensSorted();
      // Échapper d’abord (pas de HTML/JS utilisateur), puis mise en forme, puis @mentions
      let s = escapeHtml(String(body));

      function decodeBasic(esc) {
        return String(esc)
          .replace(/&quot;/g, '"')
          .replace(/&gt;/g, '>')
          .replace(/&lt;/g, '<')
          .replace(/&amp;/g, '&');
      }
      function safeHref(escapedUrl) {
        const u = decodeBasic(escapedUrl).trim();
        if (!/^https?:\/\//i.test(u)) return null;
        try {
          const parsed = new URL(u);
          if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
        } catch (e) {
          return null;
        }
        return escapeHtml(u);
      }
      function linkHtml(href, label) {
        return '<a class="chat-msg__link" href="' + href
          + '" target="_blank" rel="noopener noreferrer">' + label + '</a>';
      }
      function mapPlain(html, fn) {
        const parts = html.split(/(<[^>]+>)/);
        let out = '';
        for (let i = 0; i < parts.length; i++) {
          const part = parts[i];
          if (!part) continue;
          out += part.charAt(0) === '<' ? part : fn(part);
        }
        return out;
      }

      // Titres ## / ### (ligne entière)
      s = this.applyHeadingBlocks(s);

      // Citations : lignes « > texte » → encadré (comme l’éditeur)
      s = (function applyQuotes(escaped) {
        const lines = escaped.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
        const chunks = [];
        let quoteBuf = [];
        let plain = [];
        function flushQuote() {
          if (!quoteBuf.length) return;
          chunks.push(
            '<blockquote class="chat-msg__cite">' + quoteBuf.join('<br>') + '</blockquote>'
          );
          quoteBuf = [];
        }
        function flushPlain() {
          if (!plain.length) return;
          chunks.push(plain.join('\n'));
          plain = [];
        }
        for (let i = 0; i < lines.length; i++) {
          const line = lines[i];
          if (/^<(?:h[23]|blockquote|ul)\b/i.test(line)) {
            flushQuote();
            flushPlain();
            chunks.push(line);
            continue;
          }
          const m = /^(?:&gt;|＞)\s?(.*)$/.exec(line);
          if (m) {
            flushPlain();
            quoteBuf.push(m[1]);
          } else {
            flushQuote();
            plain.push(line);
          }
        }
        flushQuote();
        flushPlain();
        return chunks.join('\n');
      })(s);

      // Listes à puces : lignes « - texte » ou « * texte »
      s = this.applyListBlocks(s);

      // Liens markdown [libellé](https://…)
      s = s.replace(
        /\[([^\]]{1,200})\]\((https?:\/\/[^)\s<>]{1,2000}|\/chat\/[^)\s<>]{1,300})\)/gi,
        function (m, label, url) {
          if (url.charAt(0) === '/') {
            if (!/^\/chat\/[A-Za-z0-9_./%-]+$/.test(url)) return m;
            return '<a class="chat-msg__link" href="' + escapeHtml(url) + '">' + label + '</a>';
          }
          const href = safeHref(url);
          if (!href) return m;
          return linkHtml(href, label);
        }
      );

      // Auto-liens URL brutes
      s = mapPlain(s, function (text) {
        return text.replace(/https?:\/\/[^\s<]+/gi, function (url) {
          let trailing = '';
          let core = url;
          while (/[.,;:!?)]+$/.test(core)) {
            trailing = core.slice(-1) + trailing;
            core = core.slice(0, -1);
          }
          const href = safeHref(core);
          if (!href) return url;
          return linkHtml(href, core) + trailing;
        });
      });

      // Gras **texte** ou *texte* ; souligné ++texte++ ; italique _texte_
      s = mapPlain(s, function (text) {
        text = text.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
        text = text.replace(/\+\+([^\+\n]+)\+\+/g, '<u class="chat-msg__u">$1</u>');
        text = text.replace(/\*([^*\n]+)\*/g, '<strong>$1</strong>');
        text = text.replace(
          /(^|[^a-zA-Z0-9_])_([^_\n]+)_(?![a-zA-Z0-9_])/g,
          '$1<em>$2</em>'
        );
        return text;
      });

      // Mentions @ — handles (prénom / prénom + lettres) + usernames historiques
      s = mapPlain(s, function (text) {
        let out = '';
        let i = 0;
        while (i < text.length) {
          const ch = text.charAt(i);
          const prev = i > 0 ? text.charAt(i - 1) : '';
          if (ch === '@' && !/[\w.]/u.test(prev)) {
            const rest = decodeBasic(text.slice(i + 1));
            const restFold = rest.toLowerCase();
            let matched = null;
            for (let t = 0; t < mentionTokens.length; t++) {
              const token = mentionTokens[t];
              const fold = String(token).toLowerCase();
              if (!restFold.startsWith(fold)) continue;
              const next = rest.charAt(token.length);
              if (next && /[\w.-]/u.test(next)) continue;
              matched = token;
              break;
            }
            if (matched) {
              const rawSlice = text.slice(i + 1, i + 1 + matched.length);
              const member = map[matched.toLowerCase()];
              const label = member
                ? escapeHtml(member.handle || member.name || matched)
                : escapeHtml(matched);
              const title = member
                ? ('@' + (member.handle || member.username))
                : ('@' + matched);
              out += '<span class="chat-mention-tag" title="' + escapeHtml(title) + '">@'
                + label + '</span>';
              i += 1 + rawSlice.length;
              continue;
            }
            const m = /^@([^\s@<&]{1,50})/.exec(text.slice(i));
            if (m) {
              const token = decodeBasic(m[1]);
              const member = map[token.toLowerCase()];
              const label = member
                ? escapeHtml(member.handle || member.name || token)
                : m[1];
              const title = member
                ? ('@' + (member.handle || member.username))
                : ('@' + token);
              out += '<span class="chat-mention-tag" title="' + escapeHtml(title) + '">@'
                + label + '</span>';
              i += m[0].length;
              continue;
            }
          }
          out += ch;
          i += 1;
        }
        return out;
      });

      // #mot → page de l’étiquette (même règle que HASHTAG_RE côté serveur)
      s = mapPlain(s, function (text) {
        return text.replace(/(^|[^\w#/])#([^\W\d_][\w-]{0,40})/gu, function (_m, pre, word) {
          const slug = tagSlug(word);
          if (!slug) return pre + '#' + word;
          const href = '/chat/etiquette/' + encodeURIComponent(slug) + '/';
          return pre + '<a class="chat-msg__link chat-hashtag" href="' + href + '">#'
            + word + '</a>';
        });
      });

      return s;
    },
    openSpaceSheet(att) {
      if (!att || !this.thematicSpaces.length) return;
      this.spaceAtt = att;
      this.spaceOpen = true;
      this.spaceError = '';
      this.spaceOk = '';
      this.spaceUrl = '';
      this.spaceTags = '';
      const known = this.thematicSpaces.some((room) => String(room.id) === String(this.spaceRoomId));
      if (!known) this.spaceRoomId = this.thematicSpaces[0].id;
    },
    closeSpaceSheet() {
      this.spaceOpen = false;
      this.spaceAtt = null;
      this.spaceError = '';
    },
    async submitSpaceSheet() {
      if (!this.spaceAtt || this.spaceBusy || !this.spaceRoomId) return;
      this.spaceBusy = true;
      this.spaceError = '';
      this.spaceOk = '';
      this.spaceUrl = '';
      try {
        const fd = new FormData();
        fd.append('target_room_id', String(this.spaceRoomId));
        fd.append('tags', this.spaceTags || '');
        const url = String(this.spaceDepositUrl || '').replace(
          '/pj/0/',
          '/pj/' + this.spaceAtt.id + '/'
        );
        const res = await fetch(url, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
        });
        const data = await res.json().catch(function () { return {}; });
        if (!res.ok || !data.ok) {
          this.spaceError = (data && data.error) || 'Envoi impossible.';
          return;
        }
        this.spaceOk = data.message || (data.already ? 'Déjà dans cet espace.' : 'Déposé dans l’espace.');
        this.spaceUrl = data.space_url || '';
      } catch (e) {
        this.spaceError = 'Envoi impossible.';
      } finally {
        this.spaceBusy = false;
      }
    },
    applyHeadingBlocks(escaped) {
      const lines = String(escaped || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
      const out = [];
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        let m = /^###\s+(.+)$/.exec(line);
        if (m) {
          out.push('<h3 class="chat-msg__heading chat-msg__heading--3">' + m[1] + '</h3>');
          continue;
        }
        m = /^##\s+(.+)$/.exec(line);
        if (m) {
          out.push('<h2 class="chat-msg__heading chat-msg__heading--2">' + m[1] + '</h2>');
          continue;
        }
        out.push(line);
      }
      return out.join('\n');
    },
    /* —— Éditeur WYSIWYG (contenteditable) —— */
    safeHttpUrl(url) {
      const u = String(url || '').trim();
      if (!/^https?:\/\//i.test(u)) return null;
      try {
        const parsed = new URL(u);
        if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
        return parsed.href;
      } catch (e) {
        return null;
      }
    },
    markdownToEditorHtml(body) {
      if (!body) return '';
      let s = escapeHtml(String(body));
      function decodeBasic(esc) {
        return String(esc)
          .replace(/&quot;/g, '"')
          .replace(/&gt;/g, '>')
          .replace(/&lt;/g, '<')
          .replace(/&amp;/g, '&');
      }
      const self = this;
      function mapPlain(html, fn) {
        const parts = html.split(/(<[^>]+>)/);
        let out = '';
        for (let i = 0; i < parts.length; i++) {
          const part = parts[i];
          if (!part) continue;
          out += part.charAt(0) === '<' ? part : fn(part);
        }
        return out;
      }
      // Citations avant le reste (texte déjà échappé → &gt;)
      s = self.applyHeadingBlocks(s);
      s = (function applyQuotes(escaped) {
        const lines = escaped.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
        const chunks = [];
        let quoteBuf = [];
        let plain = [];
        function flushQuote() {
          if (!quoteBuf.length) return;
          chunks.push('<blockquote class="chat-msg__cite">' + quoteBuf.join('<br>') + '</blockquote>');
          quoteBuf = [];
        }
        function flushPlain() {
          if (!plain.length) return;
          chunks.push(plain.join('\n'));
          plain = [];
        }
        for (let i = 0; i < lines.length; i++) {
          const line = lines[i];
          if (/^<(?:h[23]|blockquote|ul)\b/i.test(line)) {
            flushQuote();
            flushPlain();
            chunks.push(line);
            continue;
          }
          const m = /^(?:&gt;|＞)\s?(.*)$/.exec(line);
          if (m) {
            flushPlain();
            quoteBuf.push(m[1]);
          } else {
            flushQuote();
            plain.push(line);
          }
        }
        flushQuote();
        flushPlain();
        return chunks.join('\n');
      })(s);
      s = self.applyListBlocks(s);
      s = s.replace(
        /\[([^\]]{1,200})\]\((https?:\/\/[^)\s<>]{1,2000})\)/gi,
        function (m, label, url) {
          const href = self.safeHttpUrl(decodeBasic(url));
          if (!href) return m;
          return '<a href="' + escapeHtml(href) + '">' + label + '</a>';
        }
      );
      s = mapPlain(s, function (text) {
        text = text.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
        text = text.replace(/\+\+([^\+\n]+)\+\+/g, '<u class="chat-msg__u">$1</u>');
        text = text.replace(/\*([^*\n]+)\*/g, '<strong>$1</strong>');
        text = text.replace(
          /(^|[^a-zA-Z0-9_])_([^_\n]+)_(?![a-zA-Z0-9_])/g,
          '$1<em>$2</em>'
        );
        return text;
      });
      return s.replace(/\n/g, '<br>');
    },
    applyListBlocks(escaped) {
      const lines = String(escaped || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
      const chunks = [];
      let listBuf = [];
      let plain = [];
      function flushList() {
        if (!listBuf.length) return;
        chunks.push(
          '<ul class="chat-msg__list">'
            + listBuf.map(function (t) { return '<li>' + t + '</li>'; }).join('')
            + '</ul>'
        );
        listBuf = [];
      }
      function flushPlain() {
        if (!plain.length) return;
        chunks.push(plain.join('\n'));
        plain = [];
      }
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        if (/^<(?:h[23]|blockquote|ul)\b/i.test(line)) {
          flushList();
          flushPlain();
          chunks.push(line);
          continue;
        }
        const m = /^[-*•]\s+(.*)$/.exec(line);
        if (m) {
          flushPlain();
          listBuf.push(m[1]);
        } else {
          flushList();
          plain.push(line);
        }
      }
      flushList();
      flushPlain();
      return chunks.join('\n');
    },
    serializeEditor(root) {
      if (!root) return '';
      const self = this;
      function walk(node) {
        if (node.nodeType === Node.TEXT_NODE) {
          return (node.nodeValue || '').replace(/\u00a0/g, ' ');
        }
        if (node.nodeType !== Node.ELEMENT_NODE) return '';
        const tag = node.tagName.toLowerCase();
        if (tag === 'br') return '\n';
        if (tag === 'script' || tag === 'style' || tag === 'iframe'
            || tag === 'object' || tag === 'embed' || tag === 'img') {
          return '';
        }
        let inner = '';
        for (let i = 0; i < node.childNodes.length; i++) {
          inner += walk(node.childNodes[i]);
        }
        if (tag === 'strong' || tag === 'b') {
          const t = inner.trim();
          if (!t) return inner;
          return '*' + inner.replace(/\*/g, '') + '*';
        }
        if (tag === 'em' || tag === 'i') {
          const t = inner.trim();
          if (!t) return inner;
          return '_' + inner.replace(/_/g, '') + '_';
        }
        if (tag === 'u') {
          const t = inner.trim();
          if (!t) return inner;
          return '++' + inner.replace(/\+/g, '') + '++';
        }
        if (tag === 'h2') {
          const cleaned = inner.replace(/^\n+|\n+$/g, '');
          return '## ' + cleaned + '\n';
        }
        if (tag === 'h3') {
          const cleaned = inner.replace(/^\n+|\n+$/g, '');
          return '### ' + cleaned + '\n';
        }
        if (tag === 'a') {
          const href = self.safeHttpUrl(node.getAttribute('href') || '');
          if (!href) return inner;
          const label = (inner || href).replace(/[\[\]]/g, '');
          return '[' + label + '](' + href + ')';
        }
        if (tag === 'blockquote') {
          const cleaned = inner.replace(/\n+$/, '');
          if (!cleaned) return '\n';
          return cleaned.split('\n').map(function (line) {
            return '> ' + line.replace(/^>\s?/, '');
          }).join('\n') + '\n';
        }
        if (tag === 'li') {
          const cleaned = inner.replace(/^\n+|\n+$/g, '').replace(/\u200B/g, '');
          if (!cleaned.trim()) return '';
          return '- ' + cleaned.replace(/^[-*•]\s+/, '') + '\n';
        }
        if (tag === 'ul' || tag === 'ol') {
          const cleaned = inner.replace(/\n+$/, '');
          return cleaned ? cleaned + '\n' : '';
        }
        if (tag === 'div' || tag === 'p' || tag === 'h1'
            || tag === 'h2' || tag === 'h3' || tag === 'tr') {
          if (!inner) return '\n';
          return inner + (/\n$/.test(inner) ? '' : '\n');
        }
        return inner;
      }
      let out = '';
      for (let i = 0; i < root.childNodes.length; i++) {
        out += walk(root.childNodes[i]);
      }
      return out.replace(/\u00a0/g, ' ').replace(/\u200B/g, '').replace(/\n+$/, '');
    },
    syncBodyFromEditor() {
      const el = this.$refs.input;
      if (!el) {
        this.body = '';
        return;
      }
      // Contenteditable laisse souvent un seul <br> quand « vide »
      const raw = el.innerHTML.replace(/<br\s*\/?>/gi, '').replace(/&nbsp;/gi, '').replace(/\u200B/g, '').trim();
      if (!raw || raw === '<div></div>' || raw === '<p></p>') {
        if (el.innerHTML && el.innerHTML !== '') el.innerHTML = '';
        this.body = '';
        return;
      }
      this.body = this.serializeEditor(el);
    },
    setEditorFromMarkdown(md) {
      const el = this.$refs.input;
      const text = md || '';
      this.body = text;
      if (!el) return;
      el.innerHTML = text ? this.markdownToEditorHtml(text) : '';
      this.autoGrow();
    },
    focusEditor(atEnd) {
      const el = this.$refs.input;
      if (!el) return;
      // preventScroll : un focus() classique fait défiler les ancêtres et
      // glisse le fil sous le compositeur fixe.
      try { el.focus({ preventScroll: true }); }
      catch (_) { el.focus(); }
      if (atEnd) {
        try {
          const range = document.createRange();
          range.selectNodeContents(el);
          range.collapse(false);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
        } catch (_) {}
      }
    },
    getTextBeforeCaret() {
      const el = this.$refs.input;
      if (!el) return '';
      const sel = window.getSelection();
      if (!sel || !sel.rangeCount || !el.contains(sel.anchorNode)) {
        return this.serializeEditor(el);
      }
      const pre = sel.getRangeAt(0).cloneRange();
      pre.selectNodeContents(el);
      pre.setEnd(sel.getRangeAt(0).startContainer, sel.getRangeAt(0).startOffset);
      const frag = pre.cloneContents();
      const div = document.createElement('div');
      div.appendChild(frag);
      return this.serializeEditor(div);
    },
    getCaretMarkdownOffset() {
      return this.getTextBeforeCaret().length;
    },
    placeCaretInEditor(mdOffset) {
      const text = this.body || '';
      const off = Math.max(0, Math.min(mdOffset == null ? text.length : mdOffset, text.length));
      const ZW = '\u200B';
      this.setEditorFromMarkdown(text.slice(0, off) + ZW + text.slice(off));
      const el = this.$refs.input;
      if (!el) return;
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let node;
      while ((node = walker.nextNode())) {
        const idx = node.nodeValue.indexOf(ZW);
        if (idx < 0) continue;
        node.nodeValue = node.nodeValue.slice(0, idx) + node.nodeValue.slice(idx + 1);
        try {
          const range = document.createRange();
          range.setStart(node, idx);
          range.collapse(true);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
        } catch (_) {}
        break;
      }
      this.syncBodyFromEditor();
      if (this.$refs.input) {
        try { this.$refs.input.focus(); } catch (_) {}
      }
    },
    insertTextAtCaret(text) {
      const el = this.$refs.input;
      if (!el) return;
      el.focus();
      try {
        if (!document.execCommand('insertText', false, text)) {
          const sel = window.getSelection();
          if (sel && sel.rangeCount) {
            const range = sel.getRangeAt(0);
            range.deleteContents();
            const node = document.createTextNode(text);
            range.insertNode(node);
            range.setStartAfter(node);
            range.collapse(true);
            sel.removeAllRanges();
            sel.addRange(range);
          } else {
            el.appendChild(document.createTextNode(text));
          }
        }
      } catch (_) {
        el.appendChild(document.createTextNode(text));
      }
      this.syncBodyFromEditor();
    },
    replaceMarkdownRange(start, end, insert) {
      const text = this.body || '';
      const next = text.slice(0, start) + insert + text.slice(end);
      const caretAt = start + insert.length;
      this.body = next;
      this.placeCaretInEditor(caretAt);
      this.$nextTick(() => {
        if (this.$refs.input) this.$refs.input.focus();
        this.autoGrow();
        this.measureComposer();
      });
    },
    applyRichFormat(cmd) {
      this.closeMention();
      const el = this.$refs.input;
      if (el) el.focus();
      try {
        document.execCommand(cmd, false, null);
      } catch (_) {}
      this.syncBodyFromEditor();
      this.autoGrow();
      this.measureComposer();
    },
    onEditorPaste(ev) {
      ev.preventDefault();
      const clip = ev.clipboardData || window.clipboardData;
      const text = clip ? clip.getData('text/plain') : '';
      if (!text) return;
      try {
        document.execCommand('insertText', false, text);
      } catch (_) {
        this.insertTextAtCaret(text);
        return;
      }
      this.syncBodyFromEditor();
      this.autoGrow();
      this.measureComposer();
    },
    insertLink() {
      this.closeMention();
      const el = this.$refs.input;
      if (el) el.focus();
      const sel = window.getSelection();
      let selected = '';
      if (sel && sel.rangeCount && el && el.contains(sel.anchorNode)) {
        selected = String(sel.toString() || '').trim();
      }
      let url = window.prompt('Adresse du lien (http:// ou https://)', 'https://');
      if (url == null) return;
      url = this.safeHttpUrl(url);
      if (!url) {
        window.alert('Le lien doit commencer par http:// ou https://');
        return;
      }
      let label = selected;
      if (!label) {
        const asked = window.prompt('Texte affiché (optionnel)', url);
        if (asked == null) return;
        label = String(asked).trim() || url;
      }
      if (selected) {
        try {
          document.execCommand('createLink', false, url);
        } catch (_) {
          this.insertTextAtCaret('[' + label + '](' + url + ')');
          this.setEditorFromMarkdown(this.body);
          return;
        }
        // Forcer http(s) uniquement : resérialise
        this.syncBodyFromEditor();
        this.setEditorFromMarkdown(this.body);
      } else {
        this.insertTextAtCaret('');
        const safeLabel = label.replace(/</g, '');
        try {
          document.execCommand(
            'insertHTML',
            false,
            '<a href="' + escapeHtml(url) + '">' + escapeHtml(safeLabel) + '</a>&nbsp;'
          );
        } catch (_) {
          this.insertTextAtCaret('[' + label + '](' + url + ')');
        }
        this.syncBodyFromEditor();
        this.setEditorFromMarkdown(this.body);
      }
      this.$nextTick(() => {
        this.focusEditor(true);
        this.autoGrow();
        this.measureComposer();
      });
    },
    isLeadingHidden(index) {
      const list = this.threadList || [];
      for (let i = 0; i < index; i++) {
        const m = list[i];
        if (!m.hidden || m.deleted) return false;
      }
      return true;
    },
    followingHidden(index) {
      const list = this.threadList || [];
      const out = [];
      for (let i = index + 1; i < list.length; i++) {
        const m = list[i];
        if (m.hidden && !m.deleted) out.push(m);
        else break;
      }
      return out;
    },
    replyPreview(msg) {
      if (!msg) return '';
      if (msg.deleted) return '…';
      const body = (msg.body || '').trim();
      if (body) return body.length > 80 ? body.slice(0, 77) + '…' : body;
      if (msg.attachments && msg.attachments.length) {
        const n = msg.attachments.length;
        return n > 1 ? (n + ' pièces jointes') : 'Pièce jointe';
      }
      return '…';
    },
    messageActivityIso(msg) {
      if (!msg) return '';
      return msg.edited_at || msg.created_at || '';
    },
    readersFor(msg) {
      if (!msg || msg.author_id !== this.currentUserId || msg.deleted || msg.highlight) {
        return [];
      }
      const activity = this.messageActivityIso(msg);
      const activityMs = Date.parse(activity);
      if (!activityMs) return [];
      const authorId = Number(msg.author_id);
      return (this.readCursors || []).filter(function (c) {
        if (!c || c.last_read_at == null) return false;
        if (Number(c.user_id) === authorId) return false;
        const t = Date.parse(c.last_read_at);
        return !!t && t >= activityMs;
      });
    },
    readSummary(msg) {
      const readers = this.readersFor(msg);
      if (!readers.length) return '';
      if (readers.length === 1) return 'Lu par ' + readers[0].name;
      if (readers.length === 2) {
        return 'Lu par ' + readers[0].name + ' et ' + readers[1].name;
      }
      return 'Lu par ' + readers[0].name + ' et ' + (readers.length - 1) + ' autres';
    },
    readersListTitle(msg) {
      return this.readersFor(msg).map(function (r) { return r.name; }).join(', ');
    },
    toggleReadDetails(msgId) {
      this.readDetailsId = this.readDetailsId === msgId ? null : msgId;
    },
    applyReadCursor(cursor) {
      if (!cursor || cursor.user_id == null || !cursor.last_read_at) return;
      const uid = Number(cursor.user_id);
      const idx = (this.readCursors || []).findIndex(function (c) {
        return Number(c.user_id) === uid;
      });
      if (idx >= 0) {
        const prev = this.readCursors[idx];
        const prevMs = Date.parse(prev.last_read_at || '') || 0;
        const nextMs = Date.parse(cursor.last_read_at) || 0;
        if (nextMs < prevMs) return;
        this.readCursors.splice(idx, 1, Object.assign({}, prev, cursor));
      } else {
        this.readCursors = (this.readCursors || []).concat([cursor]);
      }
    },
    messageIdFromEl(el) {
      if (!el || !el.id) return null;
      const m = /^chat-msg-(\d+)$/.exec(el.id);
      return m ? parseInt(m[1], 10) : null;
    },
    isPageVisible() {
      return typeof document === 'undefined' || document.visibilityState !== 'hidden';
    },
    isMessageOnScreen(entry) {
      if (!entry || !entry.isIntersecting) return false;
      if (entry.intersectionRatio >= 0.35) return true;
      return entry.intersectionRect && entry.intersectionRect.height >= 80;
    },
    clearReadDwell(id) {
      if (!this._readDwellTimers) return;
      const t = this._readDwellTimers[id];
      if (t) clearTimeout(t);
      delete this._readDwellTimers[id];
    },
    clearAllReadDwells() {
      if (!this._readDwellTimers) return;
      Object.keys(this._readDwellTimers).forEach((id) => this.clearReadDwell(id));
    },
    startReadDwell(id) {
      if (!id || !this.isPageVisible()) return;
      if (!this._readDwellTimers) this._readDwellTimers = Object.create(null);
      if (this._readDwellTimers[id]) return;
      const msg = this.findMessageById(id);
      if (!msg || msg.deleted) return;
      if (Number(msg.author_id) === Number(this.currentUserId)) return;
      const act = Date.parse(this.messageActivityIso(msg));
      const readMs = this.ownLastReadMs();
      if (act && readMs != null && act <= readMs) return;
      this._readDwellTimers[id] = setTimeout(() => {
        if (this._readDwellTimers) delete this._readDwellTimers[id];
        this.queueMarkMessageRead(id);
      }, this.READ_DWELL_MS);
    },
    queueMarkMessageRead(id) {
      const msg = this.findMessageById(id);
      if (!msg || msg.deleted) return;
      const ms = Date.parse(this.messageActivityIso(msg));
      if (!ms) return;
      const prev = this._queuedReadMsg;
      const prevMs = prev ? Date.parse(this.messageActivityIso(prev)) || 0 : 0;
      if (!prev || ms >= prevMs) this._queuedReadMsg = msg;
      if (this._readTimer) return;
      this._readTimer = setTimeout(() => {
        this._readTimer = null;
        const next = this._queuedReadMsg;
        this._queuedReadMsg = null;
        if (next) this.markRead(next);
      }, 80);
    },
    markRead(msg) {
      if (!msg || !msg.id) return;
      if (!this.isPageVisible()) return;
      const activityIso = this.messageActivityIso(msg);
      const activityMs = Date.parse(activityIso);
      if (!activityMs) return;
      const already = this.ownLastReadMs();
      if (already != null && already >= activityMs) return;
      this._lastReadSentAt = Date.now();
      this.applyReadCursor({
        user_id: this.currentUserId,
        last_read_at: activityIso,
      });
      if (this.ws && this.ws.readyState === 1) {
        try {
          this.ws.send(JSON.stringify({ type: 'chat.read', message_id: msg.id }));
          return;
        } catch (_) { /* fallback HTTP */ }
      }
      if (!this.apiReadUrl) return;
      const fd = new FormData();
      fd.append('message_id', String(msg.id));
      fetch(this.apiReadUrl, {
        method: 'POST',
        headers: { 'X-CSRFToken': this.csrfToken },
        body: fd,
        credentials: 'same-origin',
      }).then((r) => r.json()).then((data) => {
        if (data && data.ok && data.cursor) this.applyReadCursor(data.cursor);
      }).catch(function () { /* ignore */ });
    },
    onReadIntersect(entries) {
      if (this._dead || !this.isPageVisible()) return;
      for (let i = 0; i < entries.length; i++) {
        const entry = entries[i];
        const id = this.messageIdFromEl(entry.target);
        if (!id) continue;
        if (this.isMessageOnScreen(entry)) this.startReadDwell(id);
        else this.clearReadDwell(id);
      }
    },
    observeThreadMessages() {
      if (!this._readIo) return;
      const thread = this.$refs.thread;
      if (!thread) return;
      if (!this._readObservedEls) this._readObservedEls = new WeakSet();
      const nodes = thread.querySelectorAll('.chat-msg[id^="chat-msg-"]');
      for (let i = 0; i < nodes.length; i++) {
        const el = nodes[i];
        if (this._readObservedEls.has(el)) continue;
        this._readObservedEls.add(el);
        this._readIo.observe(el);
      }
    },
    bindReadObserver() {
      if (this.threadsMode || this._readIo) return;
      if (typeof IntersectionObserver === 'undefined') return;
      const thread = this.$refs.thread;
      if (!thread) return;
      this._readDwellTimers = Object.create(null);
      this._readObservedEls = new WeakSet();
      this._readIo = new IntersectionObserver((entries) => this.onReadIntersect(entries), {
        root: null,
        threshold: [0, 0.2, 0.35, 0.5, 0.75, 1],
      });
      if (typeof MutationObserver !== 'undefined') {
        this._readMo = new MutationObserver(() => this.observeThreadMessages());
        this._readMo.observe(thread, { childList: true, subtree: true });
      }
      this.observeThreadMessages();
    },
    unbindReadObserver() {
      this.clearAllReadDwells();
      if (this._readTimer) {
        clearTimeout(this._readTimer);
        this._readTimer = null;
      }
      this._queuedReadMsg = null;
      if (this._readMo) {
        try { this._readMo.disconnect(); } catch (_) { /* ignore */ }
        this._readMo = null;
      }
      if (this._readIo) {
        try { this._readIo.disconnect(); } catch (_) { /* ignore */ }
        this._readIo = null;
      }
      this._readObservedEls = null;
    },
    recheckVisibleMessages() {
      if (this._dead || !this.isPageVisible()) return;
      this.clearAllReadDwells();
      if (!this._readIo) {
        this.bindReadObserver();
        return;
      }
      this._readIo.disconnect();
      this._readObservedEls = new WeakSet();
      this.observeThreadMessages();
    },
    bindReplySwipe() {
      const thread = this.$refs.thread;
      if (!thread || thread.dataset.replySwipe === '1') return;
      thread.dataset.replySwipe = '1';
      const room = this;
      const THRESHOLD = 64;
      // Droite = répondre, gauche = épingler.
      const state = {
        tracking: false,
        locked: null,
        startX: 0,
        startY: 0,
        dx: 0,
        wrap: null,
        msgEl: null,
        hint: null,
        hintPin: null,
        msgId: null,
        armed: false,
        moved: false,
      };
      let suppressClick = false;
      let snapSeq = 0;

      function resist(x) {
        const sign = x < 0 ? -1 : 1;
        const ax = Math.abs(x);
        if (ax <= THRESHOLD) return sign * ax;
        const extra = 24 * (1 - Math.exp(-(ax - THRESHOLD) / 48));
        return sign * (THRESHOLD + extra);
      }

      function clearHint(el) {
        if (!el) return;
        el.style.opacity = '';
        el.style.transform = '';
      }

      function releaseVisual(wrap, msgEl, hint, hintPin) {
        if (!msgEl) return;
        const token = String(++snapSeq);
        msgEl.dataset.replySnap = token;
        if (wrap) wrap.classList.remove('is-reply-dragging', 'is-pin-swipe');
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            if (msgEl.dataset.replySnap !== token) return;
            msgEl.style.transform = '';
            delete msgEl.dataset.replySnap;
            clearHint(hint);
            clearHint(hintPin);
            if (wrap) wrap.classList.remove('is-armed');
          });
        });
      }

      function reset() {
        const wrap = state.wrap;
        const msgEl = state.msgEl;
        const hint = state.hint;
        const hintPin = state.hintPin;
        state.tracking = false;
        state.locked = null;
        state.dx = 0;
        state.wrap = null;
        state.msgEl = null;
        state.hint = null;
        state.hintPin = null;
        state.msgId = null;
        state.armed = false;
        releaseVisual(wrap, msgEl, hint, hintPin);
      }

      function dropTracking() {
        const msgEl = state.msgEl;
        const wrap = state.wrap;
        const hint = state.hint;
        const hintPin = state.hintPin;
        state.tracking = false;
        state.locked = null;
        state.dx = 0;
        state.wrap = null;
        state.msgEl = null;
        state.hint = null;
        state.hintPin = null;
        state.msgId = null;
        state.armed = false;
        if (msgEl) {
          msgEl.style.transform = '';
          delete msgEl.dataset.replySnap;
        }
        clearHint(hint);
        clearHint(hintPin);
        if (wrap) wrap.classList.remove('is-armed', 'is-reply-dragging', 'is-pin-swipe');
      }

      function setOffset(raw) {
        const dx = resist(raw);
        state.dx = dx;
        state.msgEl.style.transform = 'translate3d(' + dx.toFixed(1) + 'px,0,0)';
        const p = Math.min(1, Math.abs(dx) / THRESHOLD);
        const active = state.locked === 'pin' ? state.hintPin : state.hint;
        const idle = state.locked === 'pin' ? state.hint : state.hintPin;
        if (idle) {
          idle.style.opacity = '0';
          idle.style.transform = 'scale(.72)';
        }
        if (active) {
          active.style.opacity = String(p);
          active.style.transform = 'scale(' + (0.72 + 0.28 * p).toFixed(3) + ')';
        }
        const armed = Math.abs(dx) >= THRESHOLD;
        if (armed !== state.armed) {
          state.armed = armed;
          state.wrap.classList.toggle('is-armed', armed);
          if (armed && typeof navigator !== 'undefined' && navigator.vibrate) {
            try { navigator.vibrate(10); } catch (_) { /* ignore */ }
          }
        }
      }

      function begin(node, x, y) {
        if (!node || !node.closest) return false;
        if (node.closest('button, input, textarea, select, label')) return false;
        const msgEl = node.closest('.chat-msg');
        if (!msgEl || !thread.contains(msgEl)) return false;
        const wrap = msgEl.closest('.chat-msg-swipe');
        if (!wrap) return false;
        const rawId = msgEl.id && msgEl.id.indexOf('chat-msg-') === 0
          ? msgEl.id.slice('chat-msg-'.length)
          : '';
        const msgId = Number(rawId);
        if (!msgId) return false;
        if (state.tracking) reset();
        msgEl.dataset.replySnap = 'live';
        msgEl.style.transform = '';
        wrap.classList.remove('is-armed', 'is-reply-dragging', 'is-pin-swipe');
        const hintEl = wrap.querySelector('.chat-msg-swipe__hint:not(.chat-msg-swipe__hint--pin)');
        const hintPinEl = wrap.querySelector('.chat-msg-swipe__hint--pin');
        clearHint(hintEl);
        clearHint(hintPinEl);
        state.tracking = true;
        state.locked = null;
        state.startX = x;
        state.startY = y;
        state.dx = 0;
        state.wrap = wrap;
        state.msgEl = msgEl;
        state.hint = hintEl;
        state.hintPin = hintPinEl;
        state.msgId = msgId;
        state.armed = false;
        state.moved = false;
        return true;
      }

      function move(x, y, evt) {
        if (!state.tracking) return;
        const mx = x - state.startX;
        const my = y - state.startY;
        if (state.locked === null) {
          if (Math.abs(mx) < 10 && Math.abs(my) < 10) return;
          if (Math.abs(mx) < Math.abs(my) * 1.15) {
            dropTracking();
            return;
          }
          state.locked = mx < 0 ? 'pin' : 'reply';
          state.wrap.classList.add('is-reply-dragging');
          if (state.locked === 'pin') state.wrap.classList.add('is-pin-swipe');
        }
        if (evt && evt.cancelable === false) {
          reset();
          return;
        }
        if (evt && evt.cancelable) evt.preventDefault();
        state.moved = true;
        const raw = state.locked === 'pin' ? Math.min(0, mx) : Math.max(0, mx);
        setOffset(raw);
      }

      function end() {
        if (!state.tracking || (state.locked !== 'reply' && state.locked !== 'pin')) {
          dropTracking();
          return;
        }
        const hit = Math.abs(state.dx) >= THRESHOLD;
        const id = state.msgId;
        const mode = state.locked;
        const moved = state.moved;
        reset();
        if (moved) {
          suppressClick = true;
          setTimeout(() => { suppressClick = false; }, 450);
        }
        if (!hit || !id) return;
        if (mode === 'pin') {
          if (room.apiPinUrl) room.togglePinById(id);
          return;
        }
        const msg = room.findMessageById(id);
        if (msg && !msg.deleted) room.startReply(msg);
      }

      function onTouchStart(e) {
        if (e.touches.length !== 1) return;
        begin(e.target, e.touches[0].clientX, e.touches[0].clientY);
      }
      function onTouchMove(e) {
        if (!state.tracking || e.touches.length !== 1) return;
        move(e.touches[0].clientX, e.touches[0].clientY, e);
      }
      function onTouchEnd() { end(); }
      function onTouchCancel() {
        if (state.locked === 'reply' || state.locked === 'pin') reset();
        else dropTracking();
      }

      function onPointerDown(e) {
        if (e.pointerType !== 'pen') return;
        if (!begin(e.target, e.clientX, e.clientY)) return;
        try { thread.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
      }
      function onPointerMove(e) {
        if (e.pointerType !== 'pen' || !state.tracking) return;
        move(e.clientX, e.clientY, e);
      }
      function onPointerUp(e) {
        if (e.pointerType !== 'pen') return;
        end();
      }
      function onPointerCancel(e) {
        if (e.pointerType !== 'pen') return;
        reset();
      }
      function onClickCapture(e) {
        if (!suppressClick) return;
        suppressClick = false;
        e.preventDefault();
        e.stopPropagation();
      }

      thread.addEventListener('touchstart', onTouchStart, { passive: true });
      thread.addEventListener('touchmove', onTouchMove, { passive: false });
      thread.addEventListener('touchend', onTouchEnd);
      thread.addEventListener('touchcancel', onTouchCancel);
      thread.addEventListener('pointerdown', onPointerDown);
      thread.addEventListener('pointermove', onPointerMove);
      thread.addEventListener('pointerup', onPointerUp);
      thread.addEventListener('pointercancel', onPointerCancel);
      thread.addEventListener('click', onClickCapture, true);
      this._replySwipeTeardown = function () {
        thread.removeEventListener('touchstart', onTouchStart);
        thread.removeEventListener('touchmove', onTouchMove);
        thread.removeEventListener('touchend', onTouchEnd);
        thread.removeEventListener('touchcancel', onTouchCancel);
        thread.removeEventListener('pointerdown', onPointerDown);
        thread.removeEventListener('pointermove', onPointerMove);
        thread.removeEventListener('pointerup', onPointerUp);
        thread.removeEventListener('pointercancel', onPointerCancel);
        thread.removeEventListener('click', onClickCapture, true);
        delete thread.dataset.replySwipe;
      };
    },
    unbindReplySwipe() {
      if (this._replySwipeTeardown) {
        this._replySwipeTeardown();
        this._replySwipeTeardown = null;
      }
    },
    startReply(msg) {
      if (!msg || msg.deleted) return;
      this.cancelEdit();
      this.replyTo = msg;
      this._replyContextId = msg.id;
      if (this.archiveOpen) this.closeArchive();
      this.composerToolsOpen = true;
      this.closeMention();
      let handle = '';
      const authorId = msg.author_id;
      if (authorId && authorId !== this.currentUserId) {
        const mem = (this.members || []).find(function (m) {
          return Number(m.id) === Number(authorId);
        });
        handle = mem ? this.mentionHandle(mem) : (msg.author_username || '');
      }
      if (handle) {
        const token = '@' + handle;
        const cur = (this.body || '').trimStart();
        if (!cur.toLowerCase().startsWith(token.toLowerCase())) {
          this.setEditorFromMarkdown(token + (cur ? ' ' + cur : ' '));
        }
      }
      this.$nextTick(() => {
        this.measureComposer();
        this.focusEditor(true);
        this.autoGrow();
        this.revealReplyContext(msg);
        this.onFocus();
      });
    },
    _setTitleEl(text) {
      const el = this.$refs.titleEl;
      if (el) el.textContent = text || '';
    },
    onTitleFocus() {
      if (!this.canRenameTitle || this.titleBusy) return;
      this.titleEditing = true;
      this._titleFocusValue = this.roomTitle || '';
      const el = this.$refs.titleEl;
      if (!el) return;
      // Resynchronise depuis l’état JS (évite un h1 vidé par une sync Alpine).
      if (!(el.textContent || '').trim() && this.roomTitle) {
        el.textContent = this.roomTitle;
      }
      this.$nextTick(() => {
        try {
          const range = document.createRange();
          range.selectNodeContents(el);
          const sel = window.getSelection();
          if (sel) {
            sel.removeAllRanges();
            sel.addRange(range);
          }
        } catch (e) { /* ignore */ }
      });
    },
    cancelTitleEdit() {
      this.titleEditing = false;
      this._setTitleEl(this.roomTitle || '');
      const el = this.$refs.titleEl;
      if (el && typeof el.blur === 'function') el.blur();
    },
    async onTitleBlur() {
      if (!this.canRenameTitle) return;
      const el = this.$refs.titleEl;
      const raw = el ? String(el.textContent || '') : '';
      const next = raw.replace(/\s+/g, ' ').trim();
      this.titleEditing = false;
      if (!next) {
        this._setTitleEl(this.roomTitle || '');
        return;
      }
      if (next === (this.roomTitle || '') || !this.apiRenameUrl) {
        this._setTitleEl(this.roomTitle || next);
        return;
      }
      if (this.titleBusy) return;
      this.titleBusy = true;
      const previous = this.roomTitle || '';
      this.roomTitle = next;
      this._setTitleEl(next);
      const fd = new FormData();
      fd.append('title', next);
      try {
        const r = await fetch(this.apiRenameUrl, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
        });
        const data = await r.json();
        if (!data.ok) {
          this.roomTitle = previous;
          this._setTitleEl(previous);
          alert(data.error || 'Erreur');
        } else {
          this.roomTitle = data.title || next;
          this._setTitleEl(this.roomTitle);
          if (typeof document !== 'undefined' && document.title) {
            document.title = this.roomTitle + ' — Chat JOY';
          }
        }
      } catch (e) {
        this.roomTitle = previous;
        this._setTitleEl(previous);
        alert('Échec du renommage');
      }
      this.titleBusy = false;
    },
    startEdit(msg) {
      if (!msg || msg.deleted || msg.author_id !== this.currentUserId || msg.highlight) return;
      this.clearReply();
      if (this.archiveOpen) this.closeArchive();
      this.replyTo = null;
      this._replyContextId = msg.id;
      this.composerToolsOpen = true;
      this.closeMention();
      this.editingId = msg.id;
      this.editPreview = this.replyPreview(msg);
      this.setEditorFromMarkdown(msg.body || '');
      this.clearPendingFiles();
      this.editingAttachments = (msg.attachments || []).map(function (a) {
        return {
          id: a.id,
          name: a.name || '',
          url: a.url || '',
          size: a.size || 0,
          isImage: !!a.is_image,
          key: 'ex-' + a.id,
        };
      });
      this.$nextTick(() => {
        this.measureComposer();
        this.focusEditor(true);
        this.autoGrow();
        this.revealReplyContext(msg);
        this.onFocus();
      });
    },
    cancelEdit() {
      if (!this.editingId) return;
      this.editingId = null;
      this._replyContextId = null;
      this.editPreview = '';
      this.editingAttachments = [];
      this.clearPendingFiles();
      this.hideAttZoom();
      this.setEditorFromMarkdown('');
      this.$nextTick(() => this.measureComposer());
    },
    async deleteOwnMessage(msg) {
      if (!msg || msg.deleted || msg.author_id !== this.currentUserId || msg.highlight) {
        return;
      }
      if (!this.apiDeleteUrl || this.busyDelete) return;
      if (!window.confirm('Supprimer ce message pour tout le monde ?')) return;
      this.busyDelete = msg.id;
      if (this.editingId === msg.id) this.cancelEdit();
      if (this.replyTo && this.replyTo.id === msg.id) this.clearReply();
      const fd = new FormData();
      fd.append('message_id', msg.id);
      try {
        const r = await fetch(this.apiDeleteUrl, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
        });
        const data = await r.json();
        if (!data.ok) {
          alert(data.error || 'Erreur');
        } else if (data.message) {
          this.removeDeletedMessage(data.message);
        }
      } catch (e) {
        alert('Échec de la suppression');
      }
      this.busyDelete = null;
    },
    _dropMessage(list, id) {
      if (!list) return;
      const idx = list.findIndex((m) => m && m.id === id);
      if (idx >= 0) list.splice(idx, 1);
    },
    _insertMessageChrono(list, message) {
      const item = this._normalizeIncoming(message);
      this._rememberAuthorTint(item);
      const t = Date.parse(item.created_at) || 0;
      let i = list.length;
      while (i > 0 && (Date.parse(list[i - 1].created_at) || 0) > t) i -= 1;
      list.splice(i, 0, item);
    },
    async setPersonalState(msg, action) {
      if (!msg || msg.deleted || !this.apiPersonalUrl || this.busyPersonal) return;
      if (action === 'dismiss') {
        const ok = window.confirm(
          'Supprimer ce message de votre historique ? Les autres musiciens le verront toujours.'
        );
        if (!ok) return;
      }
      this.busyPersonal = msg.id;
      const fd = new FormData();
      fd.append('message_id', msg.id);
      fd.append('action', action);
      try {
        const r = await fetch(this.apiPersonalUrl, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
        });
        const data = await r.json();
        if (!data.ok) {
          alert(data.error || 'Erreur');
        } else if (action === 'restore' && data.message) {
          this._dropMessage(this.archiveMessages, msg.id);
          this._insertMessageChrono(this.messages, data.message);
        } else if (action === 'archive') {
          this._dropMessage(this.messages, msg.id);
        } else if (action === 'dismiss') {
          this._dropMessage(this.messages, msg.id);
          this._dropMessage(this.archiveMessages, msg.id);
        }
      } catch (e) {
        alert('Échec de l’action');
      }
      this.busyPersonal = null;
    },
    removeDeletedMessage(message) {
      if (!message || !message.id) return;
      const id = message.id;
      const strip = (list) => {
        const idx = list.findIndex(m => m.id === id);
        if (idx >= 0) list.splice(idx, 1);
        for (let i = 0; i < list.length; i++) {
          const m = list[i];
          if (!m || !m.reply_to || m.reply_to.id !== id) continue;
          m.reply_to = Object.assign({}, m.reply_to, {
            deleted: true,
            body_preview: '…',
          });
        }
      };
      strip(this.messages);
      strip(this.archiveMessages);
      this._dropPin(id);
      if (this.editingId === id) this.cancelEdit();
      if (this.replyTo && this.replyTo.id === id) this.clearReply();
    },
    removeEditingAttachment(id) {
      this.editingAttachments = (this.editingAttachments || []).filter(function (a) {
        return a.id !== id;
      });
      this.hideAttZoom();
      this.$nextTick(() => this.measureComposer());
    },
    clearReply() {
      this.replyTo = null;
      this._replyContextId = null;
      this.$nextTick(() => this.autoGrow());
    },
    closeMention() {
      this.mentionOpen = false;
      this.mentionQuery = '';
      this.mentionStart = -1;
      this.mentionIndex = 0;
      this.mentionSuggestions = [];
    },
    mentionMatch(mem, query) {
      if (!mem || !(mem.username || mem.handle)) return false;
      if (Number(mem.id) === Number(this.currentUserId)) return false;
      if (!query) return true;
      function fold(s) {
        try {
          return String(s).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
        } catch (e) {
          return String(s).toLowerCase();
        }
      }
      const q = fold(query);
      const user = fold(mem.username || '');
      const handle = fold(mem.handle || '');
      const name = fold(mem.name || '');
      const parts = name.split(/[\s-]+/).filter(Boolean);
      if (handle.startsWith(q)) return true;
      if (user.startsWith(q)) return true;
      if (parts.some(function (p) { return p.startsWith(q); })) return true;
      if (q.length >= 2 && (user.includes(q) || name.includes(q) || handle.includes(q))) return true;
      return false;
    },
    async loadMembers() {
      if (!this.apiMembersUrl) {
        this.membersLoaded = true;
        return;
      }
      try {
        const sep = this.apiMembersUrl.indexOf('?') >= 0 ? '&' : '?';
        const url = this.apiMembersUrl + sep + '_=' + Date.now();
        const r = await fetch(url, {
          headers: { 'Accept': 'application/json', 'Cache-Control': 'no-cache' },
          credentials: 'same-origin',
          cache: 'no-store',
        });
        if (!r.ok) throw new Error('members http ' + r.status);
        const data = await r.json();
        if (data && data.ok && Array.isArray(data.members) && data.members.length) {
          this.members = data.members;
          this._memberByUser = null;
        }
      } catch (e) { /* garde la liste embarquée */ }
      this.membersLoaded = true;
    },
    refreshMention(cursorPos) {
      const text = this.body || '';
      const pos = cursorPos != null ? cursorPos : text.length;
      const before = text.slice(0, pos);
      const m = before.match(/(^|[\s\n])@([^\s@]*(?: [A-Za-zÀ-ÿ]*)?)$/u);
      if (!m) {
        this.closeMention();
        return;
      }
      const query = m[2] || '';
      this.mentionStart = before.length - query.length - 1;
      this.mentionQuery = query;
      const self = this;
      const scored = (this.members || []).filter(function (mem) {
        return self.mentionMatch(mem, query);
      }).map(function (mem) {
        const q = query.toLowerCase();
        const user = String(mem.username || '').toLowerCase();
        const handle = String(mem.handle || '').toLowerCase();
        const name = (mem.name || '').toLowerCase();
        let score = 50;
        if (handle.startsWith(q)) score = 0;
        else if (user.startsWith(q)) score = 1;
        else if (name.split(/[\s-]+/).some(function (p) { return p.startsWith(q); })) score = 2;
        return { mem: mem, score: score, label: handle || name };
      });
      scored.sort(function (a, b) {
        if (a.score !== b.score) return a.score - b.score;
        return a.label.localeCompare(b.label, 'fr');
      });
      this.mentionSuggestions = scored.slice(0, 15).map(function (x) { return x.mem; });
      this.mentionIndex = 0;
      this.mentionOpen = true;
      this.$nextTick(() => this.measureComposer());
    },
    pickMention(mem) {
      const handle = this.mentionHandle(mem);
      if (!handle) return;
      this.syncBodyFromEditor();
      const text = this.body || '';
      const start = this.mentionStart >= 0 ? this.mentionStart : text.length;
      let end = start + 1 + (this.mentionQuery || '').length;
      const caret = this.getCaretMarkdownOffset();
      if (caret > start) end = Math.max(end, caret);
      const insert = '@' + handle + ' ';
      this.closeMention();
      this.replaceMarkdownRange(start, end, insert);
    },
    async startMentionPicker() {
      if (!this.membersLoaded || !(this.members && this.members.length)) {
        await this.loadMembers();
      }
      this.syncBodyFromEditor();
      const text = this.body || '';
      let pos = this.getCaretMarkdownOffset();
      if (pos == null) pos = text.length;
      const before = text.slice(0, pos);
      const needsAt = !/(^|[\s\n])@$/.test(before) && !/(^|[\s\n])@[^\s@]*$/.test(before);
      if (needsAt) {
        this.replaceMarkdownRange(pos, pos, '@');
        pos += 1;
        this.$nextTick(() => {
          this.refreshMention(pos);
          this.autoGrow();
          this.measureComposer();
        });
        return;
      }
      this.focusEditor(false);
      this.placeCaretInEditor(pos);
      this.refreshMention(pos);
      this.autoGrow();
      this.measureComposer();
    },
    async onBodyInput() {
      this.syncBodyFromEditor();
      this.autoGrow();
      if (!this.membersLoaded) await this.loadMembers();
      const pos = this.getCaretMarkdownOffset();
      this.refreshMention(pos);
    },
    getBlockquoteAtCaret() {
      const el = this.$refs.input;
      const sel = window.getSelection();
      if (!el || !sel || !sel.anchorNode) return null;

      const findFrom = (node) => {
        if (!node) return null;
        let n = node.nodeType === 1 ? node : node.parentElement;
        while (n && n !== el) {
          if (n.tagName && n.tagName.toLowerCase() === 'blockquote') return n;
          n = n.parentElement;
        }
        return null;
      };

      let bq = findFrom(sel.anchorNode) || findFrom(sel.focusNode);
      if (bq) return bq;

      // Fréquent en mode modification : la sélection est sur la racine
      // contenteditable, pas à l’intérieur du <blockquote> enfant.
      if (sel.anchorNode === el) {
        const offset = sel.anchorOffset;
        if (offset > 0) {
          const prev = el.childNodes[offset - 1];
          if (prev && prev.nodeType === 1 && prev.tagName.toLowerCase() === 'blockquote') {
            return prev;
          }
          bq = findFrom(prev);
          if (bq) return bq;
        }
        if (offset < el.childNodes.length) {
          const next = el.childNodes[offset];
          if (next && next.nodeType === 1 && next.tagName.toLowerCase() === 'blockquote') {
            return next;
          }
          bq = findFrom(next);
          if (bq) return bq;
        }
      }
      return null;
    },
    placeCaretInNode(node, offset) {
      try {
        const sel = window.getSelection();
        const range = document.createRange();
        range.setStart(node, offset == null ? 0 : offset);
        range.collapse(true);
        sel.removeAllRanges();
        sel.addRange(range);
      } catch (_) {}
    },
    unwrapBlockquote(bq) {
      if (!bq || !bq.parentNode) return;
      const parent = bq.parentNode;
      while (bq.firstChild) {
        parent.insertBefore(bq.firstChild, bq);
      }
      parent.removeChild(bq);
    },
    /** Sort de la citation : texte avant le caret reste cité ; la suite est hors citation. */
    exitBlockquoteAtCaret() {
      const el = this.$refs.input;
      const bq = this.getBlockquoteAtCaret();
      const sel = window.getSelection();
      if (!el || !bq || !sel || !sel.rangeCount) return false;
      const range = sel.getRangeAt(0);
      const caretInside = bq === range.endContainer || bq.contains(range.endContainer);

      if (caretInside) {
        const afterRange = document.createRange();
        afterRange.selectNodeContents(bq);
        afterRange.setStart(range.endContainer, range.endOffset);
        let afterFrag = null;
        try {
          afterFrag = afterRange.extractContents();
        } catch (_) {
          afterFrag = null;
        }
        while (bq.lastChild) {
          const last = bq.lastChild;
          if (last.nodeType === Node.ELEMENT_NODE && last.tagName.toLowerCase() === 'br') {
            bq.removeChild(last);
            continue;
          }
          if (last.nodeType === Node.TEXT_NODE && !/[^\s\u200B]/.test(last.nodeValue || '')) {
            bq.removeChild(last);
            continue;
          }
          break;
        }
        const zw = document.createTextNode('\u200B');
        if (bq.nextSibling) el.insertBefore(zw, bq.nextSibling);
        else el.appendChild(zw);
        if (afterFrag) {
          const hasContent = (afterFrag.textContent || '').replace(/[\s\u200B]/g, '').length
            || (afterFrag.querySelector && afterFrag.querySelector('img,br,a'));
          if (hasContent) {
            el.insertBefore(afterFrag, zw.nextSibling);
          }
        }
        if (!bq.childNodes.length) {
          bq.parentNode && bq.parentNode.removeChild(bq);
        }
        this.placeCaretInNode(zw, 1);
        return true;
      }

      // Caret hors du blockquote (racine) : placer la suite juste après
      const zw = document.createTextNode('\u200B');
      if (bq.nextSibling) el.insertBefore(zw, bq.nextSibling);
      else el.appendChild(zw);
      this.placeCaretInNode(zw, 1);
      return true;
    },
    applyQuote() {
      this.closeMention();
      const el = this.$refs.input;
      if (!el) return;
      el.focus();
      const bq = this.getBlockquoteAtCaret();
      try {
        if (bq) {
          // Toggle off : unwrap fiable (formatBlock('div') échoue souvent ici)
          this.unwrapBlockquote(bq);
        } else if (!document.execCommand('formatBlock', false, 'blockquote')) {
          document.execCommand('formatBlock', false, '<blockquote>');
        }
      } catch (_) {}
      this.syncBodyFromEditor();
      this.autoGrow();
      this.measureComposer();
    },
    getListItemAtCaret() {
      const el = this.$refs.input;
      const sel = window.getSelection();
      if (!el || !sel || !sel.anchorNode) return null;
      const findFrom = (node) => {
        if (!node) return null;
        let n = node.nodeType === 1 ? node : node.parentElement;
        while (n && n !== el) {
          if (n.tagName && n.tagName.toLowerCase() === 'li') return n;
          n = n.parentElement;
        }
        return null;
      };
      let li = findFrom(sel.anchorNode) || findFrom(sel.focusNode);
      if (li) return li;
      if (sel.anchorNode === el) {
        const offset = sel.anchorOffset;
        if (offset > 0) {
          const prev = el.childNodes[offset - 1];
          if (prev && prev.nodeType === 1) {
            if (prev.tagName.toLowerCase() === 'li') return prev;
            if (prev.tagName.toLowerCase() === 'ul' || prev.tagName.toLowerCase() === 'ol') {
              return prev.lastElementChild && prev.lastElementChild.tagName.toLowerCase() === 'li'
                ? prev.lastElementChild
                : findFrom(prev);
            }
            li = findFrom(prev);
            if (li) return li;
          }
        }
        if (offset < el.childNodes.length) {
          const next = el.childNodes[offset];
          if (next && next.nodeType === 1) {
            if (next.tagName.toLowerCase() === 'li') return next;
            if (next.tagName.toLowerCase() === 'ul' || next.tagName.toLowerCase() === 'ol') {
              return next.firstElementChild && next.firstElementChild.tagName.toLowerCase() === 'li'
                ? next.firstElementChild
                : findFrom(next);
            }
            li = findFrom(next);
            if (li) return li;
          }
        }
      }
      return null;
    },
    applyBulletList() {
      this.closeMention();
      const el = this.$refs.input;
      if (!el) return;
      el.focus();
      try {
        document.execCommand('insertUnorderedList', false, null);
      } catch (_) {
        // Repli : préfixe markdown sur la sélection / ligne courante
        this.syncBodyFromEditor();
        const text = this.body || '';
        const caret = this.getCaretMarkdownOffset();
        const pos = caret == null ? text.length : caret;
        const lineStart = text.lastIndexOf('\n', Math.max(0, pos - 1)) + 1;
        let lineEnd = text.indexOf('\n', pos);
        if (lineEnd < 0) lineEnd = text.length;
        const line = text.slice(lineStart, lineEnd);
        if (/^[-*•]\s+/.test(line)) {
          this.replaceMarkdownRange(lineStart, lineEnd, line.replace(/^[-*•]\s+/, ''));
        } else {
          this.replaceMarkdownRange(lineStart, lineEnd, '- ' + line);
        }
        return;
      }
      this.syncBodyFromEditor();
      this.autoGrow();
      this.measureComposer();
    },
    insertSoftBreak() {
      // Nouvelle ligne + arrêt gras/italique/citation pour le texte qui suit
      if (this.getBlockquoteAtCaret()) {
        this.exitBlockquoteAtCaret();
      } else if (this.getListItemAtCaret()) {
        const li = this.getListItemAtCaret();
        const empty = !(li.textContent || '').replace(/[\s\u200B]/g, '');
        if (empty) {
          // Puce vide → sortir de la liste
          try { document.execCommand('insertUnorderedList', false, null); } catch (_) {}
        } else {
          try {
            if (!document.execCommand('insertParagraph')) {
              document.execCommand('insertHTML', false, '<li>\u200B</li>');
            }
          } catch (_) {
            this.insertTextAtCaret('\n- ');
          }
        }
      } else {
        try {
          if (!document.execCommand('insertLineBreak')) this.insertTextAtCaret('\n');
        } catch (_) {
          this.insertTextAtCaret('\n');
        }
      }

      try {
        if (document.queryCommandState('bold')) {
          document.execCommand('bold', false, null);
        }
        if (document.queryCommandState('italic')) {
          document.execCommand('italic', false, null);
        }
      } catch (_) {}

      this.syncBodyFromEditor();
      this.autoGrow();
      this.measureComposer();
    },
    onEditorBeforeInput(ev) {
      /* insertParagraph / insertLineBreak : clavier mobile « Envoyer »
         ou Entrée. On force une nouvelle ligne, jamais l’envoi. */
      const type = ev.inputType || '';
      const isBreak = type === 'insertParagraph'
        || type === 'insertLineBreak'
        || (type === 'insertText' && ev.data != null && /[\r\n]/.test(ev.data));
      if (!isBreak) return;
      if (this._isImeComposing(ev)) return;
      if (this.mentionOpen && this.mentionSuggestions.length) {
        ev.preventDefault();
        return;
      }
      ev.preventDefault();
      if (this._enterHandled) return;
      if (this._enterSendsMessage(ev)) {
        this.syncBodyFromEditor();
        this.send();
        return;
      }
      this.insertSoftBreak();
    },
    onBodyKeydown(ev) {
      if (this.mentionOpen && this.mentionSuggestions.length) {
        if (ev.key === 'ArrowDown') {
          ev.preventDefault();
          this.mentionIndex = (this.mentionIndex + 1) % this.mentionSuggestions.length;
          return;
        }
        if (ev.key === 'ArrowUp') {
          ev.preventDefault();
          this.mentionIndex = (this.mentionIndex - 1 + this.mentionSuggestions.length)
            % this.mentionSuggestions.length;
          return;
        }
        if (ev.key === 'Enter' || ev.key === 'Tab') {
          ev.preventDefault();
          this.pickMention(this.mentionSuggestions[this.mentionIndex]);
          return;
        }
        if (ev.key === 'Escape') {
          ev.preventDefault();
          this.closeMention();
          return;
        }
      }
      const isEnter = ev.key === 'Enter' || ev.code === 'Enter' || ev.code === 'NumpadEnter';
      if (isEnter) {
        if (this._isImeComposing(ev)) return;
        ev.preventDefault();
        this._enterHandled = true;
        queueMicrotask(() => { this._enterHandled = false; });
        if (this._enterSendsMessage(ev)) {
          this.syncBodyFromEditor();
          this.send();
          return;
        }
        this.insertSoftBreak();
        return;
      }
      if ((ev.key === 'b' || ev.key === 'B') && (ev.metaKey || ev.ctrlKey)) {
        ev.preventDefault();
        this.applyRichFormat('bold');
        return;
      }
      if ((ev.key === 'i' || ev.key === 'I') && (ev.metaKey || ev.ctrlKey)) {
        ev.preventDefault();
        this.applyRichFormat('italic');
      }
    },
    _normalizeIncoming(message) {
      return Object.assign({
        likes: 0, mine: null, hidden: false, reply_to: null,
        author_username: '', author_avatar_url: '', author_tint: '', edited_at: null,
        replies_count: 0, first_reply_id: null,
        pinned: false, pinned_at: null, pinned_by_name: '',
        thread_event_id: null,
      }, message);
    },
    findMessageById(id) {
      const nid = Number(id);
      let m = this.messages.find(x => Number(x.id) === nid);
      if (m) return m;
      return (this.archiveMessages || []).find(x => Number(x.id) === nid) || null;
    },
    toggleArchive() {
      if (!this.archiveEnabled) return;
      if (this.archiveOpen) this.closeArchive();
      else this.openArchive();
    },
    closeArchive() {
      this.archiveOpen = false;
      this.archiveError = '';
      this.$nextTick(() => {
        this.measureComposer();
        this.queueJumpBottomUpdate();
      });
    },
    bindArchiveEsc() {
      if (this._archiveEscHandler) return;
      this._archiveEscHandler = (ev) => {
        if (ev.key === 'Escape' && this.archiveOpen) {
          this.closeArchive();
        }
      };
      document.addEventListener('keydown', this._archiveEscHandler);
    },
    async openArchive(opts) {
      if (!this.archiveEnabled) return;
      opts = opts || {};
      this.archiveOpen = true;
      this.menuOpen = false;
      this.pinsOpen = false;
      this.showJumpBottom = false;
      await this.loadArchive({
        includeId: opts.includeId,
        reset: true,
      });
      if (!this.archiveOpen) return;
      const focus = opts.includeId;
      if (focus) {
        this.$nextTick(() => {
          const el = document.getElementById('chat-msg-' + focus);
          if (!el) return;
          el.scrollIntoView({ block: 'center', behavior: 'auto' });
          el.classList.add('chat-msg--flash');
          setTimeout(() => el.classList.remove('chat-msg--flash'), 1200);
        });
      } else {
        this.$nextTick(() => this.scrollBottom(true));
      }
    },
    _archiveUrl(params) {
      const base = this.apiArchiveUrl;
      if (!base) return '';
      const q = new URLSearchParams();
      if (this.initialLastReadAt) q.set('as_of', this.initialLastReadAt);
      else q.set('as_of', '');
      Object.keys(params || {}).forEach((k) => {
        if (params[k] != null && params[k] !== '') q.set(k, String(params[k]));
      });
      const qs = q.toString();
      return qs ? (base + (base.indexOf('?') >= 0 ? '&' : '?') + qs) : base;
    },
    async loadArchive(opts) {
      opts = opts || {};
      if (!this.apiArchiveUrl || this.archiveBusy) return;
      this.archiveBusy = true;
      this.archiveError = '';
      const params = {};
      if (opts.includeId) params.include = opts.includeId;
      if (opts.beforeId) params.before = opts.beforeId;
      try {
        const r = await fetch(this._archiveUrl(params), {
          credentials: 'same-origin',
          headers: { 'Accept': 'application/json' },
        });
        const data = await r.json();
        if (!data || !data.ok) {
          this.archiveError = (data && data.error) || 'Impossible de charger l’archive.';
          this.archiveBusy = false;
          return;
        }
        const incoming = (data.messages || []).map((m) => this._normalizeIncoming(m));
        if (opts.beforeId && !opts.reset) {
          const have = new Set(this.archiveMessages.map((m) => m.id));
          const older = incoming.filter((m) => !have.has(m.id));
          this.archiveMessages = older.concat(this.archiveMessages);
        } else {
          this.archiveMessages = incoming;
        }
        this.archiveHasMore = !!data.has_more;
        if (opts.includeId && data.found === false) {
          this.closeArchive();
        }
      } catch (e) {
        this.archiveError = 'Impossible de charger l’archive.';
      }
      this.archiveBusy = false;
    },
    async loadOlderArchive() {
      if (!this.archiveHasMore || this.archiveBusy) return;
      const el = this.$refs.thread;
      const prevH = el ? el.scrollHeight : 0;
      const prevTop = el ? el.scrollTop : 0;
      const oldest = this.archiveMessages[0];
      await this.loadArchive({ beforeId: oldest && oldest.id });
      this.$nextTick(() => {
        if (!el) return;
        el.scrollTop = prevTop + (el.scrollHeight - prevH);
      });
    },
    async scrollToMessage(id, opts) {
      if (!id) return;
      let el = document.getElementById('chat-msg-' + id);
      if (!el && this.archiveEnabled && !this.archiveOpen) {
        await this.openArchive({ includeId: id });
        return;
      }
      if (!el) return;
      const o = opts || {};
      el.scrollIntoView({
        block: o.block || 'center',
        behavior: o.behavior || 'smooth',
      });
      if (o.flash !== false) {
        el.classList.add('chat-msg--flash');
        setTimeout(() => el.classList.remove('chat-msg--flash'), 1200);
      }
      // Après un saut vers une citation, le FAB « bas » aide à revenir
      this.$nextTick(() => this.queueJumpBottomUpdate());
      setTimeout(() => this.updateJumpBottom(), 400);
    },
    scrollTargetMessageId() {
      try {
        const params = new URLSearchParams(window.location.search);
        const msg = parseInt(params.get('msg'), 10);
        if (msg > 0) return msg;
      } catch (_) {
        /* ignore */
      }
      return null;
    },
    repliesLabel(msg) {
      const n = (msg && msg.replies_count) || 0;
      if (n <= 1) return 'Voir la réponse ↓';
      return n + ' réponses ↓';
    },
    // Cible : 1re réponse non lue parmi les messages chargés ; sinon first_reply_id.
    replyJumpTargetId(msg) {
      if (!msg) return null;
      const parentId = msg.id;
      const raw = this.initialLastReadAt;
      const lastReadMs = raw ? Date.parse(raw) : null;
      const unreadMs = raw && !lastReadMs ? null : (Number.isFinite(lastReadMs) ? lastReadMs : null);
      const list = this.threadList || [];
      for (let i = 0; i < list.length; i++) {
        const m = list[i];
        if (!m || m.deleted || !m.reply_to || m.reply_to.id !== parentId) continue;
        if (this.isMessageUnread(m, unreadMs)) return m.id;
      }
      if (msg.first_reply_id) return msg.first_reply_id;
      for (let i = 0; i < list.length; i++) {
        const m = list[i];
        if (m && !m.deleted && m.reply_to && m.reply_to.id === parentId) return m.id;
      }
      return null;
    },
    scrollToReply(msg) {
      const id = this.replyJumpTargetId(msg);
      if (id) this.scrollToMessage(id);
    },
    noteReplyOnParent(message) {
      if (!message || !message.reply_to || !message.reply_to.id) return;
      const parent = this.messages.find(m => m.id === message.reply_to.id);
      if (!parent) return;
      parent.replies_count = (parent.replies_count || 0) + 1;
      if (!parent.first_reply_id) parent.first_reply_id = message.id;
    },
    ingestMessage(message) {
      if (!message || !message.id) return false;
      if (this.threadsMode) return false;
      if (this.activeThreadEventId != null) {
        const tid = message.thread_event_id;
        if (tid == null || Number(tid) !== Number(this.activeThreadEventId)) {
          return false;
        }
      }
      if (this.messages.find(m => m.id === message.id)) return false;
      const item = this._normalizeIncoming(message);
      this._rememberAuthorTint(item);
      this.messages.push(item);
      this.noteReplyOnParent(message);
      return true;
    },
    isNearBottom(threshold) {
      const el = this.$refs.thread;
      if (!el || this.embedded) return true;
      const t = threshold == null ? 120 : threshold;
      return el.scrollHeight - el.scrollTop - el.clientHeight < t;
    },
    /**
     * True si le dernier message est entièrement sous le viewport du fil
     * (l’utilisateur a remonté vers d’anciens messages).
     * False s’il est déjà « dessus », même sans en voir la fin (message long).
     */
    isLastMessageBelowView() {
      const list = this.messages;
      if (!list || !list.length) return false;
      const last = list[list.length - 1];
      if (!last || !last.id) return false;
      const thread = this.$refs.thread;
      const el = document.getElementById('chat-msg-' + last.id);
      if (!thread || !el) return false;
      const tRect = thread.getBoundingClientRect();
      const mRect = el.getBoundingClientRect();
      return mRect.top >= tRect.bottom - 1;
    },
    updateJumpBottom() {
      if (this.embedded) {
        this.showJumpBottom = false;
        return;
      }
      // FAB seulement après avoir quitté le dernier message — pas pendant sa lecture.
      this.showJumpBottom = this.isLastMessageBelowView();
    },
    queueJumpBottomUpdate() {
      if (this.embedded) return;
      if (this._jumpRaf) return;
      this._jumpRaf = requestAnimationFrame(() => {
        this._jumpRaf = null;
        this.updateJumpBottom();
      });
    },
    bindThreadScroll() {
      if (this.embedded) return;
      const el = this.$refs.thread;
      if (!el || this._scrollHandler) return;
      this._scrollHandler = () => this.queueJumpBottomUpdate();
      el.addEventListener('scroll', this._scrollHandler, { passive: true });
    },
    jumpToBottom() {
      this.scrollBottom(true, true);
      this.showJumpBottom = false;
    },
    isMessageUnread(msg, lastReadMs) {
      if (!msg || msg.deleted) return false;
      if (Number(msg.author_id) === Number(this.currentUserId)) return false;
      if (lastReadMs == null) return true;
      if (msg.edited_at) {
        const t = Date.parse(msg.edited_at);
        return !!t && t > lastReadMs;
      }
      const t = Date.parse(msg.created_at);
      return !!t && t > lastReadMs;
    },
    ownLastReadMs() {
      const uid = Number(this.currentUserId);
      const own = (this.readCursors || []).find(function (c) {
        return c && Number(c.user_id) === uid;
      });
      if (own && own.last_read_at) {
        const t = Date.parse(own.last_read_at);
        if (t) return t;
      }
      if (this.initialLastReadAt) {
        const t = Date.parse(this.initialLastReadAt);
        if (t) return t;
      }
      return null;
    },
    isEditedUnread(msg) {
      if (!msg || !msg.edited_at || msg.deleted) return false;
      if (Number(msg.author_id) === Number(this.currentUserId)) return false;
      return this.isMessageUnread(msg, this.ownLastReadMs());
    },
    flashMessage(msgId) {
      if (!msgId) return;
      this.$nextTick(() => {
        const el = document.getElementById('chat-msg-' + msgId);
        if (!el) return;
        el.classList.add('chat-msg--flash');
        setTimeout(() => el.classList.remove('chat-msg--flash'), 1200);
      });
    },
    findFirstUnreadId() {
      const raw = this.initialLastReadAt;
      const lastReadMs = raw ? Date.parse(raw) : null;
      if (raw && !lastReadMs) return null;
      for (let i = 0; i < this.messages.length; i++) {
        if (this.isMessageUnread(this.messages[i], Number.isFinite(lastReadMs) ? lastReadMs : null)) {
          return this.messages[i].id;
        }
      }
      return null;
    },
    isLiveUnread(msg) {
      return this.isMessageUnread(msg, this.ownLastReadMs());
    },
    showUnreadDividerBefore(msg) {
      if (!msg || msg.deleted || msg.hidden) return false;
      const raw = this.initialLastReadAt;
      const lastReadMs = raw ? Date.parse(raw) : null;
      if (raw && !lastReadMs) return false;
      const unreadMs = Number.isFinite(lastReadMs) ? lastReadMs : null;
      const list = this.threadList || this.messages || [];
      for (let i = 0; i < list.length; i++) {
        const m = list[i];
        if (!m || m.deleted || m.hidden) continue;
        if (!this.isMessageUnread(m, unreadMs)) continue;
        return Number(m.id) === Number(msg.id);
      }
      return false;
    },
    // Message plus haut que le fil → coller le début en haut ; sinon optionnellement le bas.
    scrollOpenToMessage(id, opts) {
      const o = opts || {};
      this.measureComposer();
      const thread = this.$refs.thread;
      const el = id ? document.getElementById('chat-msg-' + id) : null;
      if (!thread || !el) {
        if (o.fallbackBottom) this.scrollBottom(true);
        return;
      }
      const tall = el.offsetHeight > thread.clientHeight * 0.85;
      if (tall || !o.fallbackBottom) {
        this.scrollToMessage(id, {
          block: 'start',
          behavior: 'auto',
          flash: o.flash === true,
        });
        return;
      }
      this.scrollBottom(true);
    },
    async scrollToInitialPosition() {
      const targetMsg = this.scrollTargetMessageId();
      if (targetMsg) {
        const live = this.messages.some(function (m) {
          return Number(m.id) === Number(targetMsg);
        });
        if (!live && this.archiveEnabled) {
          if (this.archiveOpen) return;
          await this.openArchive({ includeId: targetMsg });
          return;
        }
        this.scrollOpenToMessage(targetMsg, { fallbackBottom: false, flash: true });
        return;
      }
      const id = this.findFirstUnreadId();
      if (id) {
        this.scrollOpenToMessage(id, { fallbackBottom: false, flash: true });
        return;
      }
      // Tous lus → dernier message (début s’il est long, sinon bas du fil).
      const last = this.messages.length
        ? this.messages[this.messages.length - 1]
        : null;
      if (last && last.id) {
        this.scrollOpenToMessage(last.id, { fallbackBottom: true, flash: false });
        return;
      }
      this.measureComposer();
      this.scrollBottom(true);
    },
    _canHoverZoom() {
      return this._isDesktopKeyboard();
    },
    showAttZoom(ev, att) {
      if (!this._canHoverZoom() || !att || !att.url) return;
      this.attZoom = { url: att.url, name: att.name || '' };
      this.moveAttZoom(ev);
    },
    moveAttZoom(ev) {
      if (!this.attZoom || !ev) return;
      const pad = 16;
      const maxW = Math.min(520, window.innerWidth - pad * 2);
      const maxH = Math.min(520, window.innerHeight - pad * 2);
      let left = (ev.clientX || 0) + 18;
      let top = (ev.clientY || 0) + 18;
      if (left + maxW > window.innerWidth - pad) {
        left = Math.max(pad, (ev.clientX || 0) - maxW - 18);
      }
      if (top + maxH > window.innerHeight - pad) {
        top = Math.max(pad, window.innerHeight - maxH - pad);
      }
      this.attZoomStyle = 'left:' + left + 'px;top:' + top + 'px;--zoom-max-w:' + maxW
        + 'px;--zoom-max-h:' + maxH + 'px';
    },
    hideAttZoom() {
      this.attZoom = null;
      this.attZoomStyle = '';
    },
    _isIOSLike() {
      const ua = navigator.userAgent || '';
      if (/iPad|iPhone|iPod/.test(ua)) return true;
      return navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1;
    },
    openPdfViewer(att) {
      if (!att || !att.url) return;
      this.hideAttZoom();
      this.pdfShareError = '';
      this.pdfShareBusy = false;
      const url = att.url;
      const sep = url.indexOf('?') >= 0 ? '&' : '?';
      this.pdfViewer = {
        name: att.name || 'Document.pdf',
        downloadUrl: url,
        previewUrl: url + sep + 'inline=1',
        // iframe PDF souvent vide / sans chrome de sortie sur iOS.
        canPreview: !this._isIOSLike(),
      };
    },
    closePdfViewer() {
      this.pdfViewer = null;
      this.pdfShareBusy = false;
      this.pdfShareError = '';
    },
    async sharePdf() {
      if (!this.pdfViewer || this.pdfShareBusy) return;
      this.pdfShareBusy = true;
      this.pdfShareError = '';
      const name = this.pdfViewer.name || 'Document.pdf';
      const url = this.pdfViewer.downloadUrl;
      try {
        const res = await fetch(url, { credentials: 'same-origin' });
        if (!res.ok) throw new Error('fetch');
        const blob = await res.blob();
        const file = new File(
          [blob],
          name,
          { type: 'application/pdf' }
        );
        if (navigator.canShare && navigator.canShare({ files: [file] })) {
          await navigator.share({ files: [file], title: name });
          this.pdfShareBusy = false;
          return;
        }
        if (typeof navigator.share === 'function') {
          await navigator.share({ title: name, url: window.location.href });
          this.pdfShareBusy = false;
          return;
        }
        // Pas de Web Share : déclencher le téléchargement (feuille native).
        const a = document.createElement('a');
        a.href = url;
        a.setAttribute('download', name);
        a.rel = 'noopener';
        document.body.appendChild(a);
        a.click();
        a.remove();
      } catch (err) {
        if (err && err.name === 'AbortError') {
          this.pdfShareBusy = false;
          return;
        }
        this.pdfShareError = 'Partage impossible — utilisez Télécharger.';
      }
      this.pdfShareBusy = false;
    },
    _dragHasFiles(ev) {
      const types = ev && ev.dataTransfer && ev.dataTransfer.types;
      if (!types) return false;
      return Array.from(types).indexOf('Files') !== -1;
    },
    onComposerDragEnter(ev) {
      if (!this._dragHasFiles(ev)) return;
      this._dragDepth = (this._dragDepth || 0) + 1;
      this.dragOver = true;
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy';
    },
    onComposerDragOver(ev) {
      if (!this._dragHasFiles(ev)) return;
      this.dragOver = true;
      if (ev.dataTransfer) ev.dataTransfer.dropEffect = 'copy';
    },
    onComposerDragLeave(ev) {
      if (!this._dragHasFiles(ev)) return;
      this._dragDepth = Math.max(0, (this._dragDepth || 0) - 1);
      if (this._dragDepth === 0) this.dragOver = false;
    },
    onComposerDrop(ev) {
      this._dragDepth = 0;
      this.dragOver = false;
      const files = ev.dataTransfer && ev.dataTransfer.files;
      if (!files || !files.length) return;
      this.addPendingFiles(Array.from(files));
    },
    _acceptedExtensions() {
      const input = this.$refs.files;
      const raw = (input && input.getAttribute('accept')) || '';
      return raw.split(',').map(function (s) {
        return s.trim().toLowerCase();
      }).filter(Boolean);
    },
    _fileIsAccepted(file) {
      if (!file) return false;
      const name = String(file.name || '').toLowerCase();
      const dot = name.lastIndexOf('.');
      const ext = dot >= 0 ? name.slice(dot) : '';
      const accepted = this._acceptedExtensions();
      if (!accepted.length) return true;
      if (ext && accepted.indexOf(ext) !== -1) return true;
      const type = String(file.type || '').toLowerCase();
      if (type && accepted.indexOf(type) !== -1) return true;
      return false;
    },
    addPendingFiles(fileList) {
      const list = Array.from(fileList || []).filter((f) => this._fileIsAccepted(f));
      if (!list.length) return;
      this.composerToolsOpen = true;
      const maxCount = 20;
      const maxBytes = this.attachmentMaxBytes || (20 * 1024 * 1024);
      const keptExisting = (this.editingId && this.editingAttachments)
        ? this.editingAttachments.length
        : 0;
      const existing = new Set(
        (this.pendingFiles || []).map((p) => p.name + '|' + p.size + '|' + (p.file && p.file.lastModified))
      );
      const added = [];
      let hitCap = false;
      let tooBig = false;
      list.forEach((file, i) => {
        const sig = file.name + '|' + file.size + '|' + file.lastModified;
        if (existing.has(sig)) return;
        if (file.size > maxBytes) {
          tooBig = true;
          return;
        }
        if (keptExisting + (this.pendingFiles || []).length + added.length >= maxCount) {
          hitCap = true;
          return;
        }
        existing.add(sig);
        const isImage = this._isImageFile(file);
        added.push({
          key: sig + '-' + Date.now() + '-' + i,
          name: file.name,
          size: file.size,
          file,
          isImage,
          preview: isImage ? URL.createObjectURL(file) : '',
        });
      });
      if (added.length) {
        this.pendingFiles = (this.pendingFiles || []).concat(added);
      }
      if (tooBig) {
        const mo = Math.max(1, Math.round(maxBytes / (1024 * 1024)));
        window.alert('Fichier trop lourd (maximum ' + mo + ' Mo).');
      }
      if (hitCap) {
        window.alert('Maximum ' + maxCount + ' pièces jointes par message.');
      }
      this._syncFilesInput();
      this.$nextTick(() => this.measureComposer());
    },
    _newPollOption(partial) {
      this._pollOptSeq += 1;
      return Object.assign({
        _id: 'po-' + this._pollOptSeq,
        label: '',
        starts_at: '',
      }, partial || {});
    },
    openPollComposer() {
      this.closeMention();
      this.pollError = '';
      this.pollBusy = false;
      this.pollTitle = '';
      this.pollDescription = '';
      this.pollKind = 'text';
      this.pollAudience = 'room';
      this.pollDeadline = '';
      this.pollOptions = [
        this._newPollOption(),
        this._newPollOption(),
      ];
      this.pollOpen = true;
      this.composerToolsOpen = true;
    },
    closePollComposer() {
      if (this.pollBusy) return;
      this.pollOpen = false;
      this.pollError = '';
    },
    setPollKind(kind) {
      if (kind !== 'dates' && kind !== 'text') return;
      this.pollKind = kind;
      this.pollOptions = this.pollOptions.map((o) => this._newPollOption({
        label: o.label || '',
        starts_at: kind === 'dates' ? (o.starts_at || '') : '',
      }));
      while (this.pollOptions.length < 2) {
        this.pollOptions.push(this._newPollOption());
      }
    },
    addPollOption() {
      if (this.pollOptions.length >= 12) return;
      this.pollOptions.push(this._newPollOption());
    },
    removePollOption(index) {
      if (this.pollOptions.length <= 2) return;
      this.pollOptions.splice(index, 1);
    },
    async submitPoll() {
      if (this.pollBusy) return;
      const title = (this.pollTitle || '').trim();
      if (!title) {
        this.pollError = 'Indiquez une question.';
        return;
      }
      if (!this.apiPollUrl) {
        this.pollError = 'Sondage indisponible.';
        return;
      }
      let options;
      if (this.pollKind === 'text') {
        options = this.pollOptions
          .map((o) => ({ label: (o.label || '').trim() }))
          .filter((o) => o.label);
      } else {
        options = this.pollOptions
          .map((o) => ({
            starts_at: (o.starts_at || '').trim(),
            label: (o.label || '').trim(),
          }))
          .filter((o) => o.starts_at);
      }
      if (options.length < 1) {
        this.pollError = this.pollKind === 'text'
          ? 'Ajoutez au moins une option texte.'
          : 'Ajoutez au moins une date.';
        return;
      }
      this.pollBusy = true;
      this.pollError = '';
      const fd = new FormData();
      fd.append('title', title);
      fd.append('description', (this.pollDescription || '').trim());
      fd.append('option_kind', this.pollKind);
      fd.append('audience', this.pollAudience === 'all' ? 'all' : 'room');
      if (this.pollDeadline) fd.append('deadline', this.pollDeadline);
      fd.append('options', JSON.stringify(options));
      if (this.activeThreadEventId) {
        fd.append('thread_event_id', String(this.activeThreadEventId));
      }
      try {
        const res = await fetch(this.apiPollUrl, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
          credentials: 'same-origin',
        });
        const data = await res.json().catch(() => ({}));
        if (res.status === 409) {
          // Double envoi : le serveur a déjà créé le sondage.
          this.pollOpen = false;
          this.loadRoomPolls();
          return;
        }
        if (!res.ok || !data.ok) {
          this.pollError = (data && data.error) || 'Impossible de lancer le sondage.';
          return;
        }
        if (data.message) {
          this.ingestMessage(data.message);
          this.$nextTick(() => this.scrollToBottom(true));
        }
        this.pollBusy = false;
        this.pollOpen = false;
        this.loadRoomPolls();
      } catch (e) {
        this.pollError = 'Erreur réseau — réessayez.';
      } finally {
        this.pollBusy = false;
      }
    },
    activeRoomPoll() {
      if (!this.roomPolls.length) return null;
      return this.roomPolls.find((poll) => poll.id === this.pollSummaryId) || this.roomPolls[0];
    },
    pollSummaryLead(poll) {
      if (!poll) return '';
      const n = Number(poll.answered) || 0;
      const total = Number(poll.audience_count) || 0;
      const who = poll.audience === 'all'
        ? 'musiciens de l’orchestre'
        : 'membres du salon / invités';
      if (!n) {
        return total
          ? ('Aucune réponse complète pour l’instant · ' + total + ' ' + who + '.')
          : 'Aucune réponse pour l’instant.';
      }
      const verb = n > 1
        ? n + ' personnes ont répondu à toutes les options'
        : '1 personne a répondu à toutes les options';
      return total ? (verb + ' sur ' + total + ' ' + who + '.') : (verb + '.');
    },
    pollBarWidth(opt, key) {
      const total = Number(opt && opt.total) || 0;
      if (!total) return 0;
      const count = Number(opt.counts && opt.counts[key]) || 0;
      return (count / total) * 100;
    },
    pollNameList(people) {
      if (!people || !people.length) return 'Personne';
      const selfId = this.currentUserId;
      return people.map((person) => (
        person.id === selfId ? person.name + ' (vous)' : person.name
      )).join(', ');
    },
    pollPeopleLine(people, more) {
      const line = this.pollNameList(people);
      const extra = Number(more) || 0;
      if (!extra) return line === 'Personne' ? '' : line;
      if (line === 'Personne') return '+' + extra;
      return line + ' · +' + extra;
    },
    openPollSummary() {
      if (!this.roomPolls.length) return;
      const current = this.roomPolls.some((poll) => poll.id === this.pollSummaryId);
      if (!current) this.pollSummaryId = this.roomPolls[0].id;
      this.pollSummaryEditing = false;
      this.pollSummaryError = '';
      this.pollSummaryOpen = true;
      this.loadRoomPolls();
      this.startPollSummaryRefresh();
    },
    closePollSummary() {
      if (this.pollSummaryBusy) return;
      this.pollSummaryOpen = false;
      this.pollSummaryEditing = false;
      this.pollSummaryError = '';
      this.stopPollSummaryRefresh();
    },
    selectPollSummary(id) {
      this.pollSummaryId = id;
      this.pollSummaryEditing = false;
      this.pollSummaryError = '';
    },
    startPollSummaryRefresh() {
      this.stopPollSummaryRefresh();
      this._pollSummaryTimer = setInterval(() => {
        if (!this.pollSummaryOpen || this.pollSummaryEditing || this._dead) return;
        this.loadRoomPolls();
      }, 15000);
    },
    stopPollSummaryRefresh() {
      if (this._pollSummaryTimer) {
        clearInterval(this._pollSummaryTimer);
        this._pollSummaryTimer = null;
      }
    },
    async loadRoomPolls() {
      if (!this.apiPollsUrl || this._dead) return;
      try {
        const res = await fetch(this.apiPollsUrl, {
          headers: { Accept: 'application/json' },
          credentials: 'same-origin',
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok || !Array.isArray(data.polls)) return;
        this.roomPolls = data.polls;
        if (this.pollSummaryId && !this.roomPolls.some((poll) => poll.id === this.pollSummaryId)) {
          this.pollSummaryId = this.roomPolls.length ? this.roomPolls[0].id : null;
          this.pollSummaryEditing = false;
        }
        if (!this.roomPolls.length) {
          this.pollSummaryOpen = false;
          this.stopPollSummaryRefresh();
        }
      } catch (e) { /* garder la synthèse déjà affichée */ }
    },
    _replaceRoomPoll(poll) {
      const idx = this.roomPolls.findIndex((item) => item.id === poll.id);
      if (idx === -1) this.roomPolls.push(poll);
      else this.roomPolls.splice(idx, 1, poll);
      this.pollSummaryId = poll.id;
    },
    startPollSummaryEdit() {
      const poll = this.activeRoomPoll();
      if (!poll || !poll.can_edit) return;
      this._pollEditSeq += 1;
      this.pollSummaryError = '';
      this.pollEdit = {
        title: poll.title || '',
        description: poll.description || '',
        audience: poll.audience === 'all' ? 'all' : 'room',
        deadline: poll.deadline || '',
        kind: poll.option_kind === 'dates' ? 'dates' : 'text',
        options: (poll.options || []).map((opt) => ({
          _id: 'pe-' + opt.id,
          id: opt.id,
          label: opt.label || '',
          starts_at: opt.starts_local || '',
          ends_at: opt.ends_local || '',
          votes: Number(opt.total) || 0,
        })),
      };
      if (!this.pollEdit.options.length) this.addPollEditOption();
      this.pollSummaryEditing = true;
    },
    cancelPollSummaryEdit() {
      if (this.pollSummaryBusy) return;
      this.pollSummaryEditing = false;
      this.pollSummaryError = '';
    },
    addPollEditOption() {
      if (!this.pollEdit.options || this.pollEdit.options.length >= 12) return;
      this._pollEditSeq += 1;
      this.pollEdit.options.push({
        _id: 'pe-new-' + this._pollEditSeq,
        id: null,
        label: '',
        starts_at: '',
        ends_at: '',
        votes: 0,
      });
    },
    removePollEditOption(index) {
      const opt = this.pollEdit.options[index];
      if (!opt || this.pollEdit.options.length <= 1) return;
      if (opt.votes > 0) {
        const ok = window.confirm(
          'Retirer cette option efface aussi les ' + opt.votes + ' réponse' + (opt.votes > 1 ? 's' : '') + ' déjà donnée' + (opt.votes > 1 ? 's' : '') + '.'
        );
        if (!ok) return;
      }
      this.pollEdit.options.splice(index, 1);
    },
    async savePollSummary() {
      const poll = this.activeRoomPoll();
      if (!poll || this.pollSummaryBusy || !this.apiPollsUrl) return;
      const title = (this.pollEdit.title || '').trim();
      if (!title) {
        this.pollSummaryError = 'Indiquez une question.';
        return;
      }
      const kind = this.pollEdit.kind;
      const options = [];
      for (const opt of this.pollEdit.options) {
        const label = (opt.label || '').trim();
        if (kind === 'dates') {
          if (!opt.starts_at) {
            this.pollSummaryError = 'Chaque option doit avoir une date et une heure.';
            return;
          }
          options.push({
            id: opt.id || undefined,
            label: label,
            starts_at: opt.starts_at,
            ends_at: opt.ends_at || '',
          });
        } else {
          if (!label) {
            this.pollSummaryError = 'Chaque option doit avoir un libellé.';
            return;
          }
          options.push({ id: opt.id || undefined, label: label });
        }
      }
      if (!options.length) {
        this.pollSummaryError = kind === 'dates'
          ? 'Ajoutez au moins une date.'
          : 'Ajoutez au moins une option.';
        return;
      }
      this.pollSummaryBusy = true;
      this.pollSummaryError = '';
      try {
        const res = await fetch(this.apiPollsUrl + poll.id + '/', {
          method: 'POST',
          headers: {
            'X-CSRFToken': this.csrfToken,
            'Content-Type': 'application/json',
          },
          credentials: 'same-origin',
          body: JSON.stringify({
            title: title,
            description: (this.pollEdit.description || '').trim(),
            audience: this.pollEdit.audience === 'all' ? 'all' : 'room',
            deadline: this.pollEdit.deadline || '',
            options: options,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          this.pollSummaryError = (data && data.error) || 'Impossible d’enregistrer.';
          return;
        }
        if (data.poll) this._replaceRoomPoll(data.poll);
        this.pollSummaryEditing = false;
      } catch (e) {
        this.pollSummaryError = 'Erreur réseau — réessayez.';
      } finally {
        this.pollSummaryBusy = false;
      }
    },
    async closeRoomPoll() {
      const poll = this.activeRoomPoll();
      if (!poll || this.pollSummaryBusy || !this.apiPollsUrl) return;
      const ok = window.confirm(
        'Clôturer (archiver) ce sondage ? La synthèse disparaît du salon pour tout le monde.'
      );
      if (!ok) return;
      this.pollSummaryBusy = true;
      this.pollSummaryAction = 'close';
      this.pollSummaryError = '';
      try {
        const res = await fetch(this.apiPollsUrl + poll.id + '/close/', {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          credentials: 'same-origin',
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          this.pollSummaryError = (data && data.error) || 'Impossible de clôturer.';
          return;
        }
        this.roomPolls = this.roomPolls.filter((item) => item.id !== poll.id);
        this.pollSummaryId = this.roomPolls.length ? this.roomPolls[0].id : null;
        this.pollSummaryEditing = false;
        if (!this.roomPolls.length) {
          this.pollSummaryOpen = false;
          this.stopPollSummaryRefresh();
        }
      } catch (e) {
        this.pollSummaryError = 'Erreur réseau — réessayez.';
      } finally {
        this.pollSummaryBusy = false;
        this.pollSummaryAction = '';
      }
    },
    async remindRoomPoll() {
      const poll = this.activeRoomPoll();
      if (!poll || this.pollSummaryBusy || !this.apiPollsUrl) return;
      const pending = Number(poll.pending_total) || 0;
      if (!pending) {
        window.alert('Tout le monde a déjà répondu — aucune relance à envoyer.');
        return;
      }
      const ok = window.confirm(
        'Envoyer une relance aux ' + pending + ' personne' + (pending > 1 ? 's' : '') + ' qui n’ont pas encore répondu ?'
      );
      if (!ok) return;
      this.pollSummaryBusy = true;
      this.pollSummaryAction = 'remind';
      this.pollSummaryError = '';
      try {
        const res = await fetch(this.apiPollsUrl + poll.id + '/remind/', {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          credentials: 'same-origin',
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          this.pollSummaryError = (data && data.error) || 'Impossible d’envoyer la relance.';
          return;
        }
        const sent = Number(data.sent) || 0;
        this.pollSummaryError = '';
        window.alert(
          sent
            ? 'Relance envoyée à ' + sent + ' personne' + (sent > 1 ? 's' : '') + '.'
            : 'Tout le monde a déjà répondu — aucune relance envoyée.'
        );
        await this.loadRoomPolls();
      } catch (e) {
        this.pollSummaryError = 'Erreur réseau — réessayez.';
      } finally {
        this.pollSummaryBusy = false;
        this.pollSummaryAction = '';
      }
    },
    async deleteRoomPoll() {
      const poll = this.activeRoomPoll();
      if (!poll || this.pollSummaryBusy || !this.apiPollsUrl) return;
      const ok = window.confirm(
        'Supprimer définitivement ce sondage ? Les réponses seront perdues et la synthèse disparaît du salon.'
      );
      if (!ok) return;
      this.pollSummaryBusy = true;
      this.pollSummaryAction = 'delete';
      this.pollSummaryError = '';
      try {
        const res = await fetch(this.apiPollsUrl + poll.id + '/delete/', {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          credentials: 'same-origin',
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
          this.pollSummaryError = (data && data.error) || 'Impossible de supprimer.';
          return;
        }
        this.roomPolls = this.roomPolls.filter((item) => item.id !== poll.id);
        this.pollSummaryId = this.roomPolls.length ? this.roomPolls[0].id : null;
        this.pollSummaryEditing = false;
        if (!this.roomPolls.length) {
          this.pollSummaryOpen = false;
          this.stopPollSummaryRefresh();
        }
      } catch (e) {
        this.pollSummaryError = 'Erreur réseau — réessayez.';
      } finally {
        this.pollSummaryBusy = false;
        this.pollSummaryAction = '';
      }
    },
    insertEmoji(em) {
      const el = this.$refs.input;
      this.emojiOpen = false;
      if (!el || !em) return;
      el.focus();
      this.insertTextAtCaret(em);
      this.autoGrow();
      this.measureComposer();
    },
    init() {
      this.refreshSetlistTip();
      this.loadMembers();
      this.loadRoomPolls();
      this.bindArchiveEsc();
      this.$nextTick(() => {
        this.bindThreadScroll();
        this._stickToBottom = false;
        this.autoGrow();
        this.measureComposer();
        this._stickToBottom = null;
        this.scrollToInitialPosition();
        this.updateJumpBottom();
        this.bindReadObserver();
        this.bindReplySwipe();
        // Images / intro morceau / padding composer : repasser après paint
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            this.measureComposer();
            this.scrollToInitialPosition();
            this.updateJumpBottom();
            this.observeThreadMessages();
          });
        });
        // Audio / thumbs YouTube peuvent agrandir le fil après coup
        if (this._openScrollTimer) clearTimeout(this._openScrollTimer);
        this._openScrollTimer = setTimeout(() => {
          this._openScrollTimer = null;
          if (this._dead) return;
          this.measureComposer();
          this.scrollToInitialPosition();
          this.updateJumpBottom();
          this.observeThreadMessages();
        }, 280);
      });
      this.connect();
      this.bindVisibility();
      if (!this.embedded) {
        this._pinVisualViewport();
        this.bindViewport();
        window.addEventListener('resize', () => {
          this._pinVisualViewport();
          this.measureComposer();
          this.updateJumpBottom();
        });
      }
    },
    destroy() {
      this._dead = true;
      this.stopPollSummaryRefresh();
      this.unbindReadObserver();
      this.unbindReplySwipe();
      if (this._openScrollTimer) {
        clearTimeout(this._openScrollTimer);
        this._openScrollTimer = null;
      }
      if (this._wsReconnectTimer) {
        clearTimeout(this._wsReconnectTimer);
        this._wsReconnectTimer = null;
      }
      if (this._visHandler) {
        document.removeEventListener('visibilitychange', this._visHandler);
        this._visHandler = null;
      }
      if (this._archiveEscHandler) {
        document.removeEventListener('keydown', this._archiveEscHandler);
        this._archiveEscHandler = null;
      }
      if (this._vvHandler && window.visualViewport) {
        window.visualViewport.removeEventListener('resize', this._vvHandler);
        window.visualViewport.removeEventListener('scroll', this._vvHandler);
        this._vvHandler = null;
      }
      if (this._winResize) {
        window.removeEventListener('resize', this._winResize);
        this._winResize = null;
      }
      this.keyboardOpen = false;
      this.keyboardInset = 0;
      this._syncKeyboardClass();
      try {
        document.documentElement.style.removeProperty('--chat-vv-top');
        document.documentElement.style.removeProperty('--chat-vv-h');
      } catch (_) {}
      if (this.ws) {
        try {
          this.ws.onclose = null;
          this.ws.onerror = null;
          this.ws.onmessage = null;
          this.ws.close();
        } catch (_) {}
        this.ws = null;
      }
    },
    setlistTipStorageKey() {
      return this.roomId ? ('joy.chat.setlistTip.' + this.roomId) : null;
    },
    refreshSetlistTip() {
      if (!this.isRehearsalRoom || !this.roomId || this.threadsMode) {
        this.setlistTipVisible = false;
        return;
      }
      const key = this.setlistTipStorageKey();
      let until = 0;
      try {
        until = parseInt(localStorage.getItem(key) || '0', 10) || 0;
      } catch (e) {
        until = 0;
      }
      this.setlistTipVisible = Date.now() >= until;
    },
    dismissSetlistTip() {
      const key = this.setlistTipStorageKey();
      if (!key) {
        this.setlistTipVisible = false;
        return;
      }
      const until = Date.now() + 21 * 24 * 60 * 60 * 1000;
      try {
        localStorage.setItem(key, String(until));
      } catch (e) { /* ignore quota / private mode */ }
      this.setlistTipVisible = false;
    },
    bindVisibility() {
      this._visHandler = () => {
        if (document.visibilityState === 'hidden') {
          this.clearAllReadDwells();
        } else {
          this.recheckVisibleMessages();
        }
      };
      document.addEventListener('visibilitychange', this._visHandler);
    },
    bindViewport() {
      if (!this.embedded && window.visualViewport) {
        /* resize = clavier : on peut recoller le bas si on y était.
           scroll = le viewport visuel bouge : on suit, sans arracher le fil. */
        this._vvHandler = (ev) => {
          const stick = !ev || ev.type !== 'scroll';
          this.adaptToKeyboard({ stick: stick });
        };
        window.visualViewport.addEventListener('resize', this._vvHandler);
        window.visualViewport.addEventListener('scroll', this._vvHandler);
      }
      if (!this.embedded) {
        this._winResize = () => this.autoGrow();
        window.addEventListener('resize', this._winResize);
      }
    },
    _pinVisualViewport() {
      if (this.embedded) return;
      const vv = window.visualViewport;
      const top = vv ? Math.max(0, Math.round(vv.offsetTop || 0)) : 0;
      const h = vv && vv.height ? Math.round(vv.height) : window.innerHeight;
      document.documentElement.style.setProperty('--chat-vv-top', top + 'px');
      document.documentElement.style.setProperty('--chat-vv-h', h + 'px');
    },
    _keyboardInset() {
      const vv = window.visualViewport;
      if (!vv) return 0;
      return Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
    },
    _editorFocused() {
      const el = this.$refs.input;
      const active = document.activeElement;
      return !!(el && active && (el === active || el.contains(active)));
    },
    _shouldPrioritizeComposer() {
      if (this.embedded) return false;
      if (this._keyboardInset() > 120) return true;
      return !!(!this._isWideComposer() && this._editorFocused());
    },
    _syncKeyboardClass() {
      const on = !this.embedded && this.keyboardOpen;
      try {
        document.documentElement.classList.toggle('chat-kb-open', on);
        document.body.classList.toggle('chat-kb-open', on);
      } catch (_) {}
      if (this.$el && this.$el.classList) {
        this.$el.classList.toggle('chat-kb-open', on);
      }
    },
    adaptToKeyboard(opts) {
      if (this.embedded) return;
      const stick = !opts || opts.stick !== false;
      this._stickToBottom = !!(
        stick && !this._replyContextId && this.isNearBottom(160)
      );
      const inset = this._keyboardInset();
      this.keyboardInset = inset;
      this._pinVisualViewport();
      const composer = this.$refs.composer;
      if (composer && composer.style.bottom) composer.style.bottom = '';
      const room = this.$el;
      if (room) room.style.setProperty('--keyboard-inset', '0px');
      const next = this._shouldPrioritizeComposer();
      const changed = next !== this.keyboardOpen;
      this.keyboardOpen = next;
      this._syncKeyboardClass();
      const grow = () => {
        this.autoGrow();
        this._stickToBottom = null;
      };
      if (changed) this.$nextTick(grow);
      else grow();
    },
    measureComposer() {
      if (this.embedded) return;
      const composer = this.$refs.composer;
      const room = this.$el;
      if (!composer || !room) return;
      const h = composer.offsetHeight || 0;
      room.style.setProperty('--composer-h', h + 'px');
    },
    onComposerFocusIn() {
      if (this._composerBlurTimer) {
        clearTimeout(this._composerBlurTimer);
        this._composerBlurTimer = null;
      }
      this.composerToolsOpen = true;
      this.$nextTick(() => {
        this.adaptToKeyboard();
        this.autoGrow();
      });
    },
    onComposerFocusOut(ev) {
      const form = this.$refs.composer;
      const next = ev && ev.relatedTarget;
      if (form && next && form.contains(next)) return;
      if (this._composerBlurTimer) clearTimeout(this._composerBlurTimer);
      this._composerBlurTimer = setTimeout(() => {
        this._composerBlurTimer = null;
        if (!form) return;
        if (form.contains(document.activeElement)) return;
        if (this.replyTo || this.editingId) return;
        if (this.emojiOpen || this.mentionOpen) return;
        if ((this.pendingFiles && this.pendingFiles.length)
            || (this.editingAttachments && this.editingAttachments.length)) {
          return;
        }
        this.composerToolsOpen = false;
        const inset = this._keyboardInset();
        this.keyboardInset = inset;
        if (inset <= 120) {
          this.keyboardOpen = false;
          this._syncKeyboardClass();
        }
        this.$nextTick(() => this.autoGrow());
      }, 120);
    },
    onFocus() {
      this.composerToolsOpen = true;
      const refresh = () => {
        this.adaptToKeyboard();
        this.autoGrow();
        if (this._replyContextId) {
          const msg = this.findMessageById(this._replyContextId);
          if (msg) this.revealReplyContext(msg);
        }
        this._resetOverlayScroll();
      };
      this.$nextTick(refresh);
      if (!this.embedded) {
        setTimeout(refresh, 350);
      }
    },
    _resetOverlayScroll() {
      // Le focus du champ ne doit pas faire défiler la page :
      // seul le fil défile, au-dessus de la saisie.
      const room = this.$el;
      if (room && room.scrollTop) room.scrollTop = 0;
      const main = room && room.closest ? room.closest('main') : null;
      if (main && main.scrollTop) main.scrollTop = 0;
      if (document.documentElement.scrollTop) document.documentElement.scrollTop = 0;
      if (document.body.scrollTop) document.body.scrollTop = 0;
    },
    revealReplyContext(msg) {
      // Le message auquel on répond, et celui juste avant, restent
      // au-dessus de la fenêtre de saisie.
      if (this.embedded || !msg || !msg.id) return;
      const thread = this.$refs.thread;
      const composer = this.$refs.composer;
      if (!thread || !composer) return;
      const limit = composer.getBoundingClientRect().top - 8;
      const list = this.threadList || [];
      const idx = list.findIndex((m) => Number(m.id) === Number(msg.id));
      const ids = [];
      if (idx > 0 && list[idx - 1] && list[idx - 1].id) ids.push(list[idx - 1].id);
      ids.push(msg.id);
      let delta = 0;
      ids.forEach((id) => {
        const el = document.getElementById('chat-msg-' + id);
        if (!el) return;
        const covered = el.getBoundingClientRect().bottom - limit;
        if (covered > delta) delta = covered;
      });
      if (delta > 1) thread.scrollTop += delta;
    },
    _composerChromeHeight(el) {
      const composer = this.$refs.composer;
      if (!composer) return 0;
      const cs = getComputedStyle(composer);
      let chrome = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
      const inner = composer.querySelector('.chat-composer__inner');
      if (!inner) return chrome;
      const gap = parseFloat(getComputedStyle(inner).rowGap)
        || parseFloat(getComputedStyle(inner).gap)
        || 0;
      let n = 0;
      inner.querySelectorAll(':scope > *').forEach((node) => {
        if (el && node.contains(el)) return;
        if (node.offsetParent === null && getComputedStyle(node).display === 'none') return;
        const h = node.offsetHeight;
        if (!h) return;
        chrome += h;
        n += 1;
      });
      if (n) chrome += gap * n;
      return chrome;
    },
    _editorHeightForLines(el, lines) {
      const cs = getComputedStyle(el);
      const fontSize = parseFloat(cs.fontSize) || 16;
      let line = parseFloat(cs.lineHeight);
      if (!Number.isFinite(line) || line <= 0) line = fontSize * 1.3;
      const pad = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
      const border = (parseFloat(cs.borderTopWidth) || 0) + (parseFloat(cs.borderBottomWidth) || 0);
      return Math.ceil(line * lines + pad + border);
    },
    _lastMessageEl() {
      const list = this.threadList || [];
      for (let i = list.length - 1; i >= 0; i--) {
        const msg = list[i];
        if (!msg || !msg.id || msg.deleted || msg.hidden) continue;
        const node = document.getElementById('chat-msg-' + msg.id);
        if (node) return node;
      }
      return null;
    },
    _lastMessageReserve() {
      /* Place minimale du fil : le dernier message entier, pour que
         la saisie grandisse sans le recouvrir. */
      const thread = this.$refs.thread;
      let pad = 8;
      if (thread) {
        const cs = getComputedStyle(thread);
        pad = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
      }
      const el = this._lastMessageEl();
      const msgH = el ? (el.offsetHeight || 0) : 0;
      if (!msgH) return pad;
      return msgH + pad + 6;
    },
    _lastMessageVisibility() {
      const thread = this.$refs.thread;
      const el = this._lastMessageEl();
      if (!thread || !el) return null;
      const t = thread.getBoundingClientRect();
      const m = el.getBoundingClientRect();
      return {
        below: m.top >= t.bottom - 1,
        hiddenBelow: Math.max(0, m.bottom - t.bottom),
      };
    },
    _pinLastMessage(before) {
      /* Le bas du dernier message était à l’écran : on le garde à l’écran
         quand le champ grandit. Plus haut dans le fil : on ne ramène pas. */
      if (!before || before.below || before.hiddenBelow >= 2) return;
      const thread = this.$refs.thread;
      const el = this._lastMessageEl();
      if (!thread || !el) return;
      const fit = () => {
        const hiddenBelow = el.getBoundingClientRect().bottom - thread.getBoundingClientRect().bottom;
        if (hiddenBelow > 1) thread.scrollTop += hiddenBelow;
      };
      fit();
      requestAnimationFrame(fit);
    },
    editorHeightCap(el) {
      const six = Math.max(44, this._editorHeightForLines(el, 6));
      /* Réponse : la saisie monte jusqu’à 5 lignes. La barre « Réponse à »
         et le message visé prennent la place ; on ne réserve plus le
         dernier message du fil, sinon le champ reste coincé à une ligne. */
      if (this.replyTo) {
        const five = Math.max(44, this._editorHeightForLines(el, 5));
        if (this.embedded) return five;
        const room = this.$el;
        const thread = this.$refs.thread;
        if (!room || !thread) return five;
        const above = Math.max(0, thread.getBoundingClientRect().top - room.getBoundingClientRect().top);
        const chrome = this._composerChromeHeight(el);
        const available = Math.floor((room.clientHeight || 0) - above - chrome);
        return Math.min(five, Math.max(44, available));
      }
      /* Salon embarqué : la page défile, 6 lignes suffisent. */
      if (this.embedded) return six;
      const room = this.$el;
      const thread = this.$refs.thread;
      if (!room || !thread) return six;
      const above = Math.max(0, thread.getBoundingClientRect().top - room.getBoundingClientRect().top);
      const chrome = this._composerChromeHeight(el);
      const reserve = this._lastMessageReserve();
      const available = Math.floor((room.clientHeight || 0) - above - chrome - reserve);
      /* Jusqu’à 6 lignes, jamais au-delà de la place qui laisse
         le dernier message entièrement visible. */
      return Math.min(six, Math.max(44, available));
    },
    _ensureEditorMirror() {
      if (this._editorMirror && this._editorMirror.isConnected) return this._editorMirror;
      const mirror = document.createElement('div');
      mirror.className = 'chat-composer__editor chat-composer__editor--mirror';
      mirror.setAttribute('aria-hidden', 'true');
      mirror.style.position = 'fixed';
      mirror.style.left = '-10000px';
      mirror.style.top = '0';
      mirror.style.visibility = 'hidden';
      mirror.style.pointerEvents = 'none';
      mirror.style.height = 'auto';
      mirror.style.minHeight = '0';
      mirror.style.maxHeight = 'none';
      mirror.style.overflow = 'visible';
      document.body.appendChild(mirror);
      this._editorMirror = mirror;
      return mirror;
    },
    _editorContentHeight(el) {
      /* Le scrollHeight d’un contenteditable trop court renvoie la boîte,
         pas le texte : la dernière ligne reste visible et le début est coupé.
         Un miroir en height:auto mesure tout le HTML à la même largeur. */
      const mirror = this._ensureEditorMirror();
      const width = el.getBoundingClientRect().width;
      if (width > 0) mirror.style.width = width + 'px';
      const html = el.innerHTML || '';
      const empty = !html.replace(/<br\s*\/?>/gi, '').replace(/&nbsp;/gi, '').replace(/\u200B/g, '').trim();
      mirror.innerHTML = empty ? '<br>' : html;
      return Math.ceil(mirror.getBoundingClientRect().height);
    },
    autoGrow() {
      const el = this.$refs.input;
      if (!el) return;
      const prevEditorH = parseFloat(el.style.height) || el.getBoundingClientRect().height || 0;
      const follow = this._stickToBottom;
      const before = (this.embedded || this._replyContextId || follow === false)
        ? null
        : this._lastMessageVisibility();
      const stick = follow != null
        ? follow
        : (!this.embedded && !this._replyContextId && this.isNearBottom(160));
      const cap = this.editorHeightCap(el);
      let contentH = this._editorContentHeight(el);
      if (!contentH) {
        el.style.maxHeight = 'none';
        el.style.height = 'auto';
        el.style.overflowY = 'hidden';
        void el.offsetHeight;
        contentH = Math.ceil(el.getBoundingClientRect().height);
      }
      let overflows = contentH > cap + 1;
      let next = Math.max(44, Math.min(contentH, cap));
      el.style.maxHeight = cap + 'px';
      el.style.height = next + 'px';
      el.style.overflowY = overflows ? 'auto' : 'hidden';
      /* Le miroir peut sous-estimer d’un retour contenteditable : on rattrape
         si le champ déborde encore et que l’écran a la place. */
      if (!overflows && el.scrollHeight > el.clientHeight + 2) {
        const cs = getComputedStyle(el);
        const borderY = (parseFloat(cs.borderTopWidth) || 0)
          + (parseFloat(cs.borderBottomWidth) || 0);
        const fitted = Math.ceil(el.scrollHeight + borderY);
        if (fitted <= cap) {
          next = fitted;
          el.style.height = next + 'px';
        } else {
          overflows = true;
          el.style.height = cap + 'px';
          el.style.overflowY = 'auto';
        }
      }
      /* Tout le texte tient : ne pas garder le scroll qui masquait le début. */
      if (!overflows) el.scrollTop = 0;
      this.measureComposer();
      /* Déjà en bas : le dernier message reste visible quand le champ grandit.
         Plus haut dans le fil : on ne ramène pas l’utilisateur. */
      if (stick) this.scrollBottom(true);
      this._pinLastMessage(before);
      if (this.replyTo && next > prevEditorH + 1) {
        this.revealReplyContext(this.replyTo);
      }
    },
    formatFileSize(bytes) {
      const n = Number(bytes) || 0;
      if (n < 1024) return n + ' o';
      if (n < 1024 * 1024) return (n / 1024).toFixed(n < 10 * 1024 ? 1 : 0) + ' Ko';
      return (n / (1024 * 1024)).toFixed(n < 10 * 1024 * 1024 ? 1 : 0) + ' Mo';
    },
    _isImageFile(file) {
      const t = (file && file.type) || '';
      return t.startsWith('image/') && t !== 'image/svg+xml';
    },
    _syncFilesInput() {
      if (!this.$refs.files) return;
      try {
        const dt = new DataTransfer();
        this.pendingFiles.forEach((item) => {
          if (item && item.file) dt.items.add(item.file);
        });
        this.$refs.files.files = dt.files;
      } catch (_) {
        /* DataTransfer non supporté : l’input garde la dernière sélection */
      }
    },
    clearPendingFiles() {
      (this.pendingFiles || []).forEach((item) => {
        if (item && item.preview) {
          try { URL.revokeObjectURL(item.preview); } catch (_) {}
        }
      });
      this.pendingFiles = [];
      if (this.$refs.files) this.$refs.files.value = '';
    },
    onFiles() {
      const list = this.$refs.files && this.$refs.files.files;
      if (!list || !list.length) return;
      this.addPendingFiles(Array.from(list));
    },
    removePendingFile(key) {
      const next = [];
      (this.pendingFiles || []).forEach((item) => {
        if (item.key === key) {
          if (item.preview) {
            try { URL.revokeObjectURL(item.preview); } catch (_) {}
          }
        } else {
          next.push(item);
        }
      });
      this.pendingFiles = next;
      this._syncFilesInput();
      this.hideAttZoom();
      this.$nextTick(() => this.measureComposer());
    },
    scheduleWsReconnect() {
      if (this._dead) return;
      if (this._wsReconnectTimer) return;
      const wait = Math.min(this._wsRetryMs || 1000, 15000);
      this._wsRetryMs = Math.min((this._wsRetryMs || 1000) * 2, 15000);
      this._wsReconnectTimer = setTimeout(() => {
        this._wsReconnectTimer = null;
        this.connect();
      }, wait);
    },
    connect() {
      if (this._dead) return;
      if (!this.wsUrl) {
        this.setStatus('offline');
        return;
      }
      if (this._wsReconnectTimer) {
        clearTimeout(this._wsReconnectTimer);
        this._wsReconnectTimer = null;
      }
      let sock;
      try {
        if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) {
          try { this.ws.close(); } catch (_) {}
        }
        sock = new WebSocket(this.wsUrl);
        this.ws = sock;
      } catch (e) {
        this.setStatus('offline');
        this.scheduleWsReconnect();
        return;
      }
      this.ws.onopen = () => {
        if (this.ws !== sock) return;
        this.setStatus('live');
        this._wsRetryMs = 1000;
        this.observeThreadMessages();
      };
      this.ws.onclose = () => {
        if (this.ws !== sock) return;
        this.setStatus('offline');
        this.scheduleWsReconnect();
      };
      this.ws.onerror = () => {
        if (this.ws !== sock) return;
        this.setStatus('error');
      };
      this.ws.onmessage = (ev) => {
        let data;
        try { data = JSON.parse(ev.data); } catch (_) { return; }
        if (data.type === 'chat.message' && data.message) {
          if (this.ingestMessage(data.message) && !this.archiveOpen) {
            this.$nextTick(() => {
              this.scrollBottom(false);
              this.observeThreadMessages();
            });
          } else {
            this.$nextTick(() => this.observeThreadMessages());
          }
        } else if (data.type === 'chat.message_edit' && data.message) {
          if (data.message.deleted) {
            this.removeDeletedMessage(data.message);
          } else {
            const apply = (list) => {
              const idx = list.findIndex(m => m.id === data.message.id);
              if (idx < 0) return false;
              const prev = list[idx];
              list.splice(idx, 1, Object.assign({}, prev, data.message, {
                likes: data.message.likes != null ? data.message.likes : prev.likes,
                mine: data.message.mine != null ? data.message.mine : prev.mine,
                hidden: data.message.hidden != null ? data.message.hidden : prev.hidden,
                pinned: data.message.pinned != null ? data.message.pinned : prev.pinned,
                pinned_at: data.message.pinned_at != null ? data.message.pinned_at : prev.pinned_at,
                pinned_by_name: data.message.pinned_by_name != null ? data.message.pinned_by_name : prev.pinned_by_name,
              }));
              return true;
            };
            const inLive = apply(this.messages);
            const inArchive = apply(this.archiveMessages);
            if (inArchive && data.message.edited_at) {
              const aidx = this.archiveMessages.findIndex(m => m.id === data.message.id);
              if (aidx >= 0) this.archiveMessages.splice(aidx, 1);
              if (!inLive) this.ingestMessage(data.message);
            }
            // Édition : redevient non lu jusqu’à 5 s de visibilité à l’écran.
            if (data.message.author_id !== this.currentUserId) {
              this.flashMessage(data.message.id);
              this.clearReadDwell(data.message.id);
              this.$nextTick(() => {
                const el = document.getElementById('chat-msg-' + data.message.id);
                if (!el || !this._readIo) return;
                if (this._readObservedEls) this._readObservedEls.delete(el);
                try { this._readIo.unobserve(el); } catch (_) { /* ignore */ }
                this._readIo.observe(el);
                if (this._readObservedEls) this._readObservedEls.add(el);
              });
            }
          }
        } else if (data.type === 'chat.pin' && data.pin) {
          this.applyPin(data.pin);
        } else if (data.type === 'chat.reaction' && data.message_id) {
          const msg = this.findMessageById(data.message_id);
          if (msg) msg.likes = data.likes || 0;
        } else if (data.type === 'chat.read' && data.cursor) {
          this.applyReadCursor(data.cursor);
        }
      };
    },
    async toggleReaction(msg, value) {
      if (!msg || msg.deleted || !this.apiReactUrl || this.busyReact) return;
      this.busyReact = msg.id;
      const fd = new FormData();
      fd.append('message_id', msg.id);
      fd.append('value', value);
      try {
        const r = await fetch(this.apiReactUrl, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
        });
        const data = await r.json();
        if (!data.ok) {
          alert(data.error || 'Erreur');
        } else {
          msg.likes = data.likes || 0;
          msg.mine = data.mine || null;
          msg.hidden = !!data.hidden;
        }
      } catch (e) {
        alert('Échec de la réaction');
      }
      this.busyReact = null;
    },
    applyPin(card) {
      if (!card || card.id == null) return;
      const id = Number(card.id);
      const paint = (list) => {
        const msg = (list || []).find((m) => Number(m.id) === id);
        if (!msg) return;
        msg.pinned = !!card.pinned;
        msg.pinned_at = card.pinned_at || null;
        msg.pinned_by_name = card.pinned_by_name || '';
      };
      paint(this.messages);
      paint(this.archiveMessages);
      const idx = (this.pins || []).findIndex((p) => Number(p.id) === id);
      const inScope = this.activeThreadEventId == null
        || Number(card.thread_event_id) === Number(this.activeThreadEventId);
      if (card.pinned && inScope) {
        const next = Object.assign({
          pinned: true,
          pinned_at: null,
          pinned_by_name: '',
          author_name: '',
          body_preview: '',
          created_at: null,
          thread_event_id: null,
        }, card);
        if (idx >= 0) this.pins.splice(idx, 1, next);
        else this.pins.unshift(next);
      } else if (idx >= 0) {
        this.pins.splice(idx, 1);
      }
    },
    _dropPin(id) {
      const nid = Number(id);
      const idx = (this.pins || []).findIndex((p) => Number(p.id) === nid);
      if (idx >= 0) this.pins.splice(idx, 1);
    },
    togglePinById(id) {
      const msg = this.findMessageById(id);
      if (msg && !msg.deleted) this.togglePin(msg);
    },
    async togglePin(msg) {
      if (!msg || msg.deleted || !this.apiPinUrl || this.busyPin) return;
      const id = msg.id;
      this.busyPin = id;
      const fd = new FormData();
      fd.append('message_id', id);
      try {
        const r = await fetch(this.apiPinUrl, {
          method: 'POST',
          headers: {
            'X-CSRFToken': this.csrfToken,
            'Accept': 'application/json',
          },
          body: fd,
          credentials: 'same-origin',
        });
        const data = await r.json();
        if (!data.ok) {
          alert(data.error || 'Impossible d’épingler ce message.');
        } else if (data.pin) {
          this.applyPin(data.pin);
        }
      } catch (e) {
        alert('Impossible d’épingler ce message.');
      }
      if (this.busyPin === id) this.busyPin = null;
    },
    closePins() {
      this.pinsOpen = false;
      this.pinsMissId = null;
    },
    _pinsListUrl() {
      const base = this.apiPinsUrl || '';
      if (!base || this.activeThreadEventId == null) return base;
      const join = base.indexOf('?') >= 0 ? '&' : '?';
      return base + join + 'thread=' + encodeURIComponent(this.activeThreadEventId);
    },
    async refreshPins() {
      const url = this._pinsListUrl();
      if (!url) return;
      this.pinsBusy = true;
      try {
        const r = await fetch(url, {
          credentials: 'same-origin',
          headers: { 'Accept': 'application/json' },
        });
        const data = await r.json();
        if (data && data.ok && Array.isArray(data.pins)) this.pins = data.pins;
      } catch (e) { /* garde la liste déjà connue */ }
      this.pinsBusy = false;
    },
    async togglePinsSheet() {
      if (this.pinsOpen) {
        this.closePins();
        return;
      }
      this.pinsMissId = null;
      this.pinsOpen = true;
      await this.refreshPins();
    },
    async openPinned(pin) {
      if (!pin || !pin.id) return;
      const id = pin.id;
      this.pinsMissId = null;
      const inLive = (this.messages || []).some((m) => Number(m.id) === Number(id));
      const inArchive = this.archiveOpen
        && (this.archiveMessages || []).some((m) => Number(m.id) === Number(id));
      if (inLive || inArchive) {
        if (inLive && this.archiveOpen) this.closeArchive();
        this.closePins();
        this.$nextTick(() => this.$nextTick(() => this.scrollToMessage(id)));
        return;
      }
      if (this.archiveEnabled && !this.archiveOpen) {
        this.closePins();
        await this.scrollToMessage(id);
        await new Promise((resolve) => this.$nextTick(resolve));
        if (!document.getElementById('chat-msg-' + id)) {
          this.pinsMissId = id;
          this.pinsOpen = true;
        }
        return;
      }
      this.pinsMissId = id;
      this.pinsOpen = true;
    },
    avatarInitials(name) {
      const parts = String(name || '').trim().split(/\s+/).filter(Boolean);
      if (!parts.length) return '?';
      const first = parts[0].charAt(0);
      const last = parts.length > 1 ? parts[parts.length - 1].charAt(0) : '';
      return (first + last).toUpperCase();
    },
    showAuthorAvatar(index) {
      const list = this.threadList || [];
      const msg = list[index];
      if (!msg || msg.deleted || msg.hidden || msg.highlight) return false;
      if (Number(msg.author_id) === Number(this.currentUserId)) return false;
      for (let i = index - 1; i >= 0; i--) {
        const prev = list[i];
        if (!prev || prev.deleted || prev.hidden) continue;
        return Number(prev.author_id) !== Number(msg.author_id) || !!prev.highlight;
      }
      return true;
    },
    openMyAvatar() {
      this.avatarError = '';
      this.avatarSheet = {
        name: this.myName || 'Moi',
        url: this.myAvatarUrl || '',
        initials: this.avatarInitials(this.myName),
        mine: true,
      };
    },
    openAvatar(msg) {
      if (!msg) return;
      const mine = Number(msg.author_id) === Number(this.currentUserId);
      this.avatarError = '';
      this.avatarSheet = {
        name: mine ? (this.myName || msg.author_name || '') : (msg.author_name || ''),
        url: mine ? (this.myAvatarUrl || msg.author_avatar_url || '') : (msg.author_avatar_url || ''),
        initials: this.avatarInitials(mine ? this.myName : msg.author_name),
        mine: mine,
      };
    },
    closeAvatarSheet() {
      if (this.avatarBusy) return;
      this.avatarSheet = null;
      this.avatarError = '';
    },
    pickAvatar() {
      const input = this.$refs.avatarInput;
      if (input) input.click();
    },
    msgTintStyle(msg) {
      if (!msg || msg.highlight) return '';
      const tint = msg.author_tint || '';
      if (!/^#[0-9a-fA-F]{6}$/.test(tint)) return '';
      return '--msg-tint:' + tint;
    },
    _rememberAuthorTint(message) {
      if (!message || message.author_id == null || !message.author_tint) return;
      const id = Number(message.author_id);
      const tint = message.author_tint;
      const paint = (list) => {
        (list || []).forEach((m) => {
          if (m && Number(m.author_id) === id) m.author_tint = tint;
        });
      };
      paint(this.messages);
      paint(this.archiveMessages);
    },
    _applyMyAvatar(url, tint) {
      this.myAvatarUrl = url || '';
      const mine = Number(this.currentUserId);
      const patch = (list) => {
        (list || []).forEach((m) => {
          if (m && Number(m.author_id) !== mine) return;
          m.author_avatar_url = url || '';
          if (tint) m.author_tint = tint;
        });
      };
      patch(this.messages);
      patch(this.archiveMessages);
      if (this.avatarSheet && this.avatarSheet.mine) {
        this.avatarSheet.url = url || '';
      }
    },
    async onAvatarFile(ev) {
      const input = ev && ev.target;
      const file = input && input.files && input.files[0];
      if (input) input.value = '';
      if (!file || !this.avatarUploadUrl) return;
      this.avatarBusy = true;
      this.avatarError = '';
      const fd = new FormData();
      fd.append('avatar', file);
      try {
        const r = await fetch(this.avatarUploadUrl, {
          method: 'POST',
          headers: {
            'X-CSRFToken': this.csrfToken,
            'Accept': 'application/json',
          },
          body: fd,
        });
        const data = await r.json();
        if (!r.ok || !data.ok) {
          this.avatarError = (data && data.error) || 'Envoi impossible';
        } else {
          this._applyMyAvatar(data.url || '', data.tint || '');
        }
      } catch (e) {
        this.avatarError = 'Envoi impossible';
      }
      this.avatarBusy = false;
    },
    async clearAvatar() {
      if (!this.avatarUploadUrl || this.avatarBusy) return;
      this.avatarBusy = true;
      this.avatarError = '';
      const fd = new FormData();
      fd.append('action', 'clear');
      try {
        const r = await fetch(this.avatarUploadUrl, {
          method: 'POST',
          headers: {
            'X-CSRFToken': this.csrfToken,
            'Accept': 'application/json',
          },
          body: fd,
        });
        const data = await r.json();
        if (!r.ok || !data.ok) {
          this.avatarError = (data && data.error) || 'Retrait impossible';
        } else {
          this._applyMyAvatar('', data.tint || '');
        }
      } catch (e) {
        this.avatarError = 'Retrait impossible';
      }
      this.avatarBusy = false;
    },
    formatTime(iso) {
      try {
        const d = new Date(iso);
        return d.toLocaleString('fr-FR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
      } catch (_) { return ''; }
    },
    scrollBottom(force, smooth) {
      const el = this.$refs.thread;
      if (!el) return;
      if (this.embedded) {
        if (force) el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        return;
      }
      const nearBottom = this.isNearBottom(120);
      if (force || nearBottom) {
        const top = el.scrollHeight;
        if (smooth) {
          el.scrollTo({ top, behavior: 'smooth' });
        } else {
          el.scrollTop = top;
          // 2e assignation au prochain frame (scrollHeight peut bouger avec le padding).
          requestAnimationFrame(() => {
            if (el) el.scrollTop = el.scrollHeight;
          });
        }
      }
      this.queueJumpBottomUpdate();
    },
    _resetComposer() {
      this.body = '';
      this.replyTo = null;
      this._replyContextId = null;
      this.editingId = null;
      this.editPreview = '';
      this.editingAttachments = [];
      this.composerToolsOpen = false;
      this.closeMention();
      this.clearPendingFiles();
      this.hideAttZoom();
      if (this.$refs.input) {
        this.$refs.input.innerHTML = '';
        this.$refs.input.style.height = 'auto';
      }
    },
    async saveEdit() {
      this.syncBodyFromEditor();
      const text = (this.body || '').trim();
      if (!this.editingId || !this.apiEditUrl) return;
      const kept = this.editingAttachments || [];
      const pending = this.pendingFiles || [];
      if (!text && !kept.length && !pending.length) return;
      const msg = this.findMessageById(this.editingId);
      const originalIds = ((msg && msg.attachments) || []).map(a => a.id);
      const keptIds = new Set(kept.map(a => a.id));
      this.busy = true;
      const fd = new FormData();
      fd.append('message_id', this.editingId);
      fd.append('body', text);
      originalIds.forEach((id) => {
        if (!keptIds.has(id)) fd.append('remove_attachment_ids', id);
      });
      pending.forEach((item) => {
        if (item && item.file) fd.append('files', item.file, item.name || item.file.name);
      });
      try {
        const r = await fetch(this.apiEditUrl, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
        });
        const data = await r.json();
        if (!data.ok) alert(data.error || 'Erreur');
        else {
          const idx = this.messages.findIndex(m => m.id === data.message.id);
          if (idx >= 0) {
            const prev = this.messages[idx];
            this.messages.splice(idx, 1, Object.assign({}, prev, data.message));
          } else {
            this.ingestMessage(data.message);
          }
          const aidx = this.archiveMessages.findIndex(m => m.id === data.message.id);
          if (aidx >= 0) this.archiveMessages.splice(aidx, 1);
          this._resetComposer();
          this.$nextTick(() => this.measureComposer());
        }
      } catch (e) { alert('Échec de la modification'); }
      this.busy = false;
    },
    async send() {
      this.syncBodyFromEditor();
      if (this.editingId) {
        await this.saveEdit();
        return;
      }
      const text = (this.body || '').trim();
      const pending = this.pendingFiles || [];
      if (!text && !pending.length) return;
      this.busy = true;
      this.menuOpen = false;
      this.closeMention();
      const replyId = this.replyTo && this.replyTo.id ? this.replyTo.id : null;
      // Toujours HTTP : le message est ajouté dès la réponse (ingestMessage).
      // Le WebSocket ne sert qu’à recevoir les messages des autres en live.
      // (L’ancien envoi WS vidait le composeur sans afficher le message tant
      // que l’écho channel-layer n’arrivait pas — souvent jamais.)
      const fd = new FormData();
      fd.append('body', text);
      if (replyId) fd.append('reply_to_id', replyId);
      if (this.activeThreadEventId != null) {
        fd.append('thread_event_id', String(this.activeThreadEventId));
      }
      pending.forEach((item) => {
        if (item && item.file) fd.append('files', item.file, item.name || item.file.name);
      });
      try {
        const r = await fetch(this.apiSendUrl, {
          method: 'POST',
          headers: { 'X-CSRFToken': this.csrfToken },
          body: fd,
        });
        const data = await r.json();
        if (!data.ok) alert(data.error || 'Erreur');
        else {
          this._resetComposer();
          if (data.message) this.ingestMessage(data.message);
          this.$nextTick(() => { this.measureComposer(); this.scrollBottom(true); });
        }
      } catch (e) { alert('Échec d’envoi'); }
      this.busy = false;
    },
  };
}
