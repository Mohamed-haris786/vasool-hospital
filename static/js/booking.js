/* ==========================================================================
   Vasool Hospital — Booking page
   - Speciality chips filter the doctor radio cards
   - Choosing a doctor + date loads open 30-minute slots from /api/slots/
   - Guards: must pick a doctor and an open slot; double-click submit lock
   ========================================================================== */

(() => {
  'use strict';

  const form = document.getElementById('bookingForm');
  if (!form) return;

  const $ = (selector, scope = document) => scope.querySelector(selector);
  const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const slotsUrl = form.dataset.slotsUrl;
  const chips = $$('[data-speciality-filter]', form);
  const doctorCards = $$('.doctor-option', form);
  const dateInput = $('#bookingDate', form);
  const dateHint = $('#dateHint');
  const slotPanel = $('#slotPanel', form);
  const slotError = $('#slotError', form);
  const doctorError = $('#doctorError', form);
  const doctorEmptyHint = $('#doctorEmptyHint', form);
  const submitBtn = $('#bookingSubmit', form);
  const submitLabel = submitBtn ? $('.booking-submit__label', submitBtn) : null;

  let requestSeq = 0;
  let submitting = false;

  /* ------------------------------------------------------------------------
     Small helpers
     ------------------------------------------------------------------------ */
  function getSelectedDoctorInput() {
    return doctorCards
      .filter((card) => !card.hidden)
      .map((card) => $('input[name="doctor"]', card))
      .find((input) => input && input.checked) || null;
  }

  function getSelectedSlot() {
    const checked = $('input[name="slot_time"]:checked', slotPanel);
    return checked ? checked.value : '';
  }

  function showSlotError(message) {
    if (!slotError) return;
    slotError.textContent = message || '';
    slotError.hidden = !message;
  }

  function showDoctorError(message) {
    if (!doctorError) return;
    doctorError.textContent = message || '';
    doctorError.hidden = !message;
  }

  function updateDateHint() {
    if (!dateHint) return;
    const input = getSelectedDoctorInput();
    if (!input) {
      dateHint.textContent = 'Choose a doctor first and we’ll show their consulting days.';
      return;
    }
    const card = input.closest('.doctor-option');
    const name = (card && card.dataset.name) || 'This doctor';
    const days = (card && card.dataset.days) || '';
    const hours = (card && card.dataset.hours) || '';
    dateHint.textContent = `${name} consults ${days} · ${hours}.`;
  }

  /* ------------------------------------------------------------------------
     Slot panel rendering
     ------------------------------------------------------------------------ */
  function showSlotMessage(message, variant = 'empty') {
    slotPanel.replaceChildren();
    const wrap = document.createElement('div');
    wrap.className = 'slot-empty';

    if (variant === 'loading') {
      wrap.classList.add('slot-empty--loading');
      const spinner = document.createElement('span');
      spinner.className = 'slot-spinner';
      spinner.setAttribute('aria-hidden', 'true');
      wrap.append(spinner);
    } else {
      const iconWrap = document.createElement('span');
      iconWrap.className = 'slot-empty__icon';
      const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      icon.setAttribute('class', 'icon');
      icon.setAttribute('aria-hidden', 'true');
      const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
      use.setAttribute('href', variant === 'error' ? '#i-alert' : '#i-clock');
      icon.append(use);
      iconWrap.append(icon);
      wrap.append(iconWrap);
    }

    const text = document.createElement('p');
    text.textContent = message;
    wrap.append(text);
    slotPanel.append(wrap);
  }

  function renderGroups(groups, preferredSlot = '') {
    slotPanel.replaceChildren();
    groups.forEach((group) => {
      const groupEl = document.createElement('div');
      groupEl.className = 'slot-group';

      const title = document.createElement('h3');
      title.className = 'slot-group__title';
      title.textContent = group.name;

      const chipWrap = document.createElement('div');
      chipWrap.className = 'slot-group__chips';

      group.slots.forEach((slot) => {
        const label = document.createElement('label');
        label.className = 'slot-chip';

        const input = document.createElement('input');
        input.type = 'radio';
        input.name = 'slot_time';
        input.value = slot.value;
        if (preferredSlot && slot.value === preferredSlot) input.checked = true;

        const text = document.createElement('span');
        text.textContent = slot.label;

        label.append(input, text);
        chipWrap.append(label);
      });

      groupEl.append(title, chipWrap);
      slotPanel.append(groupEl);
    });
  }

  function clearSlots(message) {
    requestSeq += 1;
    slotPanel.removeAttribute('aria-busy');
    showSlotMessage(message);
  }

  async function fetchSlots() {
    const doctorInput = getSelectedDoctorInput();
    if (!doctorInput) {
      clearSlots('Choose a doctor to see available time slots.');
      return;
    }
    if (!dateInput || !dateInput.value) {
      clearSlots('Pick a preferred date to see available time slots.');
      return;
    }

    const seq = ++requestSeq;
    const preferredSlot = getSelectedSlot();
    showSlotError('');
    showSlotMessage('Checking available slots…', 'loading');
    slotPanel.setAttribute('aria-busy', 'true');

    try {
      const url = new URL(slotsUrl, window.location.origin);
      url.searchParams.set('doctor', doctorInput.value);
      url.searchParams.set('date', dateInput.value);

      const response = await fetch(url.toString(), {
        headers: { Accept: 'application/json' },
        cache: 'no-store',
        credentials: 'same-origin',
      });

      let payload = null;
      try {
        payload = await response.json();
      } catch (parseError) {
        payload = null;
      }

      if (seq !== requestSeq) return;

      if (!payload) {
        showSlotMessage('We couldn’t load the slots just now. Please try again.', 'error');
        return;
      }

      if (!Array.isArray(payload.groups) || payload.groups.length === 0) {
        showSlotMessage(
          payload.message || 'No slots are available for this date. Please try another date.'
        );
        return;
      }

      renderGroups(payload.groups, preferredSlot);
    } catch (error) {
      if (seq !== requestSeq) return;
      showSlotMessage(
        'We couldn’t reach the booking system. Please check your connection and try again.',
        'error'
      );
    } finally {
      if (seq === requestSeq) slotPanel.removeAttribute('aria-busy');
    }
  }

  /* ------------------------------------------------------------------------
     Speciality filter chips
     ------------------------------------------------------------------------ */
  function applySpecialityFilter(slug) {
    chips.forEach((chip) => {
      const active = chip.dataset.specialityFilter === slug;
      chip.classList.toggle('is-active', active);
      chip.setAttribute('aria-pressed', String(active));
    });

    let visibleCount = 0;
    doctorCards.forEach((card) => {
      const show = slug === 'all' || card.dataset.speciality === slug;
      card.hidden = !show;
      if (show) visibleCount += 1;
    });

    if (doctorEmptyHint) doctorEmptyHint.hidden = visibleCount !== 0;

    const selected = getSelectedDoctorInput();
    if (!selected) {
      // The previously chosen doctor was filtered out: reset dependent UI.
      const stillChecked = doctorCards.some(
        (card) => card.hidden && $('input[name="doctor"]', card)?.checked
      );
      if (stillChecked) {
        doctorCards.forEach((card) => {
          const input = $('input[name="doctor"]', card);
          if (input && card.hidden) input.checked = false;
        });
        clearSlots('Choose a doctor to see available time slots.');
        updateDateHint();
        showDoctorError('');
      }
    }
  }

  chips.forEach((chip) => {
    chip.addEventListener('click', () => {
      applySpecialityFilter(chip.dataset.specialityFilter || 'all');
    });
  });

  // Honour a speciality preselected through the URL (?speciality=cardiology) so
  // the highlighted chip and the visible doctor cards always agree on load.
  const activeChip = chips.find((chip) => chip.classList.contains('is-active'));
  const initialSpeciality = activeChip ? activeChip.dataset.specialityFilter : 'all';
  if (initialSpeciality && initialSpeciality !== 'all') {
    applySpecialityFilter(initialSpeciality);
  }

  /* ------------------------------------------------------------------------
     Doctor & date changes drive slot loading
     ------------------------------------------------------------------------ */
  doctorCards.forEach((card) => {
    const input = $('input[name="doctor"]', card);
    if (!input) return;
    input.addEventListener('change', () => {
      if (!input.checked) return;
      showDoctorError('');
      updateDateHint();
      if (dateInput && dateInput.value) {
        fetchSlots();
      } else {
        clearSlots('Pick a preferred date to see available time slots.');
      }
    });
  });

  if (dateInput) {
    dateInput.addEventListener('change', () => {
      showSlotError('');
      if (!getSelectedDoctorInput()) {
        clearSlots('Choose a doctor to see available time slots.');
        return;
      }
      if (!dateInput.value) {
        clearSlots('Pick a preferred date to see available time slots.');
        return;
      }
      fetchSlots();
    });
  }

  slotPanel.addEventListener('change', (event) => {
    if (event.target && event.target.name === 'slot_time') showSlotError('');
  });

  /* ------------------------------------------------------------------------
     Submit guard
     ------------------------------------------------------------------------ */
  function focusStep(id) {
    const step = document.getElementById(id);
    if (!step) return;
    step.scrollIntoView({
      behavior: reduceMotion ? 'auto' : 'smooth',
      block: 'center',
    });
  }

  form.addEventListener('submit', (event) => {
    if (submitting) {
      event.preventDefault();
      return;
    }

    const doctorInput = getSelectedDoctorInput();
    const slot = getSelectedSlot();
    let valid = true;

    if (!doctorInput) {
      showDoctorError('Please choose a doctor.');
      valid = false;
    } else {
      showDoctorError('');
    }

    if (!slot) {
      const hasSlots = Boolean($('input[name="slot_time"]', slotPanel));
      showSlotError(
        hasSlots
          ? 'Please choose an available time slot.'
          : 'Pick a doctor and date above to load open slots, then choose a time.'
      );
      valid = false;
    } else {
      showSlotError('');
    }

    if (!valid) {
      event.preventDefault();
      if (!doctorInput) {
        focusStep('stepDoctor');
        const firstVisible = doctorCards.find((card) => !card.hidden);
        const radio = firstVisible ? $('input[name="doctor"]', firstVisible) : null;
        if (radio) radio.focus({ preventScroll: true });
      } else {
        focusStep('stepSlot');
      }
      return;
    }

    submitting = true;
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.classList.add('is-loading');
      submitBtn.setAttribute('aria-busy', 'true');
      if (submitLabel) submitLabel.textContent = 'Booking your slot…';
    }
  });

  // If the browser restores this page from the back/forward cache, unlock submit.
  window.addEventListener('pageshow', () => {
    submitting = false;
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.classList.remove('is-loading');
      submitBtn.removeAttribute('aria-busy');
      if (submitLabel) submitLabel.textContent = 'Confirm appointment';
    }
  });
})();
