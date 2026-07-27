// Minimal web vitals collector (stores metrics on window.__PUJAI_PERF)
(function () {
  try {
    window.__PUJAI_PERF = window.__PUJAI_PERF || {};

    function sendMetric(name, value, entries) {
      window.__PUJAI_PERF[name] = { value: value, entries: entries || null, timestamp: Date.now() };
      // also print for dev convenience
      if (window.console && window.console.info) {
        console.info('[puijai-perf]', name, value, entries);
      }
    }

    // First Contentful Paint & LCP via PerformanceObserver
    if ('PerformanceObserver' in window) {
      try {
        var po = new PerformanceObserver(function (list) {
          var entries = list.getEntries();
          entries.forEach(function (entry) {
            if (entry.name === 'first-contentful-paint') {
              sendMetric('FCP', entry.startTime, entry);
            }
            if (entry.entryType === 'largest-contentful-paint') {
              sendMetric('LCP', entry.startTime, entry);
            }
          });
        });
        po.observe({ type: 'paint', buffered: true });
        po.observe({ type: 'largest-contentful-paint', buffered: true });
      } catch (e) {
        // ignore
      }
    }

    // CLS
    (function () {
      var clsValue = 0;
      if ('PerformanceObserver' in window) {
        try {
          var po2 = new PerformanceObserver(function (list) {
            for (var entry of list.getEntries()) {
              if (!entry.hadRecentInput) {
                clsValue += entry.value;
                sendMetric('CLS', clsValue, entry);
              }
            }
          });
          po2.observe({ type: 'layout-shift', buffered: true });
        } catch (e) {}
      }
    })();

    // TTFB (from navigation timing)
    window.addEventListener('load', function () {
      try {
        var nav = performance.getEntriesByType('navigation')[0];
        if (nav) {
          sendMetric('TTFB', nav.responseStart);
          sendMetric('Load', nav.loadEventEnd - nav.startTime);
        }
        // Attempt to POST collected metrics to server endpoint for aggregation
        try {
          var payload = JSON.stringify(window.__PUJAI_PERF || {});
          if (navigator.sendBeacon) {
            navigator.sendBeacon('/api/collect_perf', payload);
          } else {
            fetch('/api/collect_perf', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: payload, keepalive: true });
          }
        } catch (e) {
          // ignore send failures
        }
      } catch (e) {}
    });
  } catch (e) {
    console.warn('puijai-perf: collector failed', e);
  }
})();
