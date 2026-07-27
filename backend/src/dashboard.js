import './styles.css';

const loadChartJs = () => {
  if (window.Chart) {
    return Promise.resolve(window.Chart);
  }
  return import('https://cdn.jsdelivr.net/npm/chart.js').then((module) => {
    window.Chart = module.default || module;
    return window.Chart;
  });
};

const getThemeColor = (varName, fallback = '') => {
  const value = getComputedStyle(document.documentElement).getPropertyValue(varName).trim();
  return value || fallback;
};

window.loadAnalyticsData = async function () {
  const Chart = await loadChartJs();
  const ctx = document.getElementById('dashboardChart');
  if (!ctx) return;

  const borderColor = getThemeColor('--brand-dark', 'rgba(14, 165, 233, 0.9)');
  const backgroundColor = getThemeColor('--brand', 'rgba(56, 189, 248, 0.4)');
  const labelColor = getThemeColor('--text-label', '#cbd5e1');
  const gridColor = getThemeColor('--chart-grid', 'rgba(255,255,255,0.06)');

  const data = {
    labels: ['วันนี้', 'เมื่อวาน', '3 วันก่อน', '4 วันก่อน', '5 วันก่อน', '6 วันก่อน', '7 วันก่อน'],
    datasets: [{
      label: 'ค่าคะแนนสุขภาพจิต',
      data: [80, 72, 76, 70, 74, 78, 82],
      borderColor,
      backgroundColor,
      fill: true,
      tension: 0.4,
    }],
  };

  new Chart(ctx, {
    type: 'line',
    data,
    options: {
      responsive: true,
      plugins: {
        legend: { labels: { color: labelColor } },
      },
      scales: {
        x: { ticks: { color: labelColor }, grid: { color: gridColor } },
        y: { ticks: { color: labelColor }, grid: { color: gridColor } },
      },
    },
  });
};

window.addEventListener('load', () => {
  if (document.readyState === 'complete') {
    window.loadAnalyticsData().catch(console.error);
  }
});
