(function () {
  const set = (name, text) => {
    document.querySelector(`[data-fact="${name}"]`).textContent = text;
  };
  const NAMES = { pi: 'Raspberry Pi' };
  GC.api('GET', '/api/system').then(({ ok, data }) => {
    set('engine', !ok ? 'Unknown' : data.go2rtc_healthy ? 'Running' : 'Not answering');
    set('hardware', !ok ? 'Unknown' : data.is_pi ? NAMES.pi : 'Computer or server');
    set('cameras', ok ? String(data.camera_count) : 'Unknown');
  });
  const q = new URLSearchParams({ surface: 'remote', cores: navigator.hardwareConcurrency || 4,
    width: innerWidth, height: innerHeight });
  GC.api('GET', `/api/system/budget?${q}`).then(({ ok, data }) => {
    set('budget', ok && Number.isFinite(data.live_tile_limit) ? `Up to ${data.live_tile_limit}` : 'Unknown');
  });
})();
