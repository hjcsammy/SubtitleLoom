/* Waveform timeline: rendering, seeking, zooming and cue dragging. */
'use strict';

window.SLTimeline = (() => {
  const TL = {
    canvas: null,
    ctx: null,
    body: null,
    empty: null,
    cbs: {},
    peaks: null,
    peakRate: 100,
    duration: 0,
    viewStart: 0,
    viewSpan: 0,
    width: 0,
    height: 0,
    dpr: 1,
    loading: false,
    error: '',
    noAudio: false,
    hover: -1,
    drag: null,
    token: 0,
    raf: 0,
  };

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const round3 = (v) => Math.round(v * 1000) / 1000;

  function getCues() { return (TL.cbs.getCues && TL.cbs.getCues()) || []; }
  function getActive() { return TL.cbs.getActive ? TL.cbs.getActive() : -1; }
  function getSelected() { return TL.cbs.getSelected ? TL.cbs.getSelected() : null; }
  function getTime() {
    const t = TL.cbs.getTime ? Number(TL.cbs.getTime()) : 0;
    return Number.isFinite(t) ? t : 0;
  }
  function isPlaying() { return !!(TL.cbs.isPlaying && TL.cbs.isPlaying()); }

  function palette() {
    const css = getComputedStyle(document.documentElement);
    const get = (name) => css.getPropertyValue(name).trim();
    return {
      accent: get('--accent') || '#5ea8ff',
      accent2: get('--accent-2') || '#9b7bff',
      warn: get('--warn') || '#ffbb5c',
      text: get('--text') || '#eef3fb',
      dim: get('--dim') || '#8b98ae',
      dim2: get('--dim-2') || '#64718a',
      line: get('--line') || 'rgba(148,163,184,.14)',
      lineStrong: get('--line-strong') || 'rgba(148,163,184,.26)',
    };
  }

  function resize() {
    if (!TL.body || !TL.canvas) return;
    const w = Math.max(1, TL.body.clientWidth);
    const h = Math.max(1, TL.body.clientHeight);
    const dpr = window.devicePixelRatio || 1;
    TL.width = w;
    TL.height = h;
    TL.dpr = dpr;
    const cw = Math.round(w * dpr);
    const ch = Math.round(h * dpr);
    if (TL.canvas.width !== cw || TL.canvas.height !== ch) {
      TL.canvas.width = cw;
      TL.canvas.height = ch;
    }
  }

  function setEmpty(key, visible) {
    if (!TL.empty) return;
    TL.empty.dataset.i18n = key;
    TL.empty.textContent = t(key);
    TL.empty.hidden = !visible;
  }

  function layout() {
    const laneH = 16;
    return {
      laneH,
      laneY: TL.height - laneH - 4,
      rulerH: 14,
      waveTop: 16,
      waveBottom: TL.height - laneH - 8,
    };
  }

  function timeToX(time) {
    return ((Number(time) - TL.viewStart) / Math.max(1e-6, TL.viewSpan)) * TL.width;
  }

  function xToTime(x) {
    return TL.viewStart + (x / Math.max(1, TL.width)) * TL.viewSpan;
  }

  function schedule() {
    if (!TL.canvas || TL.raf) return;
    TL.raf = requestAnimationFrame(() => {
      TL.raf = 0;
      draw();
    });
  }

  function applyView(start, span) {
    if (!(TL.duration > 0)) return;
    const minSpan = Math.min(TL.duration, 1);
    span = clamp(span, minSpan, TL.duration);
    start = clamp(start, 0, Math.max(0, TL.duration - span));
    TL.viewStart = start;
    TL.viewSpan = span;
    schedule();
  }

  function fit() {
    if (!(TL.duration > 0)) return;
    applyView(0, TL.duration);
  }

  function zoomAt(factor, time, fraction) {
    if (!(TL.duration > 0)) return;
    const minSpan = Math.min(TL.duration, 1);
    const span = clamp(TL.viewSpan / factor, minSpan, TL.duration);
    const start = clamp(time - fraction * span, 0, Math.max(0, TL.duration - span));
    applyView(start, span);
  }

  function zoomBy(factor) {
    if (!(TL.duration > 0)) return;
    const playhead = getTime();
    const inside = playhead >= TL.viewStart && playhead <= TL.viewStart + TL.viewSpan;
    const anchor = inside ? playhead : TL.viewStart + TL.viewSpan / 2;
    const fraction = inside ? (playhead - TL.viewStart) / Math.max(1e-6, TL.viewSpan) : 0.5;
    zoomAt(factor, anchor, fraction);
  }

  function ensureTime(a, b) {
    if (!(TL.duration > 0) || TL.viewSpan >= TL.duration - 0.002) return;
    const start = Number(a) || 0;
    const end = Number(b) || start;
    const viewEnd = TL.viewStart + TL.viewSpan;
    if (start >= TL.viewStart && end <= viewEnd) return;
    let next = start - TL.viewSpan * 0.1;
    if (end > next + TL.viewSpan) next = end - TL.viewSpan * 0.9;
    TL.viewStart = clamp(next, 0, Math.max(0, TL.duration - TL.viewSpan));
    schedule();
  }

  function setDuration(duration) {
    const dur = Number(duration);
    if (!(dur > 0) || !Number.isFinite(dur)) return;
    const wasFit = !TL.duration || Math.abs(TL.viewSpan - TL.duration) < 0.002;
    TL.duration = dur;
    if (wasFit) {
      TL.viewStart = 0;
      TL.viewSpan = dur;
    } else {
      const minSpan = Math.min(dur, 1);
      TL.viewSpan = clamp(TL.viewSpan, minSpan, dur);
      TL.viewStart = clamp(TL.viewStart, 0, Math.max(0, dur - TL.viewSpan));
    }
    schedule();
  }

  function attach(path, info) {
    TL.token += 1;
    TL.peaks = null;
    TL.peakRate = 100;
    TL.loading = false;
    TL.error = '';
    TL.noAudio = false;
    TL.hover = -1;
    TL.drag = null;
    TL.duration = Number((info && info.duration) || 0);
    TL.viewStart = 0;
    TL.viewSpan = TL.duration;
    if (!path || !(TL.duration > 0)) {
      setEmpty('timeline.empty', true);
      schedule();
      return;
    }
    if (info && info.has_audio === false) {
      TL.noAudio = true;
      setEmpty('timeline.empty', false);
      schedule();
      return;
    }
    TL.loading = true;
    setEmpty('timeline.loading', true);
    schedule();
    const token = TL.token;
    fetch('/api/waveform?path=' + encodeURIComponent(path) + '&rate=100')
      .then((r) => r.json())
      .then((data) => {
        if (token !== TL.token) return;
        TL.loading = false;
        if (!data || !data.ok) {
          TL.error = (data && data.error) || 'waveform failed';
          TL.peaks = null;
        } else {
          const bin = atob(data.peaks || '');
          const peaks = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) peaks[i] = bin.charCodeAt(i);
          TL.peaks = peaks;
          TL.peakRate = Number(data.rate) || 100;
          TL.error = '';
        }
        setEmpty('timeline.empty', false);
        schedule();
      })
      .catch((err) => {
        if (token !== TL.token) return;
        TL.loading = false;
        TL.error = String(err || 'waveform failed');
        TL.peaks = null;
        setEmpty('timeline.empty', false);
        schedule();
      });
  }

  function pointerPoint(e) {
    const rect = TL.canvas.getBoundingClientRect();
    return {
      x: (e.clientX - rect.left) * (TL.width / Math.max(1, rect.width)),
      y: (e.clientY - rect.top) * (TL.height / Math.max(1, rect.height)),
    };
  }

  function hitTest(x, y) {
    const { laneY, laneH } = layout();
    if (y < laneY - 2 || y > TL.height) return null;
    const cues = getCues();
    for (let i = cues.length - 1; i >= 0; i--) {
      const c = cues[i];
      const x1 = timeToX(c.start);
      const x2 = timeToX(c.end);
      if (x < x1 - 3 || x > x2 + 3) continue;
      const width = Math.max(1, x2 - x1);
      const edge = Math.min(7, Math.max(3, width * 0.25));
      let mode = 'move';
      if (x <= x1 + edge) mode = 'start';
      else if (x >= x2 - edge) mode = 'end';
      return { i, cue: c, mode };
    }
    return null;
  }

  function updateHover(point) {
    const hit = hitTest(point.x, point.y);
    const index = hit ? hit.i : -1;
    if (TL.canvas) {
      TL.canvas.style.cursor = hit ? (hit.mode === 'move' ? 'grab' : 'ew-resize') : 'crosshair';
    }
    if (index !== TL.hover) {
      TL.hover = index;
      schedule();
    }
  }

  function onPointerDown(e) {
    if (!(TL.duration > 0) || (e.button !== undefined && e.button !== 0)) return;
    const point = pointerPoint(e);
    const hit = hitTest(point.x, point.y);
    try { TL.canvas.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    if (hit) {
      if (TL.cbs.selectCue) TL.cbs.selectCue(hit.i, false);
      TL.hover = hit.i;
      TL.drag = {
        kind: 'cue',
        cue: hit.cue,
        index: hit.i,
        mode: hit.mode,
        x0: point.x,
        origStart: Number(hit.cue.start),
        origEnd: Number(hit.cue.end),
        moved: false,
        pointerId: e.pointerId,
      };
      TL.canvas.style.cursor = hit.mode === 'move' ? 'grabbing' : 'ew-resize';
      e.preventDefault();
      schedule();
      return;
    }
    TL.drag = {
      kind: 'empty',
      x0: point.x,
      origViewStart: TL.viewStart,
      moved: false,
      pointerId: e.pointerId,
    };
    e.preventDefault();
  }

  function onPointerMove(e) {
    if (!(TL.duration > 0)) return;
    const point = pointerPoint(e);
    const drag = TL.drag;
    if (!drag) {
      updateHover(point);
      return;
    }
    if (drag.pointerId !== e.pointerId) return;
    const dx = point.x - drag.x0;
    if (drag.kind === 'cue') {
      if (!drag.moved && Math.abs(dx) < 3) return;
      if (!drag.moved) {
        drag.moved = true;
        if (TL.cbs.snapshot) TL.cbs.snapshot();
      }
      const seconds = dx / Math.max(1, TL.width) * TL.viewSpan;
      const c = drag.cue;
      if (drag.mode === 'move') {
        const keep = drag.origEnd - drag.origStart;
        const next = clamp(drag.origStart + seconds, 0, Math.max(0, TL.duration - keep));
        c.start = round3(next);
        c.end = round3(next + keep);
      } else {
        const minKeep = Math.min(0.06, Math.max(0.01, (drag.origEnd - drag.origStart) * 0.5));
        if (drag.mode === 'start') {
          c.start = round3(clamp(drag.origStart + seconds, 0, drag.origEnd - minKeep));
        } else {
          c.end = round3(clamp(drag.origEnd + seconds, drag.origStart + minKeep, TL.duration));
        }
      }
      TL.canvas.style.cursor = drag.mode === 'move' ? 'grabbing' : 'ew-resize';
      schedule();
      return;
    }
    if (Math.abs(dx) < 4) return;
    drag.moved = true;
    if (TL.viewSpan < TL.duration - 0.002) {
      TL.viewStart = clamp(
        drag.origViewStart - dx / Math.max(1, TL.width) * TL.viewSpan,
        0,
        Math.max(0, TL.duration - TL.viewSpan),
      );
      schedule();
    }
  }

  function onPointerUp(e) {
    const drag = TL.drag;
    if (!drag) return;
    if (drag.pointerId !== e.pointerId) return;
    TL.drag = null;
    try { TL.canvas.releasePointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    const point = pointerPoint(e);
    if (drag.kind === 'cue') {
      if (drag.moved) {
        if (TL.cbs.commitCue) TL.cbs.commitCue(drag.cue);
      } else if (TL.cbs.seekTo) {
        TL.cbs.seekTo(clamp(xToTime(point.x), 0, Math.max(0, TL.duration - 0.05)));
      }
      TL.canvas.style.cursor = 'crosshair';
      schedule();
      return;
    }
    if (!drag.moved && TL.cbs.seekTo) {
      TL.cbs.seekTo(clamp(xToTime(point.x), 0, Math.max(0, TL.duration - 0.05)));
    }
    schedule();
  }

  function onWheel(e) {
    if (!(TL.duration > 0)) return;
    e.preventDefault();
    const point = pointerPoint(e);
    const raw = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
    if (e.shiftKey) {
      const delta = e.deltaX || raw;
      TL.viewStart = clamp(
        TL.viewStart + delta / Math.max(1, TL.width) * TL.viewSpan,
        0,
        Math.max(0, TL.duration - TL.viewSpan),
      );
      schedule();
      return;
    }
    const factor = clamp(Math.exp(-raw * 0.0015), 0.5, 2);
    zoomAt(factor, xToTime(point.x), clamp(point.x / Math.max(1, TL.width), 0, 1));
  }

  function followPlayhead() {
    if (!(TL.duration > 0) || TL.drag || !isPlaying()) return;
    if (TL.viewSpan >= TL.duration - 0.002) return;
    const time = getTime();
    if (time < TL.viewStart || time > TL.viewStart + TL.viewSpan) {
      TL.viewStart = clamp(time - TL.viewSpan * 0.1, 0, Math.max(0, TL.duration - TL.viewSpan));
    }
  }

  function roundedRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  function chooseStep(span, width) {
    const target = Math.max(2, Math.floor(width / 90));
    const raw = span / target;
    const steps = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400, 28800, 86400];
    for (const step of steps) if (step >= raw) return step;
    return steps[steps.length - 1];
  }

  function tickLabel(t) {
    const total = Math.max(0, Math.round(t));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    const ss = String(s).padStart(2, '0');
    return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
  }

  function draw() {
    if (!TL.ctx || !TL.canvas) return;
    resize();
    const w = TL.width;
    const h = TL.height;
    const ctx = TL.ctx;
    ctx.setTransform(TL.dpr, 0, 0, TL.dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    followPlayhead();
    const P = palette();
    const lay = layout();
    const mid = (lay.waveTop + lay.waveBottom) / 2;
    const maxHalf = Math.max(3, (lay.waveBottom - lay.waveTop) / 2);

    if (!(TL.duration > 0)) return;

    // waveform baseline
    ctx.save();
    ctx.strokeStyle = P.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, mid);
    ctx.lineTo(w, mid);
    ctx.stroke();
    ctx.restore();

    // waveform envelope
    if (TL.peaks && TL.peaks.length) {
      const gradient = ctx.createLinearGradient(0, lay.waveTop, 0, lay.waveBottom);
      gradient.addColorStop(0, P.accent2);
      gradient.addColorStop(1, P.accent);
      ctx.save();
      ctx.fillStyle = gradient;
      ctx.globalAlpha = 0.72;
      const peaks = TL.peaks;
      const len = peaks.length;
      const rate = TL.peakRate;
      const span = TL.viewSpan;
      const cols = Math.ceil(w);
      for (let x = 0; x < cols; x++) {
        const a = Math.floor((TL.viewStart + x / w * span) * rate);
        const b = Math.ceil((TL.viewStart + (x + 1) / w * span) * rate);
        const i0 = Math.max(0, a);
        const i1 = Math.min(len, Math.max(i0 + 1, b));
        let peak = 0;
        for (let i = i0; i < i1; i++) {
          const v = peaks[i];
          if (v > peak) peak = v;
        }
        if (!peak) continue;
        const amp = (peak / 255) * maxHalf;
        ctx.fillRect(x, mid - amp, 1, amp * 2);
      }
      ctx.restore();
    }

    // ruler
    ctx.save();
    ctx.font = '10px "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif';
    ctx.fillStyle = P.dim;
    ctx.strokeStyle = P.lineStrong;
    ctx.lineWidth = 1;
    ctx.textBaseline = 'middle';
    const step = chooseStep(TL.viewSpan, w);
    const first = Math.ceil(TL.viewStart / step) * step;
    for (let time = first; time <= TL.viewStart + TL.viewSpan + 1e-6; time += step) {
      const x = timeToX(time);
      if (x < -1 || x > w + 1) continue;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, 6);
      ctx.stroke();
      const label = tickLabel(time);
      ctx.textAlign = x > w - 48 ? 'right' : 'left';
      ctx.fillText(label, x + (x > w - 48 ? -4 : 4), 9);
    }
    ctx.restore();

    // cue lane
    ctx.save();
    ctx.fillStyle = P.line;
    ctx.globalAlpha = 0.8;
    ctx.fillRect(0, lay.laneY - 2, w, 1);
    ctx.restore();

    const cues = getCues();
    const active = getActive();
    const selected = getSelected();
    for (let i = 0; i < cues.length; i++) {
      const c = cues[i];
      const x1 = timeToX(c.start);
      const x2 = timeToX(c.end);
      if (x2 < -2 || x1 > w + 2) continue;
      const bx = Math.max(-1, x1);
      const bw = Math.max(2, Math.min(w + 1, x2) - bx);
      const low = TL.cbs.isLow ? TL.cbs.isLow(c) : false;
      let fill = P.accent;
      let stroke = P.accent;
      let fillAlpha = 0.15;
      let strokeAlpha = 0.40;
      if (i === active) {
        fillAlpha = 0.34;
        strokeAlpha = 0.95;
      } else if (selected && selected.has(i)) {
        fill = P.accent2;
        stroke = P.accent2;
        fillAlpha = 0.22;
        strokeAlpha = 0.82;
      } else if (low) {
        fill = P.warn;
        stroke = P.warn;
        fillAlpha = 0.16;
        strokeAlpha = 0.62;
      }
      if (i === TL.hover) strokeAlpha = Math.max(strokeAlpha, 0.85);
      ctx.save();
      ctx.globalAlpha = fillAlpha;
      ctx.fillStyle = fill;
      roundedRect(ctx, bx, lay.laneY, bw, lay.laneH, 4);
      ctx.fill();
      ctx.globalAlpha = strokeAlpha;
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.restore();
      const label = String(c.text || '').replace(/\s+/g, ' ').trim();
      if (label && bw > 34) {
        ctx.save();
        roundedRect(ctx, bx + 1, lay.laneY + 1, Math.max(1, bw - 2), lay.laneH - 2, 3);
        ctx.clip();
        ctx.font = '10px "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif';
        ctx.fillStyle = P.text;
        ctx.globalAlpha = 0.92;
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, bx + 6, lay.laneY + lay.laneH / 2 + 0.5);
        ctx.restore();
      }
    }

    // playhead
    const time = getTime();
    if (time >= TL.viewStart && time <= TL.viewStart + TL.viewSpan) {
      const x = timeToX(time);
      ctx.save();
      ctx.strokeStyle = P.accent;
      ctx.fillStyle = P.accent;
      ctx.lineWidth = 1.5;
      ctx.globalAlpha = 0.95;
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(x - 4, 0);
      ctx.lineTo(x + 4, 0);
      ctx.lineTo(x, 6);
      ctx.closePath();
      ctx.fill();
      ctx.restore();
    }

    // Explain why there is no waveform (keeping cue blocks usable).
    if (!TL.peaks && !TL.loading) {
      const message = TL.noAudio ? t('timeline.noAudio') : t('timeline.error');
      ctx.save();
      ctx.font = '11px "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif';
      ctx.fillStyle = P.dim2;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(message, w / 2, mid);
      ctx.restore();
    }
  }

  function init(callbacks) {
    if (TL.canvas) return;
    TL.cbs = callbacks || {};
    TL.canvas = document.getElementById('timelineCanvas');
    TL.body = document.getElementById('timelineBody');
    TL.empty = document.getElementById('timelineEmpty');
    if (!TL.canvas || !TL.body) return;
    TL.ctx = TL.canvas.getContext('2d');
    TL.canvas.addEventListener('pointerdown', onPointerDown);
    TL.canvas.addEventListener('pointermove', onPointerMove);
    TL.canvas.addEventListener('pointerup', onPointerUp);
    TL.canvas.addEventListener('pointercancel', onPointerUp);
    TL.canvas.addEventListener('pointerleave', () => {
      if (TL.drag) return;
      TL.hover = -1;
      TL.canvas.style.cursor = 'crosshair';
      schedule();
    });
    TL.canvas.addEventListener('wheel', onWheel, { passive: false });
    const zoomIn = document.getElementById('tlZoomIn');
    const zoomOut = document.getElementById('tlZoomOut');
    const zoomFit = document.getElementById('tlZoomFit');
    if (zoomIn) zoomIn.addEventListener('click', () => zoomBy(1.5));
    if (zoomOut) zoomOut.addEventListener('click', () => zoomBy(1 / 1.5));
    if (zoomFit) zoomFit.addEventListener('click', fit);
    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(() => { resize(); schedule(); }).observe(TL.body);
    }
    if (typeof MutationObserver !== 'undefined') {
      new MutationObserver(() => schedule()).observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['data-theme'],
      });
    }
    resize();
    setEmpty('timeline.empty', true);
    schedule();
  }

  function state() {
    return {
      duration: TL.duration,
      peaks: TL.peaks ? TL.peaks.length : 0,
      loading: TL.loading,
      error: TL.error,
      noAudio: TL.noAudio,
      viewStart: TL.viewStart,
      viewSpan: TL.viewSpan,
      width: TL.width,
      height: TL.height,
      hover: TL.hover,
      dragging: TL.drag ? TL.drag.kind : '',
    };
  }

  return { init, attach, setDuration, schedule, ensureTime, zoomBy, fit, state };
})();
