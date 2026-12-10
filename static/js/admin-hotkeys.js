(function () {
  "use strict";

  var helpPanel = null;

  function typingInField(el) {
    if (!el) return false;
    var tag = el.tagName;
    return (
      tag === "INPUT" ||
      tag === "TEXTAREA" ||
      tag === "SELECT" ||
      el.isContentEditable === true
    );
  }

  function addLink() {
    return (
      document.querySelector(".object-tools a.addlink") ||
      document.querySelector("#content-main a.addlink") ||
      document.querySelector("a.addlink")
    );
  }

  function searchInput() {
    return (
      document.querySelector("#searchbar") ||
      document.querySelector("input[name='q']")
    );
  }

  function submitNamed(name) {
    var button = document.querySelector(
      "input[name='" + name + "'], button[name='" + name + "']"
    );
    if (button) {
      button.click();
      return true;
    }
    return false;
  }

  function isAddPage() {
    return /\/add\/$/.test(window.location.pathname);
  }

  function saveCurrent() {
    var target = isAddPage() ? "_addanother" : "_save";
    return submitNamed(target) || submitNamed("_save");
  }

  function goAdminHome() {
    var link = document.querySelector("#site-name a");
    if (link) {
      window.location.href = link.href;
      return true;
    }
    return false;
  }

  function helpRow(label, keys) {
    return (
      "<div style='display:flex;justify-content:space-between;gap:16px'>" +
      "<span style='opacity:.75'>" + label + "</span>" +
      "<kbd style='white-space:nowrap;font-family:monospace;background:rgba(127,127,127,.15);padding:0 6px;border-radius:4px'>" +
      keys +
      "</kbd></div>"
    );
  }

  function toggleHelp() {
    if (helpPanel) {
      helpPanel.remove();
      helpPanel = null;
      return;
    }
    helpPanel = document.createElement("div");
    helpPanel.setAttribute("role", "dialog");
    helpPanel.setAttribute("aria-label", "Горячие клавиши");
    helpPanel.style.cssText = [
      "position:fixed",
      "right:20px",
      "bottom:20px",
      "z-index:10000",
      "max-width:340px",
      "padding:16px 18px",
      "border-radius:8px",
      "background:var(--body-bg,#fff)",
      "color:var(--body-fg,#000)",
      "border:1px solid var(--hairline-color,#ddd)",
      "box-shadow:0 6px 24px rgba(0,0,0,.25)",
      "font-size:13px",
      "line-height:1.6",
    ].join(";");
    helpPanel.innerHTML =
      "<strong style='display:block;margin-bottom:8px'>Горячие клавиши</strong>" +
      helpRow("Добавить новый объект", "n") +
      helpRow("Перейти к поиску", "/") +
      helpRow("Сохранить / сохранить и добавить ещё", "Alt + S") +
      helpRow("На главную панели", "Alt + H") +
      helpRow("Показать/скрыть справку", "?");
    var close = document.createElement("button");
    close.type = "button";
    close.textContent = "×";
    close.setAttribute("aria-label", "Закрыть");
    close.style.cssText =
      "position:absolute;top:4px;right:8px;border:0;background:transparent;font-size:18px;cursor:pointer;color:inherit";
    close.addEventListener("click", toggleHelp);
    helpPanel.appendChild(close);
    document.body.appendChild(helpPanel);
  }

  document.addEventListener("keydown", function (event) {
    var key = event.key;

    if (helpPanel && key === "Escape") {
      toggleHelp();
      return;
    }

    if (event.altKey && !event.ctrlKey && !event.metaKey) {
      if (event.code === "KeyS" || key === "s" || key === "S") {
        if (saveCurrent()) event.preventDefault();
        return;
      }
      if (event.code === "KeyH" || key === "h" || key === "H") {
        if (goAdminHome()) event.preventDefault();
        return;
      }
    }

    if (typingInField(event.target) || event.ctrlKey || event.metaKey || event.altKey) {
      return;
    }

    if (key === "n") {
      var add = addLink();
      if (add) {
        event.preventDefault();
        add.click();
      }
      return;
    }

    if (key === "/") {
      var search = searchInput();
      if (search) {
        event.preventDefault();
        search.focus();
        search.select();
      }
      return;
    }

    if (key === "?") {
      event.preventDefault();
      toggleHelp();
    }
  });
})();
