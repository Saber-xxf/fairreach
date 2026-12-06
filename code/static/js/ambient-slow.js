(() => {
  const SPEED = 0.5;
  const canvas = document.getElementById('ambient-canvas');
  if (!canvas) return;
  const context = canvas.getContext('2d', { alpha: true });
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const compact = window.matchMedia('(max-width: 700px)');
  let width = 0;
  let height = 0;
  let particles = [];
  let animationFrame = 0;
  let lastFrame = 0;
  let previousTime = 0;
  let simulationTime = 0;

  const makeParticle = (index, count) => ({
    x: Math.random() * width,
    y: Math.random() * height,
    vx: (Math.random() - 0.5) * 40,
    vy: (Math.random() - 0.5) * 28,
    phase: Math.random() * Math.PI * 2,
    amplitude: 28 + Math.random() * 42,
    radius: index % 8 === 0 ? 7 + Math.random() * 1.5 : 4 + Math.random() * 2,
    warm: index % 4 === 0,
    alpha: 0.78 + Math.random() * 0.22,
    drift: 0.12 + (index % count) * 0.003,
  });

  const resize = () => {
    width = window.innerWidth;
    height = window.innerHeight;
    const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    const count = compact.matches ? 26 : Math.min(54, Math.round(width / 28));
    particles = Array.from({ length: count }, (_, index) => makeParticle(index, count));
    draw(simulationTime, 0);
  };

  const position = (particle, time) => ({
    x: particle.x + Math.sin(time * particle.drift + particle.phase) * particle.amplitude,
    y: particle.y + Math.cos(time * particle.drift * 0.8 + particle.phase) * particle.amplitude * 0.65,
  });

  function draw(time, delta) {
    context.clearRect(0, 0, width, height);
    const points = particles.map((particle) => {
      particle.x += particle.vx * delta;
      particle.y += particle.vy * delta;
      if (particle.x < -30) particle.x = width + 30;
      else if (particle.x > width + 30) particle.x = -30;
      if (particle.y < -30) particle.y = height + 30;
      else if (particle.y > height + 30) particle.y = -30;
      return position(particle, time);
    });
    context.lineWidth = 1.15;
    for (let i = 0; i < particles.length; i += 1) {
      for (let j = i + 1; j < particles.length; j += 1) {
        const pulse = Math.sin(time * 0.28 + i * 0.73 + j * 1.17);
        if (pulse < -0.1) continue;
        const a = points[i];
        const b = points[j];
        const distance = Math.hypot(a.x - b.x, a.y - b.y);
        if (distance > 260) continue;
        context.strokeStyle = `rgba(104, 231, 183, ${(1 - distance / 260) * (pulse + 0.1) * 0.8})`;
        context.beginPath();
        context.moveTo(a.x, a.y);
        context.lineTo(b.x, b.y);
        context.stroke();
      }
    }
    particles.forEach((particle, index) => {
      const point = points[index];
      const color = particle.warm ? '244, 181, 83' : '100, 246, 184';
      const halo = context.createRadialGradient(point.x, point.y, 0, point.x, point.y, particle.radius * 5);
      halo.addColorStop(0, `rgba(${color}, ${particle.alpha * 0.42})`);
      halo.addColorStop(0.3, `rgba(${color}, ${particle.alpha * 0.15})`);
      halo.addColorStop(1, `rgba(${color}, 0)`);
      context.fillStyle = halo;
      context.beginPath();
      context.arc(point.x, point.y, particle.radius * 5, 0, Math.PI * 2);
      context.fill();
      context.shadowBlur = 14;
      context.shadowColor = `rgba(${color}, .65)`;
      context.fillStyle = `rgba(${color}, ${particle.alpha})`;
      context.beginPath();
      context.arc(point.x, point.y, particle.radius, 0, Math.PI * 2);
      context.fill();
      context.shadowBlur = 0;
      if (particle.radius > 3.3) {
        context.strokeStyle = `rgba(${color}, .22)`;
        context.lineWidth = 0.7;
        context.beginPath();
        context.arc(point.x, point.y, particle.radius * 2.7, 0, Math.PI * 2);
        context.stroke();
      }
    });
  }

  const tick = (timestamp) => {
    animationFrame = 0;
    if (document.hidden || reducedMotion.matches) return;
    if (timestamp - lastFrame < 1000 / 30) {
      animationFrame = window.requestAnimationFrame(tick);
      return;
    }
    const delta = Math.min((timestamp - (previousTime || timestamp)) / 1000, 0.05);
    previousTime = timestamp;
    lastFrame = timestamp;
    simulationTime += delta * SPEED;
    draw(simulationTime, delta * SPEED);
    animationFrame = window.requestAnimationFrame(tick);
  };

  const syncPlayback = () => {
    if (animationFrame) window.cancelAnimationFrame(animationFrame);
    animationFrame = 0;
    previousTime = 0;
    if (document.hidden || reducedMotion.matches) {
      draw(simulationTime, 0);
      return;
    }
    animationFrame = window.requestAnimationFrame(tick);
  };

  window.addEventListener('resize', resize, { passive: true });
  document.addEventListener('visibilitychange', syncPlayback);
  reducedMotion.addEventListener('change', syncPlayback);
  compact.addEventListener('change', resize);
  resize();
  syncPlayback();
  window.__AMBIENT_STATE__ = () => ({
    speed: SPEED,
    simulationTime,
    particles: particles.length,
    running: Boolean(animationFrame),
    positions: particles.map((particle) => position(particle, simulationTime)),
  });
})();
