/* ==========================================================================
   Vasool Hospital — Home page interactions
   - Mobile navigation drawer
   - Sticky header, scroll spy, back-to-top
   - Scroll reveal + animated statistics
   - Speciality filter (chips, speciality cards, quick finder)
   - Quick finder submits straight to the booking page (progressive GET form)
   ========================================================================== */

(() => {
  'use strict';

  const $ = (selector, scope = document) => scope.querySelector(selector);
  const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const pad = (value) => String(value).padStart(2, '0');
  const toISODate = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

  /* ------------------------------------------------------------------------
     Elements
     ------------------------------------------------------------------------ */
  const header = $('#siteHeader');
  const navToggle = $('.nav-toggle');
  const primaryNav = $('#primaryNav');
  const navBackdrop = $('.nav-backdrop');
  const navLinks = $$('.nav-link', primaryNav || document);
  const toTop = $('#toTop');
  const toast = $('#toast');

  const qbSpecialty = $('#qbSpecialty');
  const qbDoctor = $('#qbDoctor');
  const qbDate = $('#qbDate');
  const specialtyOptions = qbSpecialty ? $$('option', qbSpecialty) : [];
  const doctorOptions = qbDoctor ? $$('option', qbDoctor) : [];

  const doctorGrid = $('#doctorGrid');
  const doctorCards = $$('.doctor-card');
  const doctorCount = $('#doctorCount');
  const chipButtons = $$('.chip');
  const emptyState = $('#doctorEmpty');

  const getHeaderOffset = () => (header ? header.offsetHeight : 76) + 18;

  /* ------------------------------------------------------------------------
     Toast
     ------------------------------------------------------------------------ */
  let toastTimer = null;

  function showToast(message) {
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add('is-visible');
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove('is-visible'), 3600);
  }

  /* ------------------------------------------------------------------------
     Mobile navigation
     ------------------------------------------------------------------------ */
  function setNav(open) {
    if (!navToggle || !primaryNav) return;
    document.body.classList.toggle('nav-open', open);
    navToggle.classList.toggle('is-active', open);
    navToggle.setAttribute('aria-expanded', String(open));
    navToggle.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
    primaryNav.classList.toggle('is-open', open);
    if (navBackdrop) navBackdrop.classList.toggle('is-visible', open);

    if (open) {
      window.setTimeout(() => {
        const firstLink = $('.nav-link', primaryNav);
        if (firstLink) firstLink.focus({ preventScroll: true });
      }, 180);
    }
  }

  const isNavOpen = () => Boolean(primaryNav && primaryNav.classList.contains('is-open'));

  if (navToggle && primaryNav) {
    navToggle.addEventListener('click', () => setNav(!isNavOpen()));

    if (navBackdrop) {
      navBackdrop.addEventListener('click', () => setNav(false));
    }

    navLinks.forEach((link) => {
      link.addEventListener('click', () => {
        if (isNavOpen()) setNav(false);
      });
    });

    $$('.brand').forEach((brandLink) => {
      brandLink.addEventListener('click', () => {
        if (isNavOpen()) setNav(false);
      });
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && isNavOpen()) {
        setNav(false);
        navToggle.focus();
      }
    });

    window.addEventListener('resize', () => {
      if (window.innerWidth > 1260 && isNavOpen()) setNav(false);
    });
  }

  /* ------------------------------------------------------------------------
     Smooth scroll helper (keeps target clear of the sticky header)
     ------------------------------------------------------------------------ */
  function scrollToTarget(target) {
    const element = typeof target === 'string' ? $(target) : target;
    if (!element) return;
    const top = element.getBoundingClientRect().top + window.scrollY - getHeaderOffset();
    window.scrollTo({
      top: Math.max(0, top),
      behavior: reduceMotion ? 'auto' : 'smooth',
    });
  }

  /* ------------------------------------------------------------------------
     Sticky header, scroll spy, back-to-top
     ------------------------------------------------------------------------ */
  const spySections = ['home', 'specialties', 'doctors', 'why-us', 'stories', 'contact']
    .map((id) => document.getElementById(id))
    .filter(Boolean);

  function onScroll() {
    const y = window.scrollY || window.pageYOffset;

    if (header) header.classList.toggle('is-scrolled', y > 8);
    if (toTop) toTop.classList.toggle('is-visible', y > 560);

    let currentId = 'home';
    const marker = y + getHeaderOffset() + 130;
    spySections.forEach((section) => {
      const top = section.getBoundingClientRect().top + y;
      if (top <= marker) currentId = section.id;
    });

    const atBottom = window.innerHeight + y >= document.documentElement.scrollHeight - 4;
    if (atBottom && y > 200) currentId = 'contact';

    navLinks.forEach((link) => {
      const active = link.getAttribute('href') === `#${currentId}`;
      link.classList.toggle('is-active', active);
      if (active) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    });
  }

  let scrollTicking = false;
  window.addEventListener(
    'scroll',
    () => {
      if (scrollTicking) return;
      scrollTicking = true;
      window.requestAnimationFrame(() => {
        onScroll();
        scrollTicking = false;
      });
    },
    { passive: true }
  );
  onScroll();

  if (toTop) {
    toTop.addEventListener('click', () => {
      window.scrollTo({ top: 0, behavior: reduceMotion ? 'auto' : 'smooth' });
    });
  }

  /* ------------------------------------------------------------------------
     Scroll reveal
     ------------------------------------------------------------------------ */
  const revealElements = $$('.reveal');

  if ('IntersectionObserver' in window && !reduceMotion) {
    const revealObserver = new IntersectionObserver(
      (entries, observer) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('is-visible');
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.12, rootMargin: '0px 0px -36px 0px' }
    );
    revealElements.forEach((el) => revealObserver.observe(el));
  } else {
    revealElements.forEach((el) => el.classList.add('is-visible'));
  }

  /* ------------------------------------------------------------------------
     Animated statistics
     ------------------------------------------------------------------------ */
  const counters = $$('.stat__num[data-count]');

  function animateCounter(el) {
    const target = Number.parseInt(el.dataset.count, 10);
    const suffix = el.dataset.suffix || '';
    if (Number.isNaN(target)) return;

    if (reduceMotion) {
      el.textContent = `${target}${suffix}`;
      return;
    }

    const duration = 1400;
    const start = performance.now();

    const step = (now) => {
      const progress = Math.min((now - start) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      el.textContent = `${Math.round(target * eased)}${suffix}`;
      if (progress < 1) window.requestAnimationFrame(step);
    };

    window.requestAnimationFrame(step);
  }

  if (counters.length) {
    if ('IntersectionObserver' in window) {
      const counterObserver = new IntersectionObserver(
        (entries, observer) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              animateCounter(entry.target);
              observer.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.45 }
      );
      counters.forEach((el) => counterObserver.observe(el));
    } else {
      counters.forEach((el) => {
        el.textContent = `${el.dataset.count}${el.dataset.suffix || ''}`;
      });
    }
  }

  /* ------------------------------------------------------------------------
     Doctor data helpers
     ------------------------------------------------------------------------ */
  const specialtyLabel = (slug) => {
    if (slug === 'all') return 'All specialities';
    const option = specialtyOptions.find((item) => item.value === slug);
    return option ? option.textContent.trim() : 'Speciality';
  };

  /* ------------------------------------------------------------------------
     Quick finder: doctor options follow the chosen speciality
     ------------------------------------------------------------------------ */
  function syncDoctorOptions(specialtySlug, preferredDoctor = null) {
    if (!qbDoctor) return;

    const preferred = preferredDoctor || qbDoctor.value;

    doctorOptions.forEach((option) => {
      if (option.value === 'all') {
        option.hidden = false;
        option.disabled = false;
        return;
      }
      const matches = specialtySlug === 'all' || option.dataset.specialty === specialtySlug;
      option.hidden = !matches;
      option.disabled = !matches;
    });

    const preferredOption = doctorOptions.find((option) => option.value === preferred);
    qbDoctor.value = preferredOption && !preferredOption.disabled ? preferred : 'all';
  }

  if (qbSpecialty) {
    qbSpecialty.addEventListener('change', () => {
      syncDoctorOptions(qbSpecialty.value);
    });
  }

  if (qbDate) {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    qbDate.min = toISODate(today);
  }

  /* ------------------------------------------------------------------------
     Doctor filtering
     ------------------------------------------------------------------------ */
  function filterDoctors(specialtySlug = 'all', options = {}) {
    const { animate = true, syncQuick = true } = options;
    let visibleCount = 0;

    chipButtons.forEach((chip) => {
      const active = chip.dataset.filter === specialtySlug;
      chip.classList.toggle('is-active', active);
      chip.setAttribute('aria-pressed', String(active));
    });

    doctorCards.forEach((card) => {
      const show = specialtySlug === 'all' || card.dataset.specialty === specialtySlug;
      card.classList.toggle('is-hidden', !show);

      if (!show) return;
      visibleCount += 1;

      // Hidden cards never intersect the reveal observer, so make sure they
      // are fully visible before they enter the grid.
      card.classList.add('is-visible');

      if (animate && !reduceMotion) {
        card.classList.remove('is-entering');
        void card.offsetWidth; // restart the keyframe
        card.classList.add('is-entering');
        card.addEventListener('animationend', () => card.classList.remove('is-entering'), { once: true });
      }
    });

    if (doctorGrid) doctorGrid.classList.toggle('is-single', visibleCount === 1);

    if (doctorCount) {
      const suffix = visibleCount === 1 ? '' : 's';
      const label = specialtySlug === 'all' ? '' : ` · ${specialtyLabel(specialtySlug)}`;
      doctorCount.textContent = `Showing ${visibleCount} of ${doctorCards.length} doctor${doctorCards.length === 1 ? '' : 's'}${label}`;
      doctorCount.dataset.visible = String(visibleCount);
    }

    if (emptyState) emptyState.hidden = visibleCount !== 0;

    if (syncQuick && qbSpecialty) {
      qbSpecialty.value = specialtySlug;
      syncDoctorOptions(specialtySlug);
    }
  }

  chipButtons.forEach((chip) => {
    chip.addEventListener('click', () => {
      filterDoctors(chip.dataset.filter || 'all', { animate: true, syncQuick: true });
    });
  });

  const resetFilter = $('.js-filter-reset');
  if (resetFilter) {
    resetFilter.addEventListener('click', () => {
      filterDoctors('all', { animate: true, syncQuick: true });
    });
  }

  /* ------------------------------------------------------------------------
     Speciality cards & footer links → filter the doctors section
     ------------------------------------------------------------------------ */
  $$('.js-specialty-link').forEach((link) => {
    link.addEventListener('click', (event) => {
      event.preventDefault();
      const specialty = link.dataset.specialty;
      if (!specialty) return;

      if (isNavOpen()) setNav(false);
      filterDoctors(specialty, { animate: true, syncQuick: true });
      scrollToTarget('#doctors');
      showToast(
        specialty === 'all'
          ? 'Showing all doctors.'
          : `Showing ${specialtyLabel(specialty)} doctors.`
      );
    });
  });
})();
