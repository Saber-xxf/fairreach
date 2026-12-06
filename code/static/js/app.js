(() => {
  const menuButton = document.querySelector('[data-menu-toggle]');
  const nav = document.querySelector('[data-nav]');
  if (menuButton && nav) {
    const closeMenu = () => {
      nav.classList.remove('open');
      menuButton.setAttribute('aria-expanded', 'false');
      menuButton.setAttribute('aria-label', '展开导航');
    };
    menuButton.addEventListener('click', () => {
      const open = nav.classList.toggle('open');
      menuButton.setAttribute('aria-expanded', String(open));
      menuButton.setAttribute('aria-label', open ? '收起导航' : '展开导航');
    });
    nav.addEventListener('click', () => closeMenu());
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') closeMenu();
    });
  }

  document.querySelectorAll('[data-toast-close]').forEach((button) => {
    button.addEventListener('click', () => button.closest('[data-toast]')?.remove());
  });
  window.setTimeout(() => {
    document.querySelectorAll('[data-toast]').forEach((toast) => toast.remove());
  }, 7000);

  const reportDialog = document.getElementById('report-dialog');
  const closeDialog = (dialog) => {
    if (dialog?.open) dialog.close();
  };
  document.addEventListener('click', (event) => {
    const reportButton = event.target.closest('[data-report-id]');
    if (reportButton && reportDialog) {
      reportDialog.querySelector('[data-report-post-id]').value = reportButton.dataset.reportId;
      reportDialog.showModal();
    }
    const closeButton = event.target.closest('[data-dialog-close]');
    if (closeButton) closeDialog(closeButton.closest('dialog'));
  });
  document.querySelectorAll('dialog').forEach((dialog) => {
    dialog.addEventListener('click', (event) => {
      const rect = dialog.getBoundingClientRect();
      const inside = event.clientX >= rect.left && event.clientX <= rect.right && event.clientY >= rect.top && event.clientY <= rect.bottom;
      if (!inside) closeDialog(dialog);
    });
  });
  if (window.matchMedia('(hover: hover) and (pointer: fine)').matches) {
    document.querySelectorAll('[data-hover-card]').forEach((card) => {
      let frame = 0;
      let pointerX = 0;
      let pointerY = 0;
      card.addEventListener('pointermove', (event) => {
        const rect = card.getBoundingClientRect();
        pointerX = event.clientX - rect.left;
        pointerY = event.clientY - rect.top;
        if (frame) return;
        frame = window.requestAnimationFrame(() => {
          card.style.setProperty('--hover-x', `${pointerX}px`);
          card.style.setProperty('--hover-y', `${pointerY}px`);
          frame = 0;
        });
      });
      card.addEventListener('pointerleave', () => {
        if (frame) window.cancelAnimationFrame(frame);
        frame = 0;
      });
    });
  }
})();
