(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const frame = $("#document-frame");
  const tokenParam = new URLSearchParams(location.search).get("token");
  if (tokenParam) {
    sessionStorage.setItem("prdReviewToken", tokenParam);
    const cleanUrl = new URL(location.href);
    cleanUrl.searchParams.delete("token");
    history.replaceState(null, "", cleanUrl.pathname + cleanUrl.search + cleanUrl.hash);
  }
  const writeToken = sessionStorage.getItem("prdReviewToken") || "";
  const statusLabels = {
    open: "待处理",
    accepted: "已采纳",
    partial: "部分采纳",
    rejected: "不采纳",
    resolved: "已解决",
  };

  let state = null;
  let store = { revision: 0, annotations: [] };
  let pendingSelection = null;
  let pendingImages = [];
  let editingId = null;

  async function request(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
    if (writeToken) headers["X-PRD-Review-Token"] = writeToken;
    const response = await fetch(path, { ...options, headers });
    const type = response.headers.get("content-type") || "";
    const value = type.includes("application/json") ? await response.json() : await response.text();
    if (!response.ok) {
      const message = typeof value === "object" ? value.error : value;
      const error = new Error(message || `请求失败：${response.status}`);
      error.status = response.status;
      throw error;
    }
    return value;
  }

  function toast(message) {
    const element = $("#toast");
    element.textContent = message;
    element.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { element.hidden = true; }, 2600);
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, character => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
    })[character]);
  }

  function closeModal(element) {
    element.hidden = true;
  }

  function openModal(element) {
    element.hidden = false;
    const first = $("textarea, input, button", element);
    if (first) setTimeout(() => first.focus(), 0);
  }

  async function loadAll() {
    [state, store] = await Promise.all([request("/api/state"), request("/api/annotations")]);
    renderState();
    renderComments();
  }

  function renderState() {
    $("#doc-title").textContent = state.title;
    $("#doc-version").textContent = state.version;
    const reviewStatus = $("#review-status");
    reviewStatus.textContent = state.status === "review_complete" ? "本轮已提交" : "评审中";
    reviewStatus.classList.toggle("complete", state.status === "review_complete");
    $("#complete-btn").disabled = state.status === "review_complete";
    $("#all-count").textContent = store.annotations.length;
    const open = store.annotations.filter(item => item.status === "open").length;
    $("#open-count").textContent = open;
    $("#closed-count").textContent = store.annotations.length - open;
  }

  function renderOutline() {
    const documentRoot = frame.contentDocument;
    if (!documentRoot) return;
    const headings = $$("h1, h2, h3", documentRoot).filter(item => item.textContent.trim());
    headings.forEach((heading, index) => {
      if (!heading.id) heading.id = `review-section-${index + 1}`;
    });
    $("#section-count").textContent = `${headings.length} 节`;
    $("#outline").innerHTML = headings.map(heading => (
      `<button class="outline-link level-${heading.tagName.slice(1)}" data-section="${escapeHtml(heading.id)}">${escapeHtml(heading.textContent.trim())}</button>`
    )).join("");
    $$(".outline-link").forEach(button => {
      button.addEventListener("click", () => {
        documentRoot.getElementById(button.dataset.section)?.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
  }

  function sectionForNode(node) {
    const documentRoot = frame.contentDocument;
    if (!documentRoot) return { id: "document", text: "全文" };
    const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    let section = element?.closest("section, article, .node");
    let heading = section?.querySelector("h1, h2, h3");
    if (!heading && element) {
      const all = $$("h1, h2, h3", documentRoot);
      heading = all.filter(item => item.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING).pop();
    }
    return heading ? { id: heading.id || "document", text: heading.textContent.trim() } : { id: "document", text: "全文" };
  }

  function selectionContext(range, selectedText) {
    const container = range.commonAncestorContainer.nodeType === Node.ELEMENT_NODE
      ? range.commonAncestorContainer
      : range.commonAncestorContainer.parentElement;
    const text = container?.textContent || selectedText;
    const index = text.indexOf(selectedText);
    return {
      prefix: index >= 0 ? text.slice(Math.max(0, index - 120), index) : "",
      suffix: index >= 0 ? text.slice(index + selectedText.length, index + selectedText.length + 120) : "",
    };
  }

  function nodePath(node) {
    const documentRoot = frame.contentDocument;
    const parts = [];
    let current = node;
    while (current && current !== documentRoot.body) {
      const parent = current.parentNode;
      if (!parent) return "";
      parts.unshift(Array.prototype.indexOf.call(parent.childNodes, current));
      current = parent;
    }
    return parts.join(".");
  }

  function resolvePath(path) {
    const documentRoot = frame.contentDocument;
    let current = documentRoot?.body;
    if (!current || path === "") return current;
    for (const part of path.split(".")) {
      current = current.childNodes[Number(part)];
      if (!current) return null;
    }
    return current;
  }

  function bindSelection() {
    const documentRoot = frame.contentDocument;
    if (!documentRoot) return;
    documentRoot.addEventListener("mouseup", () => {
      setTimeout(() => {
        if (state?.status !== "in_review") {
          $("#selection-action").hidden = true;
          return;
        }
        const selection = frame.contentWindow.getSelection();
        const action = $("#selection-action");
        if (!selection || selection.isCollapsed || !selection.rangeCount) {
          action.hidden = true;
          return;
        }
        const text = selection.toString().trim();
        if (text.length < 2 || text.length > 2000) {
          action.hidden = true;
          return;
        }
        const range = selection.getRangeAt(0).cloneRange();
        const section = sectionForNode(range.startContainer);
        const context = selectionContext(range, text);
        const before = documentRoot.createRange();
        before.selectNodeContents(documentRoot.body);
        before.setEnd(range.startContainer, range.startOffset);
        const occurrence = Math.max(0, before.toString().split(text).length - 1);
        pendingSelection = {
          text, range, section, occurrence, ...context,
          startPath: nodePath(range.startContainer),
          startOffset: range.startOffset,
          endPath: nodePath(range.endContainer),
          endOffset: range.endOffset,
        };
        const rect = range.getBoundingClientRect();
        const frameRect = frame.getBoundingClientRect();
        action.style.left = `${Math.min(window.innerWidth - 120, frameRect.left + rect.left + rect.width / 2 - 45)}px`;
        action.style.top = `${Math.min(window.innerHeight - 52, frameRect.top + rect.bottom + 10)}px`;
        action.hidden = false;
      }, 0);
    });
  }

  function openAnnotationModal(annotation = null) {
    editingId = annotation?.id || null;
    pendingImages = annotation?.images ? [...annotation.images] : [];
    $("#annotation-title").textContent = annotation ? "编辑批注" : "添加批注";
    $("#selected-quote").textContent = annotation?.selectedText || pendingSelection?.text || "";
    $("#comment-input").value = annotation?.comment || "";
    $("#author-input").value = annotation?.author || localStorage.getItem("prdReviewAuthor") || "";
    $("#assignee-input").value = annotation?.assignee || "";
    renderImagePreview();
    openModal($("#annotation-modal"));
  }

  function renderImagePreview() {
    $("#image-preview").innerHTML = pendingImages.map(path => `<img src="${escapeHtml(path)}" alt="批注附件">`).join("");
  }

  async function uploadFiles(files) {
    for (const file of files) {
      if (file.size > 5 * 1024 * 1024) throw new Error(`${file.name} 超过 5MB`);
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      const dataBase64 = String(dataUrl).split(",", 2)[1];
      const result = await request("/api/images", {
        method: "POST",
        body: JSON.stringify({ mime: file.type, dataBase64 }),
      });
      pendingImages.push(result.path);
    }
    renderImagePreview();
  }

  async function saveAnnotation() {
    const comment = $("#comment-input").value.trim();
    const author = $("#author-input").value.trim() || "Reviewer";
    if (!comment) {
      $("#comment-input").focus();
      toast("请先填写批注意见");
      return;
    }
    localStorage.setItem("prdReviewAuthor", author);
    try {
      if (editingId) {
        const result = await request(`/api/annotations/${editingId}`, {
          method: "PUT",
          body: JSON.stringify({
            expectedRevision: store.revision,
            comment,
            assignee: $("#assignee-input").value.trim(),
            images: pendingImages,
          }),
        });
        store.revision = result.revision;
        const index = store.annotations.findIndex(item => item.id === editingId);
        if (index >= 0) store.annotations[index] = result.annotation;
      } else {
        if (!pendingSelection) throw new Error("请重新选择需要批注的正文");
        const result = await request("/api/annotations", {
          method: "POST",
          body: JSON.stringify({
            expectedRevision: store.revision,
            selectedText: pendingSelection.text,
            comment,
            author,
            assignee: $("#assignee-input").value.trim(),
            images: pendingImages,
            anchor: {
              sectionId: pendingSelection.section.id,
              prefix: pendingSelection.prefix,
              suffix: pendingSelection.suffix,
              occurrence: pendingSelection.occurrence,
              startPath: pendingSelection.startPath,
              startOffset: pendingSelection.startOffset,
              endPath: pendingSelection.endPath,
              endOffset: pendingSelection.endOffset,
            },
          }),
        });
        store.revision = result.revision;
        store.annotations.push(result.annotation);
      }
      closeModal($("#annotation-modal"));
      $("#selection-action").hidden = true;
      frame.contentWindow.getSelection()?.removeAllRanges();
      renderComments();
      renderState();
      toast("批注已写入项目评审文件");
    } catch (error) {
      if (error.status === 409) await loadAll();
      toast(error.message);
    }
  }

  function statusActions(annotation) {
    const actions = [
      ["open", "待处理"], ["accepted", "采纳"], ["partial", "部分采纳"],
      ["rejected", "不采纳"], ["resolved", "解决"],
    ];
    return actions.filter(([status]) => status !== annotation.status).map(([status, label]) => (
      `<button data-status="${status}">${label}</button>`
    )).join("");
  }

  function renderComments() {
    const filter = $("#status-filter").value;
    const comments = filter === "all" ? store.annotations : store.annotations.filter(item => item.status === filter);
    if (!comments.length) {
      $("#comments").innerHTML = `<div class="empty">${store.annotations.length ? "当前筛选下没有批注" : "还没有批注。\n在中间正文选中文字即可开始评审。"}</div>`;
      renderState();
      return;
    }
    $("#comments").innerHTML = comments.map(annotation => `
      <article class="comment-card" data-id="${annotation.id}">
        <div class="comment-meta"><span>${escapeHtml(annotation.author)} · ${escapeHtml(annotation.anchor.sectionId || "全文")}</span><span class="status-badge ${annotation.status}">${statusLabels[annotation.status]}</span></div>
        <div class="comment-quote">“${escapeHtml(annotation.selectedText.length > 110 ? annotation.selectedText.slice(0, 110) + "…" : annotation.selectedText)}”</div>
        <p class="comment-body">${escapeHtml(annotation.comment)}</p>
        ${annotation.images?.length ? `<div class="comment-images">${annotation.images.map(path => `<img src="${escapeHtml(path)}" alt="批注附件">`).join("")}</div>` : ""}
        <div class="comment-actions"><button data-edit>编辑</button>${statusActions(annotation)}</div>
      </article>
    `).join("");
    $$(".comment-card").forEach(card => {
      const annotation = store.annotations.find(item => item.id === card.dataset.id);
      card.addEventListener("click", event => {
        if (!event.target.closest("button")) highlightAnnotation(annotation);
      });
      $("[data-edit]", card).addEventListener("click", () => openAnnotationModal(annotation));
      $$("[data-status]", card).forEach(button => {
        button.addEventListener("click", () => changeStatus(annotation, button.dataset.status));
      });
    });
    renderState();
  }

  async function changeStatus(annotation, status) {
    try {
      const result = await request(`/api/annotations/${annotation.id}`, {
        method: "PUT",
        body: JSON.stringify({ expectedRevision: store.revision, status }),
      });
      store.revision = result.revision;
      const index = store.annotations.findIndex(item => item.id === annotation.id);
      store.annotations[index] = result.annotation;
      renderComments();
      toast(`已标记为${statusLabels[status]}`);
    } catch (error) {
      if (error.status === 409) await loadAll();
      toast(error.message);
    }
  }

  function textNodes(root) {
    const walker = root.createTreeWalker(root.body, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        return node.parentElement?.closest("mark[data-prd-review]") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
      },
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    return nodes;
  }

  function fallbackRange(annotation) {
    const documentRoot = frame.contentDocument;
    const nodes = textNodes(documentRoot);
    const combined = nodes.map(node => node.textContent).join("");
    let index = -1;
    let cursor = 0;
    for (let occurrence = 0; occurrence <= annotation.anchor.occurrence; occurrence += 1) {
      index = combined.indexOf(annotation.selectedText, cursor);
      if (index < 0) return null;
      cursor = index + annotation.selectedText.length;
    }
    let total = 0;
    let startNode = null;
    let endNode = null;
    let startOffset = 0;
    let endOffset = 0;
    for (const node of nodes) {
      const next = total + node.textContent.length;
      if (!startNode && index >= total && index <= next) {
        startNode = node;
        startOffset = index - total;
      }
      const end = index + annotation.selectedText.length;
      if (end >= total && end <= next) {
        endNode = node;
        endOffset = end - total;
        break;
      }
      total = next;
    }
    if (!startNode || !endNode) return null;
    const range = documentRoot.createRange();
    range.setStart(startNode, startOffset);
    range.setEnd(endNode, endOffset);
    return range;
  }

  function showRange(range, annotation) {
    const view = frame.contentWindow;
    const documentRoot = frame.contentDocument;
    if (view.CSS?.highlights && view.Highlight) {
      view.CSS.highlights.clear();
      view.CSS.highlights.set("prd-review-focus", new view.Highlight(range));
    } else if (range.startContainer === range.endContainer) {
      const mark = documentRoot.createElement("mark");
      mark.dataset.prdReview = annotation.id;
      mark.style.cssText = "background:#fff0a8;color:inherit;border-bottom:2px solid #2859d6;padding:1px 0";
      range.surroundContents(mark);
    }
    const element = range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement;
    element?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function highlightAnnotation(annotation) {
    const documentRoot = frame.contentDocument;
    if (!documentRoot) return;
    $$("mark[data-prd-review]", documentRoot).forEach(mark => mark.replaceWith(...mark.childNodes));
    let range = null;
    const startNode = resolvePath(annotation.anchor.startPath || "");
    const endNode = resolvePath(annotation.anchor.endPath || "");
    if (startNode && endNode) {
      try {
        range = documentRoot.createRange();
        range.setStart(startNode, annotation.anchor.startOffset || 0);
        range.setEnd(endNode, annotation.anchor.endOffset || 0);
        if (range.toString().trim() !== annotation.selectedText.trim()) range = null;
      } catch (_) { range = null; }
    }
    range = range || fallbackRange(annotation);
    if (range) {
      showRange(range, annotation);
      return;
    }
    toast("该段正文已变化，请在新版本中重新定位");
  }

  async function showHistory() {
    try {
      const history = await request("/api/history");
      $("#history-content").innerHTML = history.length ? history.map(item => `
        <details class="history-item"><summary><strong>${escapeHtml(item.version)}</strong><span>${item.annotations?.length || 0} 条批注 · ${escapeHtml(item.archivedAt || "")}</span></summary>
          <div class="history-comments">${item.annotations?.length ? item.annotations.map(annotation => `<div><span class="status-badge ${escapeHtml(annotation.status)}">${escapeHtml(statusLabels[annotation.status] || annotation.status)}</span><b>${escapeHtml(annotation.author || "Reviewer")}</b><p>${escapeHtml(annotation.comment)}</p></div>`).join("") : "<p>该版本没有批注。</p>"}</div>
        </details>
      `).join("") : `<div class="empty">当前还没有归档版本</div>`;
      openModal($("#history-modal"));
    } catch (error) { toast(error.message); }
  }

  async function showDiff() {
    if (!state.previousVersion) {
      toast("当前是首个评审版本，没有上一版可对比");
      return;
    }
    try {
      $("#diff-content").innerHTML = await request(`/api/diff?version=${encodeURIComponent(state.previousVersion)}`);
      openModal($("#diff-modal"));
    } catch (error) { toast(error.message); }
  }

  async function completeReview() {
    const reviewer = localStorage.getItem("prdReviewAuthor") || "Reviewer";
    try {
      const event = await request("/api/review/complete", {
        method: "POST",
        body: JSON.stringify({ expectedRevision: store.revision, reviewer }),
      });
      state.status = "review_complete";
      renderState();
      toast(`评审完成事件已写入项目：${event.annotationCount} 条批注`);
    } catch (error) {
      if (error.status === 409) await loadAll();
      toast(error.message);
    }
  }

  frame.addEventListener("load", () => {
    const highlightStyle = frame.contentDocument.createElement("style");
    highlightStyle.textContent = "::highlight(prd-review-focus){background:#fff0a8;text-decoration:underline 2px #2859d6;text-underline-offset:3px}";
    frame.contentDocument.head.appendChild(highlightStyle);
    renderOutline();
    bindSelection();
  });
  $("#selection-action").addEventListener("click", () => openAnnotationModal());
  $("#save-annotation").addEventListener("click", saveAnnotation);
  $("#image-input").addEventListener("change", event => uploadFiles(event.target.files).catch(error => toast(error.message)));
  $("#status-filter").addEventListener("change", renderComments);
  $("#history-btn").addEventListener("click", showHistory);
  $("#diff-btn").addEventListener("click", showDiff);
  $("#complete-btn").addEventListener("click", completeReview);
  $$('[data-close]').forEach(button => button.addEventListener("click", () => closeModal(button.closest(".modal-backdrop"))));
  $$(".modal-backdrop").forEach(backdrop => backdrop.addEventListener("click", event => {
    if (event.target === backdrop) closeModal(backdrop);
  }));
  document.addEventListener("keydown", event => {
    if (event.key === "Escape") $$(".modal-backdrop:not([hidden])").forEach(closeModal);
  });

  loadAll().catch(error => {
    $("#save-state").textContent = `连接失败：${error.message}`;
    $("#save-state").style.color = "var(--danger)";
  });
})();
