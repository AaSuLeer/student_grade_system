(function () {
  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";
  if (csrfToken) {
    document.querySelectorAll("form").forEach(function (form) {
      if ((form.method || "get").toLowerCase() !== "post") return;
      if (form.querySelector('input[name="csrf_token"]')) return;
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "csrf_token";
      input.value = csrfToken;
      form.appendChild(input);
    });
  }

  const themeStorageKey = "grade-system-theme";
  const themeMedia = window.matchMedia("(prefers-color-scheme: dark)");
  const themeToggle = document.querySelector("[data-theme-toggle]");

  const applyTheme = function (theme) {
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
    if (themeToggle) {
      const nextTheme = theme === "dark" ? "日间" : "夜间";
      themeToggle.setAttribute("aria-label", "切换到" + nextTheme + "模式");
      themeToggle.setAttribute("title", "切换到" + nextTheme + "模式");
      themeToggle.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
  };

  if (themeToggle) {
    applyTheme(document.documentElement.dataset.theme || (themeMedia.matches ? "dark" : "light"));
    themeToggle.addEventListener("click", function () {
      const nextTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      localStorage.setItem(themeStorageKey, nextTheme);
      applyTheme(nextTheme);
    });
  }

  const followSystemTheme = function (event) {
    if (!localStorage.getItem(themeStorageKey)) {
      applyTheme(event.matches ? "dark" : "light");
    }
  };
  if (themeMedia.addEventListener) {
    themeMedia.addEventListener("change", followSystemTheme);
  } else if (themeMedia.addListener) {
    themeMedia.addListener(followSystemTheme);
  }

  const nav = document.querySelector("[data-fan-nav]");
  if (nav) {
    const toggle = nav.querySelector("[data-fan-toggle]");
    const setOpen = function (open) {
      nav.classList.toggle("open", open);
      if (toggle) {
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
        toggle.setAttribute("aria-label", open ? "收起快捷导航" : "打开快捷导航");
        const label = toggle.querySelector(".fan-toggle-label");
        if (label) label.textContent = open ? "收起" : "导航";
      }
    };
    if (toggle) {
      toggle.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        setOpen(!nav.classList.contains("open"));
      });
    }
    nav.querySelectorAll(".fan-items a").forEach(function (link) {
      link.addEventListener("click", function () {
        setOpen(false);
      });
    });
    document.addEventListener("click", function (event) {
      if (!nav.contains(event.target)) {
        setOpen(false);
      }
    });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") setOpen(false);
    });
  }

  document.querySelectorAll(".message").forEach(function (message) {
    const close = message.querySelector(".message-close");
    const dismiss = function () {
      message.classList.add("dismissed");
      window.setTimeout(function () {
        message.remove();
      }, 260);
    };
    if (close) {
      close.addEventListener("click", dismiss);
    }
    window.setTimeout(dismiss, 5000);
  });

  const passwordHelpDialog = document.querySelector("[data-password-help-dialog]");
  const passwordHelpOpen = document.querySelector("[data-password-help-open]");
  if (passwordHelpDialog && passwordHelpOpen) {
    passwordHelpOpen.addEventListener("click", function () {
      passwordHelpDialog.showModal();
    });
    passwordHelpDialog.querySelectorAll("[data-password-help-close]").forEach(function (button) {
      button.addEventListener("click", function () {
        passwordHelpDialog.close();
      });
    });
    passwordHelpDialog.addEventListener("click", function (event) {
      const rect = passwordHelpDialog.getBoundingClientRect();
      const inside = event.clientX >= rect.left &&
        event.clientX <= rect.right &&
        event.clientY >= rect.top &&
        event.clientY <= rect.bottom;
      if (!inside) {
        passwordHelpDialog.close();
      }
    });
  }

  const publishDialog = document.querySelector("[data-publish-dialog]");
  const publishDialogOpen = document.querySelector("[data-publish-dialog-open]");
  if (publishDialog && publishDialogOpen) {
    const publishForm = publishDialog.querySelector("[data-publish-form]");
    const publishSubmit = publishDialog.querySelector("[data-publish-submit]");
    const closePublishDialog = function () {
      if (publishDialog.open && (!publishForm || publishForm.dataset.busy !== "true")) {
        publishDialog.close();
      }
    };
    publishDialogOpen.addEventListener("click", function () {
      publishDialog.showModal();
    });
    publishDialog.querySelectorAll("[data-publish-dialog-close]").forEach(function (button) {
      button.addEventListener("click", closePublishDialog);
    });
    publishDialog.addEventListener("click", function (event) {
      const rect = publishDialog.getBoundingClientRect();
      const inside = event.clientX >= rect.left &&
        event.clientX <= rect.right &&
        event.clientY >= rect.top &&
        event.clientY <= rect.bottom;
      if (!inside) closePublishDialog();
    });
    publishDialog.addEventListener("cancel", function (event) {
      if (publishForm && publishForm.dataset.busy === "true") {
        event.preventDefault();
      }
    });
    if (publishForm && publishSubmit) {
      publishForm.addEventListener("submit", function (event) {
        if (publishForm.dataset.busy === "true") {
          event.preventDefault();
          return;
        }
        publishForm.dataset.busy = "true";
        publishForm.setAttribute("aria-busy", "true");
        publishSubmit.disabled = true;
        publishSubmit.classList.add("is-loading");
        publishSubmit.textContent = "正在发布…";
      });
    }
  }

  const studentFilters = document.querySelector("[data-student-filters]");
  if (studentFilters) {
    const collegeSelect = studentFilters.querySelector("[data-college-filter]");
    const majorSelect = studentFilters.querySelector("[data-major-filter]");
    const classSelect = studentFilters.querySelector("[data-class-filter]");

    const refreshMajorOptions = function () {
      const collegeId = collegeSelect.value;
      Array.from(majorSelect.options).forEach(function (option, index) {
        const visible = index === 0 || !collegeId || option.dataset.collegeId === collegeId;
        option.hidden = !visible;
        option.disabled = !visible;
      });
      if (majorSelect.selectedOptions[0] && majorSelect.selectedOptions[0].disabled) {
        majorSelect.value = "";
      }
    };

    const refreshClassOptions = function () {
      const collegeId = collegeSelect.value;
      const majorId = majorSelect.value;
      Array.from(classSelect.options).forEach(function (option, index) {
        const matchesCollege = !collegeId || option.dataset.collegeId === collegeId;
        const matchesMajor = !majorId || option.dataset.majorId === majorId;
        const visible = index === 0 || (matchesCollege && matchesMajor);
        option.hidden = !visible;
        option.disabled = !visible;
      });
      if (classSelect.selectedOptions[0] && classSelect.selectedOptions[0].disabled) {
        classSelect.value = "";
      }
    };

    collegeSelect.addEventListener("change", function () {
      majorSelect.value = "";
      classSelect.value = "";
      refreshMajorOptions();
      refreshClassOptions();
    });
    majorSelect.addEventListener("change", function () {
      classSelect.value = "";
      refreshClassOptions();
    });
    refreshMajorOptions();
    refreshClassOptions();
  }

  document.querySelectorAll("[data-role-search]").forEach(function (input) {
    input.addEventListener("input", function () {
      const role = input.getAttribute("data-role-search");
      const table = document.querySelector('[data-role-table="' + role + '"]');
      if (!table) return;
      const keyword = input.value.trim().toLowerCase();
      table.querySelectorAll("tbody tr").forEach(function (row) {
        row.dataset.searchHidden = row.textContent.toLowerCase().includes(keyword) ? "false" : "true";
      });
      if (table.refreshListCollapse) table.refreshListCollapse();
    });
  });

  document.querySelectorAll("table").forEach(function (table) {
    if (table.dataset.listCollapse === "off") return;
    const body = table.tBodies[0];
    if (!body) return;
    const rows = Array.from(body.rows);
    const limit = Number(table.dataset.listLimit || 9);
    if (rows.length <= limit) return;

    let expanded = false;
    const control = document.createElement("div");
    control.className = "list-collapse-control";
    const summary = document.createElement("span");
    summary.className = "list-collapse-summary";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "list-collapse-toggle";
    toggle.setAttribute("aria-expanded", "false");
    control.appendChild(summary);
    control.appendChild(toggle);

    const container = table.closest(".table-wrap") || table;
    container.insertAdjacentElement("afterend", control);

    const refresh = function () {
      const visibleRows = rows.filter(function (row) {
        return row.dataset.searchHidden !== "true";
      });
      rows.forEach(function (row) {
        if (row.dataset.searchHidden === "true") {
          row.hidden = true;
          return;
        }
        const position = visibleRows.indexOf(row);
        row.hidden = !expanded && position >= limit;
      });

      const total = visibleRows.length;
      if (total <= limit) {
        control.hidden = true;
        return;
      }
      control.hidden = false;
      summary.textContent = expanded
        ? "已显示全部 " + total + " 项"
        : "当前显示 " + limit + " / " + total + " 项";
      toggle.textContent = expanded
        ? "收起名单"
        : "展开其余 " + (total - limit) + " 项";
      toggle.setAttribute("aria-expanded", expanded ? "true" : "false");
    };

    toggle.addEventListener("click", function () {
      expanded = !expanded;
      refresh();
      if (!expanded) {
        table.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
    table.refreshListCollapse = refresh;
    refresh();
  });

  const uploadForms = Array.from(
    document.querySelectorAll('form[enctype="multipart/form-data"]')
  );

  const resetUploadForm = function (form) {
    form.dataset.uploadBusy = "false";
    form.removeAttribute("aria-busy");
    form.querySelectorAll("[data-upload-action]").forEach(function (button) {
      button.disabled = false;
      button.classList.remove("is-loading");
      if (button.dataset.idleLabel) {
        button.textContent = button.dataset.idleLabel;
      }
    });
  };

  const setUploadBusy = function (form) {
    if (form.dataset.uploadBusy === "true") return false;
    form.dataset.uploadBusy = "true";
    form.setAttribute("aria-busy", "true");
    form.querySelectorAll("[data-upload-action]").forEach(function (button) {
      if (!button.dataset.idleLabel) {
        button.dataset.idleLabel = button.textContent.trim();
      }
      button.disabled = true;
      button.textContent = button.dataset.busyLabel || "上传中…";
      button.classList.add("is-loading");
    });
    return true;
  };

  uploadForms.forEach(function (form) {
    const input = form.querySelector('input[type="file"]');
    const picker = form.querySelector("[data-file-picker]");
    const fileName = form.querySelector("[data-file-name]");
    const submitButton = form.querySelector('button[type="submit"]');

    if (picker) {
      picker.setAttribute("data-upload-action", "");
      picker.addEventListener("click", function () {
        if (form.dataset.uploadBusy !== "true" && input) input.click();
      });
    }
    if (submitButton) {
      submitButton.setAttribute("data-upload-action", "");
    }

    form.addEventListener("submit", function (event) {
      if (form.dataset.uploadBusy === "true") {
        event.preventDefault();
        return;
      }
      setUploadBusy(form);
    });

    if (form.hasAttribute("data-auto-file-form") && input && picker) {
      input.addEventListener("change", function () {
        if (!input.files || !input.files.length) return;
        if (fileName) {
          fileName.textContent = input.files[0].name;
          fileName.setAttribute("title", input.files[0].name);
        }
        window.setTimeout(function () {
          form.requestSubmit();
        }, 180);
      });
    }

    resetUploadForm(form);
  });

  window.addEventListener("pageshow", function () {
    uploadForms.forEach(resetUploadForm);
  });
})();
