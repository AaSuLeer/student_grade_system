(function () {
  const root = document.querySelector("[data-eva-root]");
  if (!root) return;
  const STORAGE_KEY = "eva_chat_session_v1";
  const POSITION_KEY = "eva_window_position_v1";
  const windowEl = root.querySelector("[data-eva-window]");
  const launcher = root.querySelector("[data-eva-open]");
  const messagesEl = root.querySelector("[data-eva-messages]");
  const form = root.querySelector("[data-eva-form]");
  const input = root.querySelector("[data-eva-input]");
  const sendButton = root.querySelector("[data-eva-send]");
  const dragHandle = root.querySelector("[data-eva-drag-handle]");
  let busy = false;
  let history = loadHistory();
  let evaStateTimer = 0;

  function relaxedEvaState() {
    return windowEl && !windowEl.hidden ? "listening" : "idle";
  }

  function setEvaState(state, holdMs) {
    window.clearTimeout(evaStateTimer);
    root.dataset.evaState = state;
    if (holdMs) {
      evaStateTimer = window.setTimeout(function () {
        root.dataset.evaState = relaxedEvaState();
      }, holdMs);
    }
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
  function renderMath(source, display) {
    const symbols = {
      "\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ",
      "\\theta": "θ", "\\lambda": "λ", "\\mu": "μ", "\\pi": "π",
      "\\sigma": "σ", "\\phi": "φ", "\\omega": "ω", "\\Delta": "Δ",
      "\\Sigma": "Σ", "\\Omega": "Ω", "\\times": "×", "\\cdot": "·",
      "\\div": "÷", "\\le": "≤", "\\leq": "≤", "\\ge": "≥", "\\geq": "≥",
      "\\ne": "≠", "\\neq": "≠", "\\approx": "≈", "\\equiv": "≡",
      "\\infty": "∞", "\\sum": "∑", "\\prod": "∏", "\\int": "∫",
      "\\to": "→", "\\rightarrow": "→", "\\leftarrow": "←",
      "\\pm": "±", "\\mp": "∓"
    };

    function readGroup(value, start) {
      if (value[start] !== "{") return null;
      let depth = 0;
      for (let index = start; index < value.length; index += 1) {
        if (value[index] === "{") depth += 1;
        if (value[index] === "}") {
          depth -= 1;
          if (depth === 0) {
            return { content: value.slice(start + 1, index), end: index + 1 };
          }
        }
      }
      return null;
    }

    function renderLatex(value) {
      let output = "";
      let index = 0;
      while (index < value.length) {
        if (value.startsWith("\\frac", index)) {
          const numerator = readGroup(value, index + 5);
          const denominator = numerator && readGroup(value, numerator.end);
          if (numerator && denominator) {
            output += '<span class="math-frac"><span>' + renderLatex(numerator.content) +
              "</span><span>" + renderLatex(denominator.content) + "</span></span>";
            index = denominator.end;
            continue;
          }
        }
        if (value.startsWith("\\sqrt", index)) {
          const radicand = readGroup(value, index + 5);
          if (radicand) {
            output += '<span class="math-root">√<span>' + renderLatex(radicand.content) + "</span></span>";
            index = radicand.end;
            continue;
          }
        }
        if (value.startsWith("\\text", index)) {
          const text = readGroup(value, index + 5);
          if (text) {
            output += '<span class="math-text">' + renderLatex(text.content) + "</span>";
            index = text.end;
            continue;
          }
        }
        if (value[index] === "^" || value[index] === "_") {
          const tag = value[index] === "^" ? "sup" : "sub";
          const group = readGroup(value, index + 1);
          if (group) {
            output += "<" + tag + ">" + renderLatex(group.content) + "</" + tag + ">";
            index = group.end;
            continue;
          }
          const token = value.slice(index + 1).match(/^[A-Za-z0-9+\-]/);
          if (token) {
            output += "<" + tag + ">" + token[0] + "</" + tag + ">";
            index += token[0].length + 1;
            continue;
          }
        }
        if (value[index] === "\\") {
          const command = value.slice(index).match(/^\\[A-Za-z]+/);
          if (command && symbols[command[0]]) {
            output += symbols[command[0]];
            index += command[0].length;
            continue;
          }
        }
        if (value[index] !== "{" && value[index] !== "}") output += value[index];
        index += 1;
      }
      return output;
    }

    const value = renderLatex(escapeHtml(source.trim()));
    return '<span class="eva-math ' + (display ? "display" : "inline") + '">' + value + "</span>";
  }
  function safeLink(url) {
    const decoded = url.replace(/&amp;/g, "&").trim();
    return /^(https?:\/\/|mailto:|\/|#)/i.test(decoded) ? url : "#";
  }
  function renderInline(source) {
    const tokens = [];
    const stash = function (html) {
      const token = "\u0000" + tokens.length + "\u0000";
      tokens.push(html);
      return token;
    };
    let value = String(source);
    value = value.replace(/`([^`\n]+)`/g, function (_match, code) {
      return stash("<code>" + escapeHtml(code) + "</code>");
    });
    value = value.replace(/\\\((.+?)\\\)|\$([^$\n]+)\$/g, function (_match, parenMath, dollarMath) {
      return stash(renderMath(parenMath || dollarMath, false));
    });
    value = value.replace(/\\(?:div|times|cdot|leq?|geq?|neq?|approx|equiv|to|rightarrow|leftarrow|pm|mp)\b/g, function (command) {
      return stash(renderMath(command, false));
    });
    value = escapeHtml(value)
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (_match, label, url) {
        return '<a href="' + safeLink(url) + '" target="_blank" rel="noopener noreferrer">' + label + "</a>";
      })
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_]+)__/g, "<strong>$1</strong>")
      .replace(/(^|[\s(])\*([^*\n]+)\*(?=$|[\s).,!?:;])/g, "$1<em>$2</em>")
      .replace(/~~([^~]+)~~/g, "<del>$1</del>");
    value = value.replace(/\u0000(\d+)\u0000/g, function (_match, index) {
      return tokens[Number(index)] || "";
    });
    return value;
  }
  function renderMarkdown(source) {
    const blocks = [];
    let text = String(source || "").replace(/\r\n?/g, "\n");
    const stashBlock = function (html) {
      const marker = "@@EVA_BLOCK_" + blocks.length + "@@";
      blocks.push(html);
      return "\n" + marker + "\n";
    };
    text = text.replace(/```([A-Za-z0-9_-]*)\n([\s\S]*?)```/g, function (_match, language, code) {
      const label = language ? '<span class="code-language">' + escapeHtml(language) + "</span>" : "";
      return stashBlock("<pre>" + label + "<code>" + escapeHtml(code.replace(/\n$/, "")) + "</code></pre>");
    });
    text = text.replace(/\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]/g, function (_match, dollarMath, bracketMath) {
      return stashBlock(renderMath(dollarMath || bracketMath, true));
    });
    const lines = text.split("\n");
    const output = [];
    let index = 0;
    const isSpecial = function (line, nextLine) {
      return !line.trim() ||
        /^@@EVA_BLOCK_\d+@@$/.test(line.trim()) ||
        /^#{1,6}\s+/.test(line) ||
        /^>\s?/.test(line) ||
        /^[-*+]\s+/.test(line) ||
        /^\d+\.\s+/.test(line) ||
        /^([-*_])\1{2,}\s*$/.test(line.trim()) ||
        (nextLine && /\|/.test(line) && /^\s*\|?[\s:|-]+\|[\s:|-]*\|?\s*$/.test(nextLine));
    };
    while (index < lines.length) {
      const line = lines[index];
      const trimmed = line.trim();
      if (!trimmed) {
        index += 1;
        continue;
      }
      const blockMatch = trimmed.match(/^@@EVA_BLOCK_(\d+)@@$/);
      if (blockMatch) {
        output.push(blocks[Number(blockMatch[1])] || "");
        index += 1;
        continue;
      }
      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      if (heading) {
        const level = heading[1].length;
        output.push("<h" + level + ">" + renderInline(heading[2]) + "</h" + level + ">");
        index += 1;
        continue;
      }
      if (/^([-*_])\1{2,}\s*$/.test(trimmed)) {
        output.push("<hr>");
        index += 1;
        continue;
      }
      if (/^>\s?/.test(line)) {
        const quote = [];
        while (index < lines.length && /^>\s?/.test(lines[index])) {
          quote.push(lines[index].replace(/^>\s?/, ""));
          index += 1;
        }
        output.push("<blockquote>" + quote.map(renderInline).join("<br>") + "</blockquote>");
        continue;
      }
      if (/^[-*+]\s+/.test(line) || /^\d+\.\s+/.test(line)) {
        const ordered = /^\d+\.\s+/.test(line);
        const items = [];
        const pattern = ordered ? /^\d+\.\s+(.+)$/ : /^[-*+]\s+(.+)$/;
        while (index < lines.length) {
          const item = lines[index].match(pattern);
          if (!item) break;
          items.push("<li>" + renderInline(item[1]) + "</li>");
          index += 1;
        }
        output.push("<" + (ordered ? "ol" : "ul") + ">" + items.join("") + "</" + (ordered ? "ol" : "ul") + ">");
        continue;
      }
      if (index + 1 < lines.length && /\|/.test(line) && /^\s*\|?[\s:|-]+\|[\s:|-]*\|?\s*$/.test(lines[index + 1])) {
        const rows = [];
        const splitRow = function (row) {
          return row.trim().replace(/^\||\|$/g, "").split("|").map(function (cell) { return cell.trim(); });
        };
        const headers = splitRow(line);
        index += 2;
        while (index < lines.length && /\|/.test(lines[index]) && lines[index].trim()) {
          rows.push(splitRow(lines[index]));
          index += 1;
        }
        output.push("<div class=\"eva-table-wrap\"><table><thead><tr>" +
          headers.map(function (cell) { return "<th>" + renderInline(cell) + "</th>"; }).join("") +
          "</tr></thead><tbody>" +
          rows.map(function (row) {
            return "<tr>" + row.map(function (cell) { return "<td>" + renderInline(cell) + "</td>"; }).join("") + "</tr>";
          }).join("") + "</tbody></table></div>");
        continue;
      }
      const paragraph = [line.trim()];
      index += 1;
      while (index < lines.length && !isSpecial(lines[index], lines[index + 1])) {
        paragraph.push(lines[index].trim());
        index += 1;
      }
      output.push("<p>" + paragraph.map(renderInline).join("<br>") + "</p>");
    }
    return output.join("");
  }
  function renderBubble(bubble, text) {
    bubble.classList.add("eva-markdown");
    bubble.innerHTML = renderMarkdown(text);
  }

  function loadHistory() {
    try {
      const value = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "[]");
      return Array.isArray(value) ? value.slice(-20) : [];
    } catch (_error) { return []; }
  }
  function saveHistory() {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(history.slice(-20)));
  }
  function addMessage(role, text) {
    const row = document.createElement("div");
    row.className = "eva-message " + role;
    const bubble = document.createElement("div");
    bubble.className = "eva-bubble";
    renderBubble(bubble, text);
    row.appendChild(bubble);
    messagesEl.appendChild(row);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return bubble;
  }
  function renderHistory() {
    messagesEl.innerHTML = "";
    if (!history.length) {
      addMessage("assistant", "你好，我是 Eva。我可以解释当前页面、分析你有权限查看的数据，并在确认后带你前往系统页面。");
    } else {
      history.forEach(function (item) { addMessage(item.role, item.content); });
    }
  }
  function setOpen(open) {
    windowEl.hidden = !open;
    launcher.setAttribute("aria-expanded", open ? "true" : "false");
    setEvaState(open ? "listening" : "idle");
    if (open) {
      restorePosition();
      window.setTimeout(function () { input.focus(); }, 80);
    }
  }
  function setBusy(value) {
    busy = value;
    sendButton.disabled = value;
    input.disabled = value;
    setEvaState(value ? "thinking" : relaxedEvaState());
    sendButton.textContent = value ? "思考中" : "发送";
  }
  function parseEventBlock(block) {
    let name = "message";
    const data = [];
    block.replace(/\r\n?/g, "\n").split("\n").forEach(function (line) {
      if (line.startsWith("event:")) name = line.slice(6).trim();
      if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    });
    if (!data.length) return null;
    try { return { name: name, payload: JSON.parse(data.join("\n")) }; }
    catch (_error) { return null; }
  }
  function errorText(payload) {
    const message = payload && payload.message ? payload.message : "Eva 暂时无法回答。";
    const requestId = payload && payload.request_id ? "\n\n请求编号：`" + payload.request_id + "`" : "";
    return message + requestId;
  }
  function addNavigation(row, navigation) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "eva-navigation-confirm";
    button.textContent = "确认前往" + navigation.label;
    button.addEventListener("click", function () { window.location.assign(navigation.url); });
    row.appendChild(button);
  }
  async function askEva(message) {
    if (busy || !message.trim()) return;
    const clean = message.trim().slice(0, 500);
    history.push({ role: "user", content: clean });
    addMessage("user", clean);
    saveHistory();
    input.value = "";
    setBusy(true);
    const bubble = addMessage("assistant", "");
    let answer = "";
    let navigation = null;
    let requestId = "";
    let completed = false;
    let failed = false;
    try {
      const response = await fetch("/ai/eva/stream", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": (
            document.querySelector('meta[name="csrf-token"]') || {}
          ).content || ""
        },
        body: JSON.stringify({
          message: clean,
          history: history.slice(0, -1).slice(-12),
          current_path: window.location.pathname
        })
      });
      if (!response.ok || !response.body) {
        const body = await response.json().catch(function () { return {}; });
        throw new Error(body.error || "Eva 请求失败。");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      const handleBlock = function (block) {
        const event = parseEventBlock(block);
        if (!event) return;
        if (event.name === "meta") {
          requestId = event.payload.request_id || requestId;
        } else if (event.name === "delta") {
          answer += typeof event.payload.text === "string" ? event.payload.text : "";
          renderBubble(bubble, answer);
          messagesEl.scrollTop = messagesEl.scrollHeight;
        } else if (event.name === "navigation") {
          navigation = event.payload;
        } else if (event.name === "done") {
          completed = true;
        } else if (event.name === "error") {
          failed = true;
          setEvaState("error", 1800);
          requestId = event.payload.request_id || requestId;
          const message = errorText(event.payload);
          renderBubble(bubble, answer ? answer + "\n\n> 回答未完整生成。\n\n" + message : message);
          bubble.parentElement.classList.add("error");
        }
      };
      while (true) {
        const result = await reader.read();
        if (result.done) {
          buffer += decoder.decode();
          break;
        }
        buffer += decoder.decode(result.value, { stream: true }).replace(/\r\n?/g, "\n");
        const blocks = buffer.split(/\n\n/);
        buffer = blocks.pop() || "";
        blocks.forEach(handleBlock);
      }
      if (buffer.trim()) handleBlock(buffer);
      if (!completed && !failed) {
        failed = true;
        setEvaState("error", 1800);
        const interrupted = answer
          ? answer + "\n\n> 回答未完整生成，请重试。" + (requestId ? "\n\n请求编号：`" + requestId + "`" : "")
          : "Eva 的响应意外中断，请重试。" + (requestId ? "\n\n请求编号：`" + requestId + "`" : "");
        renderBubble(bubble, interrupted);
        bubble.parentElement.classList.add("error");
      }
      if (completed && !failed && answer) {
        if (navigation) addNavigation(bubble.parentElement, navigation);
        history.push({ role: "assistant", content: answer });
        saveHistory();
      } else if (completed && !failed && !answer) {
        failed = true;
        setEvaState("error", 1800);
        renderBubble(bubble, "AI 服务未返回有效内容，请重新提问。");
        bubble.parentElement.classList.add("error");
      }
    } catch (error) {
      setEvaState("error", 1800);
      const suffix = requestId ? "\n\n请求编号：`" + requestId + "`" : "";
      const message = error.message || "Eva 暂时无法回答，请稍后再试。";
      renderBubble(bubble, answer ? answer + "\n\n> 回答未完整生成。\n\n" + message + suffix : message + suffix);
      bubble.parentElement.classList.add("error");
    } finally {
      setBusy(false);
      input.focus();
    }
  }
  function clampPosition(left, top) {
    const margin = 12;
    return {
      left: Math.min(Math.max(margin, left), Math.max(margin, innerWidth - windowEl.offsetWidth - margin)),
      top: Math.min(Math.max(margin, top), Math.max(margin, innerHeight - windowEl.offsetHeight - margin))
    };
  }
  function restorePosition() {
    if (matchMedia("(max-width: 720px)").matches) {
      windowEl.style.left = "";
      windowEl.style.top = "";
      windowEl.style.right = "";
      windowEl.style.bottom = "";
      return;
    }
    try {
      const stored = JSON.parse(sessionStorage.getItem(POSITION_KEY) || "null");
      if (!stored) return;
      const point = clampPosition(stored.left, stored.top);
      Object.assign(windowEl.style, { left: point.left + "px", top: point.top + "px", right: "auto", bottom: "auto" });
    } catch (_error) {}
  }
  dragHandle.addEventListener("pointerdown", function (event) {
    if (event.target.closest("button") || matchMedia("(max-width: 720px)").matches) return;
    const rect = windowEl.getBoundingClientRect();
    const offsetX = event.clientX - rect.left;
    const offsetY = event.clientY - rect.top;
    dragHandle.setPointerCapture(event.pointerId);
    const move = function (moveEvent) {
      const point = clampPosition(moveEvent.clientX - offsetX, moveEvent.clientY - offsetY);
      Object.assign(windowEl.style, { left: point.left + "px", top: point.top + "px", right: "auto", bottom: "auto" });
    };
    const finish = function () {
      dragHandle.removeEventListener("pointermove", move);
      dragHandle.removeEventListener("pointerup", finish);
      const finalRect = windowEl.getBoundingClientRect();
      sessionStorage.setItem(POSITION_KEY, JSON.stringify({ left: finalRect.left, top: finalRect.top }));
    };
    dragHandle.addEventListener("pointermove", move);
    dragHandle.addEventListener("pointerup", finish);
  });
  launcher.addEventListener("click", function () { setOpen(windowEl.hidden); });
  root.querySelector("[data-eva-close]").addEventListener("click", function () { setOpen(false); });
  root.querySelector("[data-eva-minimize]").addEventListener("click", function () { windowEl.classList.toggle("minimized"); });
  root.querySelector("[data-eva-clear]").addEventListener("click", function () {
    history = [];
    saveHistory();
    renderHistory();
  });
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    askEva(input.value);
  });
  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener("focus", function () { setEvaState("listening"); });
  input.addEventListener("blur", function () { if (!busy) setEvaState(relaxedEvaState()); });
  root.querySelectorAll("[data-eva-quick-prompts] button").forEach(function (button) {
    button.addEventListener("click", function () { setOpen(true); askEva(button.textContent); });
  });
  document.querySelectorAll('form[action*="/logout"]').forEach(function (logoutForm) {
    logoutForm.addEventListener("submit", function () {
      sessionStorage.removeItem(STORAGE_KEY);
      sessionStorage.removeItem(POSITION_KEY);
    });
  });
  window.addEventListener("resize", function () { if (!windowEl.hidden) restorePosition(); });
  setEvaState("idle");
  renderHistory();
})();
