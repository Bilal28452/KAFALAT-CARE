(function () {
  "use strict";

  var appPath = "/app/";
  var routeStorageKey = "kc-masked-route";
  var configElement = document.getElementById("kc-masked-url-config");
  var config = configElement ? JSON.parse(configElement.textContent) : {};
  var isFrame = window.parent !== window;
  var siteOrigin = isFrame ? window.parent.location.origin : window.location.origin;
  var loadingCss = config.loading_css || "/static/css/masked_navigation.css";
  var logoUrl = config.logo || "/static/images/KC.png";
  var frame = document.getElementById("kc-app-frame");
  var loadingOverlay = document.getElementById("kc-loading-overlay");
  var navigationVersion = 0;
  var activeLoadingVersion = null;
  var loadingShownAt = 0;
  var loadingShowTimer = null;
  var loadingHideTimer = null;
  var loadingDelay = 120;
  var minimumLoadingDuration = 260;

  function setFrameBusy(isBusy) {
    if (frame) frame.setAttribute("aria-busy", isBusy ? "true" : "false");
  }

  function showLoading(version) {
    activeLoadingVersion = version;
    window.clearTimeout(loadingShowTimer);
    window.clearTimeout(loadingHideTimer);
    setFrameBusy(true);
    if (!loadingOverlay || !loadingOverlay.hidden) return;

    loadingShowTimer = window.setTimeout(function () {
      if (activeLoadingVersion !== version) return;
      loadingOverlay.hidden = false;
      loadingShownAt = Date.now();
    }, loadingDelay);
  }

  function hideLoading(version) {
    if (activeLoadingVersion !== version) return;
    window.clearTimeout(loadingShowTimer);
    window.clearTimeout(loadingHideTimer);
    if (!loadingOverlay || loadingOverlay.hidden) {
      setFrameBusy(false);
      return;
    }

    var remaining = minimumLoadingDuration - (Date.now() - loadingShownAt);
    loadingHideTimer = window.setTimeout(function () {
      if (activeLoadingVersion !== version) return;
      loadingOverlay.hidden = true;
      setFrameBusy(false);
    }, Math.max(0, remaining));
  }

  function readStoredRoute() {
    try {
      return window.sessionStorage.getItem(routeStorageKey);
    } catch (error) {
      console.error("Could not read the saved page route.", error);
      return null;
    }
  }

  function saveRoute(route) {
    try {
      window.sessionStorage.setItem(routeStorageKey, route);
    } catch (error) {
      console.error("Could not save the current page for refresh navigation.", error);
    }
  }

  function currentRoute() {
    return (window.history.state && window.history.state.kcRoute) ||
      config.route ||
      readStoredRoute() ||
      "/";
  }

  function resolveTarget(value, base) {
    var url = new URL(value, base || siteOrigin);
    if (url.origin !== siteOrigin) return null;
    return url.pathname + url.search + url.hash;
  }

  function sendToParent(message) {
    window.parent.postMessage(message, siteOrigin);
  }

  function rewriteFrameLinks() {
    var base = new URL(config.route || currentRoute(), siteOrigin);
    document.querySelectorAll("a[href]").forEach(function (link) {
      if (link.dataset.kcMaskedTarget || link.dataset.kcMaskedExternal) return;

      var href = link.getAttribute("href");
      if (!href || /^(?:javascript:|mailto:|tel:|data:|blob:)/i.test(href)) return;
      var url = new URL(href, base);
      if (
        url.origin === siteOrigin &&
        url.hash &&
        url.pathname === base.pathname &&
        url.search === base.search
      ) {
        return;
      }

      if (url.origin !== siteOrigin) {
        link.dataset.kcMaskedExternal = url.href;
        return;
      }

      if (
        url.pathname === appPath ||
        url.pathname === appPath.slice(0, -1) ||
        url.pathname.indexOf("/api/") === 0 ||
        url.pathname.indexOf("/static/") === 0 ||
        url.pathname.indexOf("/media/") === 0
      ) {
        return;
      }

      link.dataset.kcMaskedTarget = url.pathname + url.search;
      link.setAttribute("href", appPath);
    });
  }

  function installFrameBridge() {
    rewriteFrameLinks();

    document.addEventListener("click", function (event) {
      var link = event.target.closest && event.target.closest("a");
      if (!link || event.defaultPrevented) return;

      var href = link.getAttribute("href");
      if (href && href.charAt(0) === "#") {
        var targetId = href.slice(1);
        var targetElement = null;
        try {
          targetElement = targetId
            ? document.getElementById(decodeURIComponent(targetId))
            : document.documentElement;
        } catch (error) {
          targetElement = null;
        }
        if (targetElement) {
          event.preventDefault();
          targetElement.scrollIntoView({ behavior: "smooth", block: "start" });
          return;
        }
      }

      var externalTarget = link.dataset.kcMaskedExternal;
      var target = link.dataset.kcMaskedTarget;
      if (!externalTarget && !target) return;

      event.preventDefault();
      var opensNewTab = (link.target && link.target !== "_self") ||
        event.ctrlKey || event.metaKey || event.shiftKey || event.button === 1;
      if (externalTarget) {
        sendToParent({
          type: opensNewTab ? "kc:open-external" : "kc:external",
          target: externalTarget
        });
      } else {
        sendToParent({
          type: opensNewTab ? "kc:open" : "kc:navigate",
          target: target
        });
      }
    }, true);

    document.addEventListener("submit", function (event) {
      if (event.defaultPrevented) return;
      var form = event.target;
      if (!form || form.tagName !== "FORM" ||
          (form.target && form.target !== "_self")) return;

      var submitter = event.submitter;
      var action = (submitter && submitter.getAttribute("formaction")) ||
        form.getAttribute("action") ||
        config.route ||
        currentRoute();
      var target = resolveTarget(action, new URL(currentRoute(), siteOrigin));
      if (!target) {
        sendToParent({ type: "kc:external", target: action });
        event.preventDefault();
        return;
      }

      var method = (
        (submitter && submitter.getAttribute("formmethod")) ||
        form.getAttribute("method") ||
        "GET"
      ).toUpperCase();
      if (method !== "GET" && method !== "POST") return;

      event.preventDefault();
      var formData = new FormData(form);
      if (submitter && submitter.name) formData.append(submitter.name, submitter.value);

      if (method === "GET") {
        var targetUrl = new URL(target, siteOrigin);
        var query = new URLSearchParams(targetUrl.search);
        formData.forEach(function (value, name) {
          if (name !== "csrfmiddlewaretoken" && typeof value === "string") {
            query.append(name, value);
          }
        });
        targetUrl.search = query.toString();
        target = targetUrl.pathname + targetUrl.search;
        sendToParent({ type: "kc:navigate", target: target, method: "GET" });
        return;
      }

      var entries = [];
      formData.forEach(function (value, name) {
        entries.push([name, value]);
      });
      sendToParent({
        type: "kc:navigate",
        target: target,
        method: "POST",
        entries: entries
      });
    });

    window.kcNavigate = function (target, options) {
      options = options || {};
      var url = new URL(target, siteOrigin);
      if (url.origin !== siteOrigin) {
        sendToParent({ type: "kc:external", target: url.href });
      } else {
        sendToParent({
          type: "kc:navigate",
          target: url.pathname + url.search,
          replace: Boolean(options.replace)
        });
      }
    };
  }

  function ensureBaseUrl(html) {
    if (/<base\b/i.test(html)) return html;
    return html.replace(/<head\b[^>]*>/i, function (head) {
      return head + '<base href="' + siteOrigin + '/">';
    });
  }

  function readCsrfToken(html) {
    var parsed = new DOMParser().parseFromString(html, "text/html");
    var element = parsed.getElementById("kc-masked-url-config");
    if (!element) return;
    try {
      var responseConfig = JSON.parse(element.textContent);
      if (responseConfig.csrf) config.csrf = responseConfig.csrf;
    } catch (error) {
      console.error("Could not read the page security token.", error);
    }
  }

  function requestPage(target, method, body, version) {
    var url = new URL(target, siteOrigin);
    if (url.origin !== siteOrigin) {
      window.location.assign(url.href);
      return Promise.resolve(null);
    }

    return fetch(appPath, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "X-KC-Target": url.pathname + url.search,
        "X-KC-Method": method,
        "X-CSRFToken": config.csrf || ""
      },
      body: method === "POST" ? body : null
    }).then(function (response) {
      if (version !== navigationVersion) return null;
      var csrfToken = response.headers.get("X-KC-CSRFToken");
      if (csrfToken) config.csrf = csrfToken;

      if (response.headers.get("X-KC-Navigation-Redirect") === "1") {
        return response.json().then(function (result) {
          if (result.external_redirect) {
            window.location.assign(result.external_redirect);
            return null;
          }
          return requestPage(
            result.redirect,
            result.method,
            null,
            version
          );
        });
      }

      var contentType = response.headers.get("Content-Type") || "";
      var route = response.headers.get("X-KC-Page-Route") ||
        url.pathname + url.search;
      if (contentType.toLowerCase().indexOf("text/html") !== 0) {
        return response.blob().then(function (blob) {
          return {
            route: route,
            blob: blob,
            contentType: contentType,
            disposition: response.headers.get("Content-Disposition") || ""
          };
        });
      }

      return response.text().then(function (html) {
        if (version !== navigationVersion) return null;
        readCsrfToken(html);
        return { html: html, route: route };
      });
    });
  }

  function downloadBlob(result, version) {
    var objectUrl = URL.createObjectURL(result.blob);
    var link = document.createElement("a");
    var filename = result.disposition.match(/filename\*?=(?:UTF-8''|")?([^";]+)/i);
    link.href = objectUrl;
    link.download = filename
      ? decodeURIComponent(filename[1].replace(/"/g, ""))
      : "";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(function () {
      URL.revokeObjectURL(objectUrl);
    }, 1000);
    hideLoading(version);
  }

  function renderRoute(target, options) {
    options = options || {};
    var version = ++navigationVersion;
    showLoading(version);
    var method = (options.method || "GET").toUpperCase();
    return requestPage(target, method, options.body || null, version)
      .then(function (result) {
        if (!result || version !== navigationVersion) return;

        if (options.history === "push") {
          window.history.pushState({ kcRoute: result.route }, "", appPath);
        } else if (options.history === "replace") {
          window.history.replaceState({ kcRoute: result.route }, "", appPath);
        }
        saveRoute(result.route);

        if (result.blob) {
          if (/attachment/i.test(result.disposition) || options.download) {
            downloadBlob(result, version);
          } else {
            frame.dataset.kcLoadingVersion = String(version);
            frame.src = URL.createObjectURL(result.blob);
          }
          return;
        }

        frame.dataset.kcLoadingVersion = String(version);
        frame.srcdoc = ensureBaseUrl(result.html);
      })
      .catch(function (error) {
        hideLoading(version);
        console.error("In-app navigation failed.", error);
        window.alert("This page could not be opened. Please try again.");
      });
  }

  function openInNewTab(target) {
    var tab = window.open("about:blank", "_blank");
    if (!tab) {
      window.alert("Your browser blocked the new tab. Allow pop-ups and try again.");
      return;
    }
    tab.name = "kc-route:" + encodeURIComponent(target);
    tab.location.replace(appPath);
  }

  if (isFrame) {
    installFrameBridge();
    return;
  }

  if (window.location.pathname !== appPath) {
    var initialRoute = config.route || window.location.pathname + window.location.search;
    var initialHtml = document.documentElement.outerHTML;
    var scriptUrl = document.currentScript && document.currentScript.src
      ? document.currentScript.src
      : "/static/js/masked_navigation.js";
    window.__KC_INITIAL_PAGE_HTML__ = initialHtml;
    saveRoute(initialRoute);
    window.history.replaceState({ kcRoute: initialRoute }, "", appPath);
    var shellConfig = JSON.stringify({
      route: initialRoute,
      csrf: config.csrf || "",
      loading_css: loadingCss,
      logo: logoUrl
    })
      .replace(/</g, "\\u003c");

    document.open();
    document.write(
      '<!doctype html><html lang="en"><head><meta charset="utf-8">' +
      '<meta name="viewport" content="width=device-width, initial-scale=1">' +
      '<link rel="stylesheet" href="' + loadingCss + '">' +
      '<title>KafalatCare</title><style>' +
      'html,body,#kc-app-frame{width:100%;height:100%;margin:0;border:0}' +
      '#kc-app-frame{position:fixed;inset:0;display:block}' +
      '</style></head><body><iframe id="kc-app-frame" title="KafalatCare" aria-busy="true"></iframe>' +
      '<div id="kc-loading-overlay" role="status" aria-live="polite" aria-atomic="true" hidden>' +
      '<div class="kc-loading-card"><div class="kc-loading-emblem" aria-hidden="true">' +
      '<span class="kc-loading-ring"></span><img class="kc-loading-logo" src="' +
      logoUrl + '" alt=""></div><p class="kc-loading-brand">KafalatCare</p>' +
      '<p class="kc-loading-label">Loading your page...</p></div></div>' +
      '<script id="kc-masked-url-config" type="application/json">' +
      shellConfig +
      '</script><script src="' + scriptUrl + '" defer></script></body></html>'
    );
    document.close();
    return;
  }

  window.addEventListener("message", function (event) {
    if (!frame || event.source !== frame.contentWindow ||
        event.origin !== siteOrigin) return;

    var message = event.data || {};
    if (message.type === "kc:external" || message.type === "kc:open-external") {
      if (message.type === "kc:open-external") window.open(message.target, "_blank");
      else window.location.assign(message.target);
      return;
    }
    if (message.type === "kc:open") {
      openInNewTab(message.target);
      return;
    }
    if (message.type !== "kc:navigate") return;

    var formData = null;
    if (message.method === "POST") {
      formData = new FormData();
      (message.entries || []).forEach(function (entry) {
        formData.append(entry[0], entry[1]);
      });
    }
    renderRoute(message.target, {
      method: message.method || "GET",
      body: formData,
      history: message.replace ? "replace" : "push"
    });
  });

  window.addEventListener("popstate", function (event) {
    var target = event.state && event.state.kcRoute;
    if (target) renderRoute(target, { history: "none" });
  });

  window.kcNavigate = function (target, options) {
    options = options || {};
    var url = new URL(target, siteOrigin);
    if (url.origin !== siteOrigin) {
      window.location.assign(url.href);
      return;
    }
    renderRoute(url.pathname + url.search, {
      history: options.replace ? "replace" : "push"
    });
  };

  var initialHtml = window.__KC_INITIAL_PAGE_HTML__;
  if (initialHtml) {
    delete window.__KC_INITIAL_PAGE_HTML__;
    showLoading(0);
    frame.dataset.kcLoadingVersion = "0";
    frame.srcdoc = ensureBaseUrl(initialHtml);
  } else {
    var namedTabTarget = window.name.indexOf("kc-route:") === 0
      ? decodeURIComponent(window.name.slice("kc-route:".length))
      : null;
    if (namedTabTarget) window.name = "";

    var initialRoute = namedTabTarget ||
      (window.history.state && window.history.state.kcRoute) ||
      readStoredRoute() ||
      "/";
    renderRoute(initialRoute, { history: "replace" });
  }

  frame.addEventListener("load", function () {
    document.title = "KafalatCare";
    hideLoading(Number(frame.dataset.kcLoadingVersion));
  });
})();
