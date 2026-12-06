(() => {
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const metrics = {
    ambientNodes: 0,
    dataNodes: 0,
    fps: 0,
    running: !reducedMotion.matches,
    hoveredId: null,
    pulseCount: 0,
    getPositions: () => [],
  };
  window.__fairreachParticles = metrics;

  const fitCanvas = (canvas) => {
    const rect = canvas.getBoundingClientRect();
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const width = Math.max(1, Math.round(rect.width * ratio));
    const height = Math.max(1, Math.round(rect.height * ratio));
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const context = canvas.getContext('2d');
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    return { context, width: rect.width, height: rect.height };
  };

  const canvas = document.getElementById('fairness-canvas');
  if (!canvas) return;
  const panel = canvas.closest('.network-panel');
  const stage = canvas.parentElement;
  const tooltip = document.getElementById('node-tooltip');
  const toggle = document.querySelector('[data-particle-toggle]');
  const scatterButton = document.querySelector('[data-particle-scatter]');
  const pointer = { x: 0, y: 0, active: false, trail: [] };
  let nodes = [];
  let links = [];
  let pulses = [];
  let sparks = [];
  let hovered = null;
  let paused = reducedMotion.matches;
  let animationFrame = 0;
  let lastFrame = 0;
  let simulationTime = 0;
  let fpsStart = performance.now();
  let fpsFrames = 0;
  let layoutWidth = 0;
  let layoutHeight = 0;

  const updateToggle = () => {
    if (!toggle) return;
    toggle.textContent = paused ? '播放粒子' : '暂停粒子';
    toggle.setAttribute('aria-pressed', String(paused));
  };

  const relatedIds = () => {
    if (!hovered) return new Set();
    const related = new Set([hovered.id]);
    links.forEach((link) => {
      if (link.source === hovered.id) related.add(link.target);
      if (link.target === hovered.id) related.add(link.source);
    });
    return related;
  };

  const positionTooltip = (width, height) => {
    if (!tooltip || !hovered) return;
    const tooltipWidth = tooltip.offsetWidth || 210;
    const tooltipHeight = tooltip.offsetHeight || 140;
    const preferRight = hovered.x < width * 0.57;
    const x = Math.max(8, Math.min(width - tooltipWidth - 8,
      hovered.x + (preferRight ? 25 : -tooltipWidth - 25)));
    const y = Math.max(8, Math.min(height - tooltipHeight - 8, hovered.y - tooltipHeight / 2));
    tooltip.style.transform = `translate3d(${Math.round(x)}px, ${Math.round(y)}px, 0)`;
  };

  const showTooltip = (node, width, height) => {
    if (!tooltip) return;
    tooltip.querySelector('[data-tooltip-title]').textContent = node.label;
    tooltip.querySelector('[data-tooltip-pool]').textContent = node.pool === 'explore' ? '新人探索' : '主推荐';
    tooltip.querySelector('[data-tooltip-pool]').className = `tooltip-pool ${node.pool}`;
    tooltip.querySelector('[data-tooltip-impressions]').textContent = node.impressions.toLocaleString('zh-CN');
    tooltip.querySelector('[data-tooltip-clicks]').textContent = node.clicks.toLocaleString('zh-CN');
    tooltip.querySelector('[data-tooltip-link]').href = node.detail_url;
    tooltip.hidden = false;
    positionTooltip(width, height);
  };

  const clearHover = () => {
    hovered = null;
    metrics.hoveredId = null;
    canvas.style.cursor = 'crosshair';
    if (tooltip) tooltip.hidden = true;
    if (paused) draw(performance.now(), true);
  };

  const updatePointer = (event) => {
    const rect = canvas.getBoundingClientRect();
    pointer.x = event.clientX - rect.left;
    pointer.y = event.clientY - rect.top;
    pointer.active = true;
    panel?.style.setProperty('--pointer-x', `${(pointer.x / rect.width) * 100}%`);
    panel?.style.setProperty('--pointer-y', `${((event.clientY - panel.getBoundingClientRect().top) / panel.offsetHeight) * 100}%`);
    if (!reducedMotion.matches) {
      pointer.trail.push({ x: pointer.x, y: pointer.y, life: 1 });
      if (pointer.trail.length > 18) pointer.trail.shift();
    }
    let closest = null;
    let closestDistance = Infinity;
    nodes.forEach((node) => {
      const distance = Math.hypot(pointer.x - node.x, pointer.y - node.y);
      if (distance < Math.max(23, node.radius + 13) && distance < closestDistance) {
        closest = node;
        closestDistance = distance;
      }
    });
    if (hovered?.id !== closest?.id) {
      hovered = closest;
      metrics.hoveredId = hovered?.id || null;
    }
    canvas.style.cursor = hovered ? 'pointer' : 'crosshair';
    if (hovered) showTooltip(hovered, rect.width, rect.height);
    else if (tooltip) tooltip.hidden = true;
    if (paused) draw(performance.now(), true);
  };

  const emitPulse = (x, y, color = '121,242,192') => {
    pulses.push({ x, y, radius: 4, life: 1, color });
    metrics.pulseCount += 1;
    if (!reducedMotion.matches) {
      nodes.forEach((node) => {
        const dx = node.x - x;
        const dy = node.y - y;
        const distance = Math.max(12, Math.hypot(dx, dy));
        if (distance < 190) {
          const force = (1 - distance / 190) * 2.4;
          node.vx += (dx / distance) * force;
          node.vy += (dy / distance) * force;
        }
      });
      for (let index = 0; index < 18; index += 1) {
        const angle = index * Math.PI * 2 / 18 + Math.random() * 0.18;
        const speed = 0.5 + Math.random() * 1.8;
        sparks.push({ x, y, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed, life: 1, color });
      }
    }
    if (paused) draw(performance.now(), true);
  };

  const scatter = () => {
    const { width, height } = fitCanvas(canvas);
    layoutWidth = width;
    layoutHeight = height;
    const offset = Math.random() * Math.PI * 2;
    nodes.forEach((node, index) => {
      const angle = offset + index * Math.PI * 2 / Math.max(nodes.length, 1);
      const radiusX = Math.max(50, width * (width < 430 ? 0.39 : 0.37));
      const radiusY = height * 0.33;
      node.baseAngle = angle;
      node.targetX = width / 2 + Math.cos(angle) * radiusX;
      node.targetY = height / 2 + Math.sin(angle) * radiusY;
      node.x = node.targetX + Math.cos(angle + 0.8) * 20;
      node.y = node.targetY + Math.sin(angle + 0.8) * 20;
      node.vx = -Math.sin(angle) * 0.25;
      node.vy = Math.cos(angle) * 0.25;
      node.trail = [];
    });
    emitPulse(width / 2, height / 2);
    if (paused) draw(performance.now(), true);
  };

  const separateNodes = (width, height) => {
    for (let pass = 0; pass < 3; pass += 1) {
      for (let index = 0; index < nodes.length; index += 1) {
        const node = nodes[index];
        for (let next = index + 1; next < nodes.length; next += 1) {
          const other = nodes[next];
          let dx = other.x - node.x;
          let dy = other.y - node.y;
          let distance = Math.hypot(dx, dy);
          const minimum = node.radius + other.radius + 20;
          if (distance >= minimum) continue;
          if (distance < 0.01) {
            dx = Math.cos(index + next);
            dy = Math.sin(index + next);
            distance = 1;
          }
          const correction = (minimum - distance) * 0.51;
          const nx = dx / distance;
          const ny = dy / distance;
          node.x -= nx * correction;
          node.y -= ny * correction;
          other.x += nx * correction;
          other.y += ny * correction;
          node.vx -= nx * 0.06;
          node.vy -= ny * 0.06;
          other.vx += nx * 0.06;
          other.vy += ny * 0.06;
        }
        const margin = node.radius + 14;
        node.x = Math.max(margin, Math.min(width - margin, node.x));
        node.y = Math.max(margin, Math.min(height - margin, node.y));
      }
    }
  };

  function draw(time = 0, single = false) {
    if (!single && time - lastFrame < 33) {
      if (!paused) animationFrame = requestAnimationFrame(draw);
      return;
    }
    const elapsed = Math.min(50, Math.max(0, time - lastFrame));
    const step = Math.min(2, elapsed / 16.667 || 1);
    lastFrame = time;
    const { context, width, height } = fitCanvas(canvas);
    if (Math.abs(width - layoutWidth) > 2 || Math.abs(height - layoutHeight) > 2) {
      layoutWidth = width;
      layoutHeight = height;
      if (nodes.length) scatter();
    }
    context.clearRect(0, 0, width, height);
    const byId = new Map(nodes.map((node) => [node.id, node]));
    const highlighted = relatedIds();

    if (!paused && !single && !reducedMotion.matches) {
      simulationTime += elapsed;
      const radiusX = Math.max(50, width * (width < 430 ? 0.39 : 0.37));
      const radiusY = height * 0.33;
      nodes.forEach((node, index) => {
        const isHovered = hovered?.id === node.id;
        if (!isHovered) {
          const angle = node.baseAngle + simulationTime * 0.00016;
          node.targetX = width / 2 + Math.cos(angle) * radiusX;
          node.targetY = height / 2 + Math.sin(angle) * radiusY;
        }
        const driftX = isHovered ? 0 : Math.sin(simulationTime * 0.001 + index * 1.7) * 2;
        const driftY = isHovered ? 0 : Math.cos(simulationTime * 0.0009 + index * 1.3) * 2;
        node.vx += (node.targetX + driftX - node.x) * (isHovered ? 0.02 : 0.012) * step;
        node.vy += (node.targetY + driftY - node.y) * (isHovered ? 0.02 : 0.012) * step;
        if (pointer.active && !isHovered) {
          const dx = node.x - pointer.x;
          const dy = node.y - pointer.y;
          const distance = Math.max(1, Math.hypot(dx, dy));
          if (distance < 58) {
            const force = Math.pow(1 - distance / 58, 2) * 0.16 * step;
            node.vx += (dx / distance) * force;
            node.vy += (dy / distance) * force;
          }
        }
        const damping = Math.pow(0.9, step);
        node.vx *= damping;
        node.vy *= damping;
        const speed = Math.hypot(node.vx, node.vy);
        if (speed > 2.2) {
          node.vx = node.vx / speed * 2.2;
          node.vy = node.vy / speed * 2.2;
        }
        node.x += node.vx * step;
        node.y += node.vy * step;
      });
      separateNodes(width, height);
      nodes.forEach((node) => {
        node.trail.push({ x: node.x, y: node.y });
        if (node.trail.length > 14) node.trail.shift();
      });
      pointer.trail.forEach((point) => { point.life -= 0.065 * step; });
      pointer.trail = pointer.trail.filter((point) => point.life > 0);
      pulses.forEach((pulse) => { pulse.radius += 2.8 * step; pulse.life -= 0.025 * step; });
      pulses = pulses.filter((pulse) => pulse.life > 0);
      sparks.forEach((spark) => {
        spark.x += spark.vx * step;
        spark.y += spark.vy * step;
        spark.vx *= 0.97;
        spark.vy *= 0.97;
        spark.life -= 0.025 * step;
      });
      sparks = sparks.filter((spark) => spark.life > 0);
    }

    const halo = context.createRadialGradient(width / 2, height / 2, 0, width / 2, height / 2, Math.min(width, height) * 0.46);
    halo.addColorStop(0, 'rgba(91,236,181,.045)');
    halo.addColorStop(0.55, 'rgba(91,236,181,.012)');
    halo.addColorStop(1, 'rgba(91,236,181,0)');
    context.fillStyle = halo;
    context.fillRect(0, 0, width, height);

    if (pointer.active && !reducedMotion.matches) {
      const light = context.createRadialGradient(pointer.x, pointer.y, 0, pointer.x, pointer.y, 105);
      light.addColorStop(0, 'rgba(121,242,192,.085)');
      light.addColorStop(1, 'rgba(121,242,192,0)');
      context.fillStyle = light;
      context.fillRect(pointer.x - 105, pointer.y - 105, 210, 210);
    }

    links.forEach((link, index) => {
      const source = byId.get(link.source);
      const target = byId.get(link.target);
      if (!source || !target) return;
      const active = hovered && highlighted.has(source.id) && highlighted.has(target.id) &&
        (link.source === hovered.id || link.target === hovered.id);
      const opacity = hovered ? (active ? 0.7 : 0.035) : 0.17;
      const gradient = context.createLinearGradient(source.x, source.y, target.x, target.y);
      gradient.addColorStop(0, `rgba(121,242,192,${opacity})`);
      gradient.addColorStop(1, `rgba(255,191,105,${opacity})`);
      context.strokeStyle = gradient;
      context.lineWidth = active ? 1.8 : 0.8;
      context.shadowColor = active ? 'rgba(121,242,192,.45)' : 'transparent';
      context.shadowBlur = active ? 8 : 0;
      context.beginPath();
      context.moveTo(source.x, source.y);
      context.lineTo(target.x, target.y);
      context.stroke();
      context.shadowBlur = 0;
      if (!paused && !reducedMotion.matches) {
        const progress = (time * 0.00012 + index * 0.17) % 1;
        const x = source.x + (target.x - source.x) * progress;
        const y = source.y + (target.y - source.y) * progress;
        context.fillStyle = `rgba(225,255,242,${hovered && !active ? 0.1 : 0.85})`;
        context.shadowColor = '#79f2c0';
        context.shadowBlur = 7;
        context.beginPath();
        context.arc(x, y, active ? 2.1 : 1.4, 0, Math.PI * 2);
        context.fill();
        context.shadowBlur = 0;
      }
    });

    pointer.trail.forEach((point, index) => {
      if (index === 0) return;
      const previous = pointer.trail[index - 1];
      context.strokeStyle = `rgba(157,255,213,${point.life * 0.32})`;
      context.lineWidth = point.life * 2;
      context.beginPath();
      context.moveTo(previous.x, previous.y);
      context.lineTo(point.x, point.y);
      context.stroke();
    });

    nodes.forEach((node, index) => {
      const color = node.pool === 'explore' ? '255,191,105' : '121,242,192';
      const isHovered = hovered?.id === node.id;
      const isRelated = !hovered || highlighted.has(node.id);
      const opacity = isRelated ? 1 : 0.16;
      if (node.trail.length > 1 && isRelated) {
        node.trail.forEach((point, trailIndex) => {
          const trailOpacity = (trailIndex / node.trail.length) * 0.12 * opacity;
          context.fillStyle = `rgba(${color},${trailOpacity})`;
          context.beginPath();
          context.arc(point.x, point.y, node.radius * (0.25 + trailIndex / node.trail.length * 0.55), 0, Math.PI * 2);
          context.fill();
        });
      }
      const pulse = reducedMotion.matches ? 0 : Math.sin(time * 0.002 + index) * 1.2;
      const radius = node.radius * (isHovered ? 1.35 : 1);
      context.globalAlpha = opacity;
      context.shadowColor = `rgba(${color},.85)`;
      context.shadowBlur = isHovered ? 28 : 14;
      context.fillStyle = `rgba(${color},${isHovered ? 0.28 : 0.16})`;
      context.beginPath();
      context.arc(node.x, node.y, radius + 7 + pulse, 0, Math.PI * 2);
      context.fill();
      const core = context.createRadialGradient(node.x - radius * 0.3, node.y - radius * 0.35, 0, node.x, node.y, radius);
      core.addColorStop(0, `rgba(238,255,247,${isHovered ? 1 : 0.8})`);
      core.addColorStop(0.28, `rgba(${color},1)`);
      core.addColorStop(1, `rgba(${color},.58)`);
      context.fillStyle = core;
      context.beginPath();
      context.arc(node.x, node.y, radius, 0, Math.PI * 2);
      context.fill();
      context.shadowBlur = 0;
      context.strokeStyle = `rgba(${color},${isHovered ? 0.95 : 0.38})`;
      context.lineWidth = isHovered ? 1.5 : 1;
      context.beginPath();
      context.arc(node.x, node.y, radius + 9 + (isHovered ? pulse : 0), 0, Math.PI * 2);
      context.stroke();
      if (isHovered) {
        context.setLineDash([3, 6]);
        context.lineDashOffset = -time * 0.015;
        context.beginPath();
        context.arc(node.x, node.y, radius + 18, 0, Math.PI * 2);
        context.stroke();
        context.setLineDash([]);
        const cross = radius + 24;
        context.beginPath();
        context.moveTo(node.x - cross, node.y); context.lineTo(node.x - cross + 7, node.y);
        context.moveTo(node.x + cross - 7, node.y); context.lineTo(node.x + cross, node.y);
        context.moveTo(node.x, node.y - cross); context.lineTo(node.x, node.y - cross + 7);
        context.moveTo(node.x, node.y + cross - 7); context.lineTo(node.x, node.y + cross);
        context.stroke();
      }
      context.globalAlpha = 1;
    });

    pulses.forEach((pulse) => {
      context.strokeStyle = `rgba(${pulse.color},${pulse.life * 0.65})`;
      context.lineWidth = 1.5;
      context.beginPath();
      context.arc(pulse.x, pulse.y, pulse.radius, 0, Math.PI * 2);
      context.stroke();
      context.strokeStyle = `rgba(${pulse.color},${pulse.life * 0.15})`;
      context.lineWidth = 7;
      context.stroke();
    });
    sparks.forEach((spark) => {
      context.fillStyle = `rgba(${spark.color},${spark.life})`;
      context.fillRect(spark.x, spark.y, 1.5, 1.5);
    });

    if (hovered) positionTooltip(width, height);
    fpsFrames += 1;
    if (time - fpsStart > 1000) {
      metrics.fps = Math.round(fpsFrames * 1000 / (time - fpsStart));
      fpsFrames = 0;
      fpsStart = time;
    }
    if (!paused && !single && !document.hidden) animationFrame = requestAnimationFrame(draw);
  }

  metrics.getPositions = () => nodes.map((node) => ({
    id: node.id, x: node.x, y: node.y, radius: node.radius,
    targetX: node.targetX, targetY: node.targetY,
  }));

  fetch('/api/v1/visualization').then(async (response) => {
    if (!response.ok) throw new Error('visualization unavailable');
    return response.json();
  }).then((data) => {
    const maxImpressions = Math.max(...data.nodes.map((node) => node.impressions), 1);
    nodes = data.nodes.map((node) => ({
      ...node,
      radius: 3.5 + Math.sqrt(node.impressions / maxImpressions) * 7,
      x: 0, y: 0, vx: 0, vy: 0, trail: [],
    }));
    links = data.links;
    metrics.dataNodes = nodes.length;
    document.querySelectorAll('[data-viz-works]').forEach((node) => { node.textContent = data.stats.works; });
    document.querySelectorAll('[data-viz-impressions]').forEach((node) => { node.textContent = data.stats.impressions; });
    document.querySelectorAll('[data-viz-clicks]').forEach((node) => { node.textContent = data.stats.clicks; });
    document.querySelectorAll('[data-viz-creators]').forEach((node) => { node.textContent = data.stats.creators; });
    const alternative = document.getElementById('visualization-alternative');
    if (alternative) {
      const list = document.createElement('ul');
      data.nodes.forEach((node) => {
        const item = document.createElement('li');
        const link = document.createElement('a');
        link.href = node.detail_url;
        link.textContent = `${node.label}，${node.pool === 'explore' ? '新人探索' : '相关推荐'}，${node.impressions} 次展示，${node.clicks} 次跳转`;
        item.append(link);
        list.append(item);
      });
      alternative.append(list);
    }
    scatter();
    updateToggle();
    draw();
  }).catch(() => {
    if (toggle) toggle.textContent = '静态粒子模式';
    draw(performance.now(), true);
  });

  canvas.addEventListener('pointermove', updatePointer, { passive: true });
  canvas.addEventListener('pointerdown', (event) => {
    updatePointer(event);
    emitPulse(pointer.x, pointer.y, hovered?.pool === 'explore' ? '255,191,105' : '121,242,192');
  }, { passive: true });
  canvas.addEventListener('pointerleave', (event) => {
    if (event.pointerType !== 'touch' && !tooltip?.contains(event.relatedTarget)) {
      pointer.active = false;
      clearHover();
    }
  }, { passive: true });
  tooltip?.addEventListener('pointerleave', (event) => {
    if (event.relatedTarget !== canvas) clearHover();
  }, { passive: true });
  canvas.addEventListener('blur', clearHover);
  toggle?.addEventListener('click', () => {
    paused = !paused;
    metrics.running = !paused;
    updateToggle();
    cancelAnimationFrame(animationFrame);
    if (paused) draw(performance.now(), true);
    else draw();
  });
  scatterButton?.addEventListener('click', scatter);
  window.addEventListener('resize', () => { if (paused) draw(performance.now(), true); }, { passive: true });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && !paused) draw();
  });
})();
