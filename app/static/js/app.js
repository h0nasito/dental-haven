// Progressive enhancement only; every page works without JavaScript.
document.addEventListener('DOMContentLoaded', function () {
  // Confirm destructive actions
  document.querySelectorAll('form[data-confirm]').forEach(function (form) {
    form.addEventListener('submit', function (e) {
      if (!window.confirm(form.getAttribute('data-confirm'))) e.preventDefault();
    });
  });
  // Auto-submit selects (branch switcher, filters)
  document.querySelectorAll('select[data-autosubmit]').forEach(function (sel) {
    sel.addEventListener('change', function () { sel.form.submit(); });
    var btn = sel.form.querySelector('.js-hide');
    if (btn) btn.hidden = true;
  });
  // File pickers that upload as soon as a file is chosen (e.g. "+ Add picture")
  document.querySelectorAll('input[type=file][data-autosubmit]').forEach(function (inp) {
    inp.addEventListener('change', function () { if (inp.files.length) inp.form.submit(); });
    var btn = inp.form.querySelector('.js-hide');
    if (btn) btn.hidden = true;
  });
  // Copy-to-clipboard buttons for templates/reminders
  document.querySelectorAll('[data-copy]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var el = document.getElementById(btn.getAttribute('data-copy'));
      if (!el || !navigator.clipboard) return;
      navigator.clipboard.writeText(el.value !== undefined && el.tagName === 'INPUT' ? el.value : el.innerText).then(function () {
        var old = btn.textContent; btn.textContent = 'Copied'; setTimeout(function () { btn.textContent = old; }, 1500);
      });
    });
  });
  // Public booking: refresh available times when branch/service/dentist/date change
  var bookForm = document.getElementById('booking-form');
  if (bookForm) {
    var slotBox = document.getElementById('slot-box');
    var refresh = function () {
      var fd = new FormData(bookForm);
      var params = new URLSearchParams();
      ['branch_id', 'service_id', 'dentist_id', 'date'].forEach(function (k) { if (fd.get(k)) params.set(k, fd.get(k)); });
      if (!params.get('branch_id') || !params.get('service_id') || !params.get('date')) return;
      slotBox.setAttribute('aria-busy', 'true');
      fetch(bookForm.getAttribute('data-slots-url') + '?' + params.toString(), { headers: { 'Accept': 'application/json' } })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          slotBox.innerHTML = '';
          if (!data.slots.length) {
            slotBox.innerHTML = '<p class="muted">No open times on this date. Please try another day or branch.</p>';
          } else {
            var grid = document.createElement('div'); grid.className = 'slot-grid'; grid.setAttribute('role', 'radiogroup');
            data.slots.forEach(function (s, i) {
              var lab = document.createElement('label');
              var inp = document.createElement('input'); inp.type = 'radio'; inp.name = 'time'; inp.value = s; inp.required = true;
              var sp = document.createElement('span'); sp.textContent = data.labels[i];
              lab.appendChild(inp); lab.appendChild(sp); grid.appendChild(lab);
            });
            slotBox.appendChild(grid);
          }
          slotBox.removeAttribute('aria-busy');
        })
        .catch(function () { slotBox.removeAttribute('aria-busy'); });
    };
    ['branch_id', 'service_id', 'dentist_id', 'date'].forEach(function (k) {
      var el = bookForm.elements[k]; if (el) el.addEventListener('change', refresh);
    });
    var noJs = document.getElementById('slot-nojs'); if (noJs) noJs.hidden = true;
  }

  // ---------------- Landing page (home) ----------------
  if (document.body.classList.contains('landing')) {
    // Reveal sections as they scroll into view
    var reveals = document.querySelectorAll('.reveal');
    if ('IntersectionObserver' in window && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      document.documentElement.classList.add('js-reveal');
      document.body.classList.add('js-reveal');
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); } });
      }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
      reveals.forEach(function (el) { io.observe(el); });
    }
    // Portfolio filters
    var filterBtns = document.querySelectorAll('.lp-filters button');
    filterBtns.forEach(function (btn) {
      btn.addEventListener('click', function () {
        var f = btn.getAttribute('data-filter');
        filterBtns.forEach(function (b) { var on = b === btn; b.classList.toggle('is-active', on); b.setAttribute('aria-pressed', on ? 'true' : 'false'); });
        document.querySelectorAll('.lp-gallery .lp-case').forEach(function (c) {
          c.classList.toggle('is-hidden', f !== 'all' && c.getAttribute('data-cat') !== f);
          c.classList.add('is-in');
        });
      });
    });
    // Before / after sliders
    document.querySelectorAll('.ba').forEach(function (ba) {
      var r = ba.querySelector('.ba-range');
      if (!r) return;
      var set = function () { ba.style.setProperty('--pos', r.value + '%'); };
      r.addEventListener('input', set); set();
    });
    // Lightbox
    var lb = document.getElementById('lightbox');
    if (lb && typeof lb.showModal === 'function') {
      document.querySelectorAll('.lp-case-open').forEach(function (btn) {
        btn.addEventListener('click', function () {
          lb.querySelector('img').src = btn.getAttribute('data-full');
          lb.querySelector('img').alt = btn.getAttribute('data-title') || '';
          var cap = btn.getAttribute('data-title') || '';
          if (btn.getAttribute('data-caption')) cap += ' · ' + btn.getAttribute('data-caption');
          lb.querySelector('p').textContent = cap;
          lb.showModal();
        });
      });
      lb.addEventListener('click', function (e) { if (e.target === lb) lb.close(); });
    }
    // One-page navigation: highlight the menu link for the section in view
    var navLinks = {};
    document.querySelectorAll('.site-nav a[href*="#"]').forEach(function (a) {
      var id = a.getAttribute('href').split('#')[1];
      if (id) navLinks[id] = a;
    });
    var spySections = Object.keys(navLinks).map(function (id) { return document.getElementById(id); }).filter(Boolean);
    if ('IntersectionObserver' in window && spySections.length) {
      var spy = new IntersectionObserver(function (entries) {
        entries.forEach(function (e) {
          if (!e.isIntersecting) return;
          Object.keys(navLinks).forEach(function (id) { navLinks[id].classList.toggle('is-active', id === e.target.id); });
        });
      }, { rootMargin: '-45% 0px -50% 0px' });
      spySections.forEach(function (sec) { spy.observe(sec); });
    }
    // Back-to-top button
    var topBtn = document.querySelector('.lp-top');
    if (topBtn) {
      var onScroll = function () { topBtn.classList.toggle('is-shown', window.scrollY > 700); };
      window.addEventListener('scroll', onScroll, { passive: true }); onScroll();
    }
    // Close the mobile menu after tapping a section link
    document.querySelectorAll('.site-nav a[href*="#"]').forEach(function (a) {
      a.addEventListener('click', function () { var t = document.getElementById('nav-toggle'); if (t) t.checked = false; });
    });
  }
});

/* Quotations: picking a treatment from the price list fills in its description and starting price. */
(function () {
  document.querySelectorAll("select[data-quote-price]").forEach(function (sel) {
    var form = sel.closest("form");
    sel.addEventListener("change", function () {
      var opt = sel.options[sel.selectedIndex];
      var price = form.querySelector("[name=unit_price]"), desc = form.querySelector("[name=description]");
      if (opt && opt.dataset.price) { price.value = opt.dataset.price; desc.value = opt.dataset.name || ""; }
      else { price.value = ""; desc.value = ""; desc.focus(); }
    });
});
})();

/* Time clock: location for time in/out, and "Use my current location" on the setup page. */
(function () {
  // Time clock: fill in the phone's location before timing in/out
  document.querySelectorAll('form[data-geo]').forEach(function (form) {
    var status = form.querySelector('[data-geo-status]');
    var help = form.querySelector('[data-geo-help]');
    var btn = form.querySelector('[data-geo-check]');
    var place = form.querySelector('select[name=place]');
    var shared = false;
    function say(html, kind) { if (status) { status.innerHTML = html; status.className = 'geo-status ' + (kind || ''); } }
    function dist(a, b, c, d) {
      var R = 6371000, r = Math.PI / 180, x = (c - a) * r, y = (d - b) * r;
      var h = Math.sin(x / 2) * Math.sin(x / 2) + Math.cos(a * r) * Math.cos(c * r) * Math.sin(y / 2) * Math.sin(y / 2);
      return 2 * R * Math.asin(Math.sqrt(h));
    }
    function siteNote(lat, lng, acc) {
      var opt = place && place.options[place.selectedIndex];
      if (!opt || !opt.dataset.lat) return '';
      var m = Math.round(dist(lat, lng, parseFloat(opt.dataset.lat), parseFloat(opt.dataset.lng)));
      var ok = m <= parseInt(opt.dataset.radius || '150', 10) + Math.min(acc, 100);
      return ok ? ' You are at ' + opt.textContent.trim() + ' (' + m + ' m away). ✓'
                : ' But you are about ' + (m >= 1000 ? (m / 1000).toFixed(1) + ' km' : m + ' m') + ' from ' + opt.textContent.trim()
                  + ' — check the branch above, or go near the clinic.';
    }
    var last = null;
    function check() {
      if (!navigator.geolocation) { say('This device can’t share location. You can still time in, but your manager will review it.', 'bad'); return; }
      say('Getting your location… If your phone asks, tap <strong>Allow</strong>.', '');
      navigator.geolocation.getCurrentPosition(function (pos) {
        var c = pos.coords, acc = Math.round(c.accuracy);
        form.elements.lat.value = c.latitude.toFixed(6); form.elements.lng.value = c.longitude.toFixed(6); form.elements.acc.value = acc;
        shared = true; last = c; if (help) help.hidden = true;
        var note = siteNote(c.latitude, c.longitude, acc);
        say('✅ <strong>Location shared</strong> (within about ' + acc + ' m).' + note, note.indexOf('But') >= 0 ? 'warn' : 'ok');
      }, function (err) {
        shared = false; if (help) { help.hidden = false; help.open = true; }
        var why = err && err.code === 1 ? 'Location is <strong>blocked</strong> for this site.' :
                  err && err.code === 3 ? 'Finding your location took too long (weak GPS signal).' : 'Your location couldn’t be found (is Location turned on?).';
        say('❌ <strong>Location not shared.</strong> ' + why + ' Follow the steps below, then press <em>Check my location</em> again.', 'bad');
      }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
    }
    if (btn) btn.addEventListener('click', check);
    if (place) place.addEventListener('change', function () { if (last) { var a = Math.round(last.accuracy), n = siteNote(last.latitude, last.longitude, a);
      say('✅ <strong>Location shared</strong> (within about ' + a + ' m).' + n, n.indexOf('But') >= 0 ? 'warn' : 'ok'); } });
    form.addEventListener('submit', function (e) {
      var field = form.querySelector('[data-field-toggle]');
      if (!shared && !(field && field.checked) &&
          !window.confirm('Your location is not shared, so your manager will have to review this time. Time in/out anyway?\n\nTip: press Cancel, then “Check my location”.')) {
        e.preventDefault();
      }
    });
    check();
  });
  // Time clock: "I'm on the field" shows the reason box and makes it required.
  document.querySelectorAll('[data-field-toggle]').forEach(function (cb) {
    var box = cb.closest('.field').querySelector('[data-field-box]');
    if (!box) return;
    var input = box.querySelector('input');
    function sync() { box.hidden = !cb.checked; if (input) input.required = cb.checked; }
    cb.addEventListener('change', sync); sync();
  });
  // Time clock setup: "Use my current location"
  document.querySelectorAll('form[data-geo-set]').forEach(function (form) {
    var btn = form.querySelector('[data-geo-fill]');
    var status = form.querySelector('[data-geo-status]');
    if (!btn) return;
    btn.addEventListener('click', function () {
      if (!navigator.geolocation) { status.textContent = 'Location isn\u2019t available on this device.'; return; }
      status.textContent = 'Getting your location…';
      navigator.geolocation.getCurrentPosition(function (pos) {
        form.querySelector('[data-geo-lat]').value = pos.coords.latitude.toFixed(6);
        form.querySelector('[data-geo-lng]').value = pos.coords.longitude.toFixed(6);
        status.textContent = 'Got it (within about ' + Math.round(pos.coords.accuracy) + ' m). Tap Save.';
      }, function () { status.textContent = 'Location was not allowed. Allow location for this site and try again.'; },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
    });
  });
})();

/* Sidebar accordion: opening one group closes the others. */
(function () {
  var groups = document.querySelectorAll('details.nav-acc');
  groups.forEach(function (d) {
    d.addEventListener('toggle', function () {
      if (!d.open) return;
      groups.forEach(function (o) { if (o !== d) o.open = false; });
    });
  });
})();

/* Add payment: several payment lines, live summary, and the patient's signature pad. */
(function () {
  function peso(c) { return '₱' + (c / 100).toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function cents(v) { var n = parseFloat(String(v || '').replace(/[^0-9.]/g, '')); return isNaN(n) ? 0 : Math.round(n * 100); }
  document.querySelectorAll('form[data-payform]').forEach(function (form) {
    var total = parseInt(form.dataset.total, 10) || 0, paid = parseInt(form.dataset.paid, 10) || 0;
    var list = form.querySelector('[data-pay-lines]');
    function update() {
      var now = 0;
      form.querySelectorAll('[data-pay-amt]').forEach(function (i) { now += cents(i.value); });
      form.querySelector('[data-pay-now]').textContent = peso(now);
      form.querySelector('[data-pay-left]').textContent = peso(Math.max(0, total - paid - now));
      var extra = Math.max(0, now - Math.max(0, total - paid)), xb = form.querySelector('[data-pay-extra]');
      if (xb) {
        xb.hidden = !extra;
        xb.querySelector('[data-pay-extra-amt]').textContent = peso(extra);
        if (!extra) xb.querySelector('input').checked = false;
      }
      comm(Math.min(now, Math.max(0, total - paid)));
    }
    // Dentist commission on this payment: pre-filled with the dentist's usual %, after the bill's lab fee share.
    var box = form.querySelector('[data-comm]');
    function comm(now) {
      if (!box) return;
      var sel = box.querySelector('[data-comm-dentist]'), mode = box.querySelector('[data-comm-mode]').value;
      var out = box.querySelector('[data-comm-calc]');
      box.querySelector('[data-comm-pctbox]').hidden = mode !== 'percent';
      box.querySelector('[data-comm-amtbox]').hidden = mode !== 'amount';
      if (!sel.value) { out.textContent = 'No commission on this payment.'; return; }
      var lab = parseInt(box.dataset.lab, 10) || 0;
      var share = (lab && total) ? Math.min(now, Math.round(now * lab / total)) : 0;
      var base = now - share;
      if (mode === 'amount') { out.textContent = 'Commission: ' + peso(cents(box.querySelector('[data-comm-amt]').value)); return; }
      var pct = parseFloat(box.querySelector('[data-comm-pct]').value);
      if (isNaN(pct)) { out.textContent = 'Enter the commission %.'; return; }
      out.textContent = 'Commission: ' + peso(Math.round(base * pct / 100)) + '  (' + pct + '% of ' + peso(base) +
        (share ? ', after lab fee share ' + peso(share) : '') + ')';
    }
    if (box) {
      var dsel = box.querySelector('[data-comm-dentist]'), pctIn = box.querySelector('[data-comm-pct]');
      function fillRate() { var o = dsel.options[dsel.selectedIndex]; if (o && o.dataset.rate) pctIn.value = o.dataset.rate; }
      dsel.addEventListener('change', fillRate);
      if (!pctIn.value) fillRate();
    }
    // Proof of payment: shown when a line is GCash, Maya, bank transfer, card, check...
    var proofBox = form.querySelector('[data-proof-box]');
    var proofM = (form.dataset.proofMethods || '').split(' ');
    function proof() {
      if (!proofBox) return;
      var need = false;
      list.querySelectorAll('select').forEach(function (s) { if (proofM.indexOf(s.value.split(':')[0]) !== -1) need = true; });
      proofBox.hidden = !need;
    }
    form.addEventListener('input', update);
    form.addEventListener('change', update);
    form.addEventListener('change', proof);
    proof();
    form.querySelector('[data-pay-add]').addEventListener('click', function () {
      var first = list.querySelector('[data-pay-line]');
      var line = first.cloneNode(true);
      line.querySelector('[data-pay-amt]').value = '';
      list.appendChild(line);
      line.querySelector('select').focus();
      update();
    });
    list.addEventListener('click', function (e) {
      var del = e.target.closest('[data-pay-del]');
      if (!del) return;
      var lines = list.querySelectorAll('[data-pay-line]');
      if (lines.length > 1) del.closest('[data-pay-line]').remove(); else lines[0].querySelector('[data-pay-amt]').value = '';
      update();
    });
    form.addEventListener('submit', function (e) {
      var canvas = form.querySelector('[data-sigpad]');
      var reason = form.querySelector('[name=not_signed_reason]');
      if (!(canvas && canvas.dataset.drawn === '1') && !(reason && reason.value.trim())) {
        e.preventDefault();
        alert('Please ask the patient to sign, or open "Patient can\u2019t sign" and give the reason.');
      }
    });
    update();
  });
})();

/* Dialogs opened by a button: <button data-open="dialog-id">. Row "⋯" menus close when you click elsewhere. */
(function () {
  document.addEventListener('click', function (e) {
    var opener = e.target.closest('[data-open]');
    if (opener) {
      var d = document.getElementById(opener.getAttribute('data-open'));
      if (d && d.showModal) { e.preventDefault(); d.showModal(); }
    }
    var closer = e.target.closest('[data-close]');
    if (closer) { var dlg = closer.closest('dialog'); if (dlg) dlg.close(); }
    document.querySelectorAll('details.kebab[open]').forEach(function (k) { if (!k.contains(e.target)) k.open = false; });
  });
})();

/* Action menus (⋯) inside scrolling tables: make room below so the open menu isn't cut off. Also re-measures when a
   section inside the menu (e.g. "Edit …") opens. */
(function () {
  document.addEventListener('toggle', function (e) {
    var k = e.target.closest && e.target.closest('details.kebab');
    if (!k) return;
    var wrap = k.closest('.table-wrap');
    if (!wrap) return;
    wrap.style.paddingBottom = '';
    if (!k.open) return;
    var menu = k.querySelector('.kebab-menu');
    if (!menu) return;
    var need = menu.getBoundingClientRect().bottom - wrap.getBoundingClientRect().bottom + 16;
    if (need > 0) wrap.style.paddingBottom = need + 'px';
    if (menu.getBoundingClientRect().bottom > window.innerHeight) menu.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, true);
})();

/* Price list pickers: <select data-price-pick data-desc="#input" data-price="#input"> fills the description and price. */
(function () {
  // delegated, so pickers added later (e.g. another case on a new work) work too.
  // data-price="block" fills the price box of the same case block.
  document.addEventListener('change', function (e) {
    var sel = e.target;
    if (!sel.matches || !sel.matches('select[data-price-pick]')) return;
    var opt = sel.options[sel.selectedIndex];
    if (!opt || !opt.getAttribute('data-price')) return;
    var dsel = sel.getAttribute('data-desc'), psel = sel.getAttribute('data-price');
    var row = sel.closest('.extra-row');
    var d = dsel === 'row' ? row.querySelector('[name="x_desc"]') : (dsel && document.querySelector(dsel));
    var p = psel === 'row' ? row.querySelector('[name="x_price"]') :
      (psel === 'block' ? sel.closest('.case-block').querySelector('[name="price"]') : (psel && document.querySelector(psel)));
    if (d && opt.getAttribute('data-name')) d.value = opt.getAttribute('data-name');
    if (p) p.value = opt.getAttribute('data-price');
  });
})();

/* Signature pads: <canvas data-sigpad> + hidden [data-sig-out] + [data-sig-clear], inside a form. */
(function () {
  document.querySelectorAll('canvas[data-sigpad]').forEach(function (canvas) {
    // Each pad uses the hidden field and Clear button of its own fieldset, so a form can hold several pads.
    var form = canvas.closest('form'), box = canvas.closest('fieldset') || form, out = box.querySelector('[data-sig-out]');
    var ctx = canvas.getContext('2d'), drawing = false, last = null;
    ctx.lineWidth = 2.5; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = '#111';
    function pos(e) {
      var r = canvas.getBoundingClientRect();
      return { x: (e.clientX - r.left) * canvas.width / r.width, y: (e.clientY - r.top) * canvas.height / r.height };
    }
    canvas.addEventListener('pointerdown', function (e) { drawing = true; last = pos(e); canvas.setPointerCapture(e.pointerId); e.preventDefault(); });
    canvas.addEventListener('pointermove', function (e) {
      if (!drawing) return;
      var p = pos(e);
      ctx.beginPath(); ctx.moveTo(last.x, last.y); ctx.lineTo(p.x, p.y); ctx.stroke();
      last = p; canvas.dataset.drawn = '1'; e.preventDefault();
    });
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (ev) { canvas.addEventListener(ev, function () { drawing = false; }); });
    var clear = box.querySelector('[data-sig-clear]');
    if (clear) clear.addEventListener('click', function () { ctx.clearRect(0, 0, canvas.width, canvas.height); canvas.dataset.drawn = ''; out.value = ''; });
    // capture phase: fill the hidden field before other submit handlers look at it
    form.addEventListener('submit', function (e) {
      var draft = e.submitter && e.submitter.value === 'draft';
      out.value = (canvas.dataset.drawn === '1' && !draft) ? canvas.toDataURL('image/png') : '';
    }, true);
  });
})();

/* New progress note: service search fills the price, teeth set the quantity, live totals. */
(function () {
  var form = document.querySelector('form[data-pnform]');
  if (!form) return;
  var tbody = form.querySelector('[data-pn-lines]');
  function cents(v) { var n = parseFloat(String(v || '').replace(/[^0-9.]/g, '')); return isNaN(n) ? 0 : Math.round(n * 100); }
  function money(c) { return (c / 100).toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function teeth(t) { return String(t || '').split(/[,\s;\/]+/).filter(Boolean).length; }
  function recalc() {
    var total = 0;
    tbody.querySelectorAll('[data-pn-line]').forEach(function (row) {
      var qtyIn = row.querySelector('[data-pn-qty]');
      var qty = parseInt(qtyIn.value, 10) || (row.dataset.percount === '0' ? 1 : Math.max(1, teeth(row.querySelector('[data-pn-tooth]').value)));
      var sub = qty * cents(row.querySelector('[data-pn-price]').value);
      var pct = Math.min(100, parseFloat(row.querySelector('[data-pn-disc]').value) || 0);
      var net = sub - Math.round(sub * pct / 100);
      row.querySelector('[data-pn-sub]').textContent = money(sub);
      row.querySelector('[data-pn-net]').textContent = money(net);
      total += net;
    });
    var bd = form.querySelector('[data-pn-billdisc]'), kind = form.querySelector('[data-pn-billkind]');
    var off = kind && kind.value === 'peso' ? Math.min(total, cents(bd.value))
                                             : Math.round(total * Math.min(100, parseFloat(bd.value) || 0) / 100);
    form.querySelector('[data-pn-subtotal]').textContent = '\u20B1' + money(total);
    form.querySelector('[data-pn-total]').textContent = '\u20B1' + money(total - off);
  }
  form.addEventListener('input', function (e) {
    var row = e.target.closest('[data-pn-line]');
    if (row && e.target.matches('[data-pn-desc]')) {
      var opt = null;
      document.querySelectorAll('#pn-services option').forEach(function (o) { if (o.value === e.target.value) opt = o; });
      row.querySelector('[data-pn-sid]').value = opt ? opt.dataset.sid : '';
      if (opt && opt.dataset.price) row.querySelector('[data-pn-price]').value = opt.dataset.price;
      if (opt) {
        row.dataset.percount = opt.dataset.percount || '1';
        var qq = row.querySelector('[data-pn-qty]');
        if (opt.dataset.percount === '0' && !qq.dataset.touched) qq.value = '';
      }
    }
    if (row && e.target.matches('[data-pn-tooth]')) {
      var q = row.querySelector('[data-pn-qty]');
      if (!q.dataset.touched && row.dataset.percount !== '0') q.value = teeth(e.target.value) > 1 ? teeth(e.target.value) : '';
    }
    if (e.target.matches('[data-pn-qty]')) e.target.dataset.touched = '1';
    recalc();
  });
  form.querySelector('[data-pn-add]').addEventListener('click', function () {
    var row = tbody.querySelector('[data-pn-line]').cloneNode(true);
    row.querySelectorAll('input').forEach(function (i) { i.value = ''; delete i.dataset.touched; });
    tbody.appendChild(row);
    row.querySelector('[data-pn-desc]').focus();
    recalc();
  });
  tbody.addEventListener('click', function (e) {
    var del = e.target.closest('[data-pn-del]');
    if (!del) return;
    var rows = tbody.querySelectorAll('[data-pn-line]');
    if (rows.length > 1) del.closest('[data-pn-line]').remove();
    else rows[0].querySelectorAll('input').forEach(function (i) { i.value = ''; });
    recalc();
  });
  var files = form.querySelector('[data-pn-files]'), list = form.querySelector('[data-pn-filelist]');
  if (files) {
    var zone = files.closest('.dropzone');
    ['dragover', 'dragenter'].forEach(function (ev) { zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.add('over'); }); });
    ['dragleave', 'drop'].forEach(function (ev) { zone.addEventListener(ev, function () { zone.classList.remove('over'); }); });
    zone.addEventListener('drop', function (e) { e.preventDefault(); files.files = e.dataTransfer.files; files.dispatchEvent(new Event('change')); });
    files.addEventListener('change', function () {
      list.innerHTML = '';
      Array.prototype.forEach.call(files.files, function (f) { var li = document.createElement('li'); li.textContent = '📎 ' + f.name; list.appendChild(li); });
    });
  }
  recalc();
  var dlg = document.querySelector('dialog[data-autoopen]');
  if (dlg && dlg.showModal) dlg.showModal();
})();

/* Evaluation form: "answered X of Y" and jump to the first unanswered question. */
(function () {
  var form = document.querySelector('form[data-evalform]');
  if (!form) return;
  var qs = form.querySelectorAll('.eval-q'), out = form.querySelector('[data-eval-progress]');
  function update() {
    var done = 0;
    qs.forEach(function (q) { if (q.querySelector('input:checked')) { done++; q.classList.remove('unanswered'); } });
    out.textContent = done + ' of ' + qs.length + ' answered';
  }
  form.addEventListener('change', update);
  // picking the staff member also picks their branch
  var subj = form.querySelector('[data-eval-subject]'), br = form.querySelector('[data-eval-branch]');
  if (subj && br) subj.addEventListener('change', function () {
    var o = subj.options[subj.selectedIndex], b = o && o.dataset.branch;
    if (b && br.querySelector('option[value="' + b + '"]')) br.value = b;
  });
  form.addEventListener('submit', function (e) {
    var first = null;
    qs.forEach(function (q) { if (!q.querySelector('input:checked')) { q.classList.add('unanswered'); if (!first) first = q; } });
    if (first) { e.preventDefault(); first.scrollIntoView({ behavior: 'smooth', block: 'center' }); first.querySelector('input').focus({ preventScroll: true }); }
  });
  update();
})();

/* Print buttons: <button data-print> */
(function () {
  document.querySelectorAll('[data-print]').forEach(function (b) { b.addEventListener('click', function () { window.print(); }); });
})();

/* Bill line: pick from the fee schedule to fill the description and unit price. */
(function () {
  document.querySelectorAll('input[data-fee-pick]').forEach(function (inp) {
    var form = inp.closest('form'), list = document.getElementById(inp.getAttribute('list'));
    inp.addEventListener('change', function () {
      var opt = null;
      list.querySelectorAll('option').forEach(function (o) { if (o.value === inp.value) opt = o; });
      if (!opt) return;
      form.querySelector('[name=description]').value = inp.value;
      form.querySelector('[name=unit_price]').value = opt.dataset.price;
    });
  });
})();

/* Quotation (simple editor): picking a procedure from the list fills in its price. */
(function () {
  document.querySelectorAll('input[data-q-proc]').forEach(function (inp) {
    var form = inp.closest('form'), list = document.getElementById(inp.getAttribute('list')), price = form.querySelector('[data-q-price]');
    inp.addEventListener('change', function () {
      var opt = null;
      list.querySelectorAll('option').forEach(function (o) { if (o.value === inp.value) opt = o; });
      if (opt && price && (!price.value || price.dataset.auto)) { price.value = opt.dataset.price; price.dataset.auto = '1'; }
    });
    if (price) price.addEventListener('input', function () { price.dataset.auto = ''; });
  });
})();

/* Expenses: total = qty x unit price (until the total is typed by hand). */
(function () {
  document.querySelectorAll('form[data-expform]').forEach(function (f) {
    var q = f.querySelector('[data-exp-qty]'), u = f.querySelector('[data-exp-unit]'), t = f.querySelector('[data-exp-total]');
    function calc() {
      if (t.dataset.typed) return;
      var qq = parseFloat(q.value), uu = parseFloat(String(u.value).replace(/[^0-9.]/g, ''));
      t.value = (qq > 0 && uu >= 0) ? (Math.round(qq * uu * 100) / 100).toFixed(2) : '';
    }
    q.addEventListener('input', calc); u.addEventListener('input', calc);
    t.addEventListener('input', function () { t.dataset.typed = t.value ? '1' : ''; });
  });
})();

/* Radio buttons that submit their form when changed (report type). */
(function () {
  document.querySelectorAll('input[data-autosubmit-radio]').forEach(function (r) {
    r.addEventListener('change', function () { r.form.submit(); });
  });
})();

/* Quotation: picking from the fee schedule fills description, price and unit. */
(function () {
  document.querySelectorAll('[data-q-fee]').forEach(function (inp) {
    var form = inp.closest('form'), list = document.getElementById('q-fees');
    inp.addEventListener('change', function () {
      var opt = null;
      list.querySelectorAll('option').forEach(function (o) { if (o.value === inp.value) opt = o; });
      if (!opt) return;
      var d = form.querySelector('[data-q-desc]'), p = form.querySelector('[data-q-price]'), u = form.querySelector('[data-q-unit]');
      if (!d.value) d.value = inp.value.replace(/\s*\(.*\)$/, '').toLowerCase().replace(/(^|[\s\-\/(])([a-z])/g, function (m, a, b) { return a + b.toUpperCase(); });
      p.value = opt.dataset.price;
      var unit = (opt.dataset.unit || '').toLowerCase(), words = ['canal', 'unit', 'tooth', 'arch', 'surface', 'bracket', 'scan', 'cc', 'quadrant', 'case', 'cycle'];
      for (var i = 0; i < words.length; i++) { if (unit.indexOf(words[i]) >= 0) { u.value = words[i]; break; } }
    });
  });
})();

/* Quotation: choosing from the clinic's item list fills the line (description, price, unit, type, section, note). */
(function () {
  document.querySelectorAll('[data-q-preset]').forEach(function (sel) {
    var form = sel.closest('form');
    sel.addEventListener('change', function () {
      var o = sel.options[sel.selectedIndex];
      if (!o || !o.value) return;
      form.querySelector('[data-q-desc]').value = o.dataset.name;
      form.querySelector('[data-q-price]').value = o.dataset.price;
      form.querySelector('[data-q-unit]').value = o.dataset.unit;
      form.querySelector('[name=kind]').value = o.dataset.kind;
      var sec = form.querySelector('[name=section]'); if (!sec.value && o.dataset.section) sec.value = o.dataset.section;
      var note = form.querySelector('[data-q-note]'); if (!note.value && o.dataset.note) note.value = o.dataset.note;
    });
  });
})();

/* Quotation: add several procedures at once (rows; choosing a procedure fills its price and type). */
(function () {
  document.querySelectorAll('form[data-q-many]').forEach(function (form) {
    var body = form.querySelector('[data-q-rows]'), list = document.getElementById('q-procs');
    function wire(row) {
      var proc = row.querySelector('[data-q-proc]');
      proc.addEventListener('change', function () {
        var opt = null;
        list.querySelectorAll('option').forEach(function (o) { if (o.value === proc.value && !opt) opt = o; });
        if (!opt) return;
        row.querySelector('[data-q-mprice]').value = opt.dataset.price;
        row.querySelector('[data-q-mkind]').value = opt.dataset.kind || 'item';
      });
      row.querySelector('[data-q-del]').addEventListener('click', function () {
        if (body.querySelectorAll('[data-q-row]').length > 1) { row.remove(); }
        else { row.querySelectorAll('input').forEach(function (i) { i.value = i.name === 'm_qty' ? '1' : ''; }); }
      });
    }
    body.querySelectorAll('[data-q-row]').forEach(wire);
    form.querySelector('[data-q-addrow]').addEventListener('click', function () {
      var rows = body.querySelectorAll('[data-q-row]'), clone = rows[rows.length - 1].cloneNode(true);
      clone.querySelectorAll('input').forEach(function (i) { i.value = i.name === 'm_qty' ? '1' : ''; });
      clone.querySelector('[data-q-mkind]').value = 'item';
      body.appendChild(clone); wire(clone);
      clone.querySelector('[data-q-proc]').focus();
    });
  });
})();

/* Lists with checkboxes: "select all on this page", a live count, and confirm on dangerous buttons. */
(function () {
  document.querySelectorAll('form[data-bulk]').forEach(function (form) {
    var all = form.querySelector('[data-check-all]'), count = form.querySelector('[data-check-count]');
    var boxes = function () { return form.querySelectorAll('[data-check]'); };
    function update() {
      var n = 0; boxes().forEach(function (b) { if (b.checked) n++; });
      if (count) count.textContent = n + ' selected';
      if (all) { all.checked = n > 0 && n === boxes().length; all.indeterminate = n > 0 && n < boxes().length; }
    }
    if (all) all.addEventListener('change', function () { boxes().forEach(function (b) { b.checked = all.checked; }); update(); });
    boxes().forEach(function (b) { b.addEventListener('change', update); });
    form.querySelectorAll('button[data-confirm]').forEach(function (btn) {
      btn.addEventListener('click', function (e) { if (!window.confirm(btn.getAttribute('data-confirm'))) e.preventDefault(); });
    });
    update();
  });
})();

/* Confirm on single buttons marked data-confirm (outside the bulk-action lists, which handle their own). */
(function () {
  document.querySelectorAll('button[data-confirm]').forEach(function (btn) {
    if (btn.closest('form[data-bulk]')) return;
    btn.addEventListener('click', function (e) { if (!window.confirm(btn.getAttribute('data-confirm'))) e.preventDefault(); });
  });
})();

/* Group chat: send without reloading, and show new messages every few seconds while the page is open. */
(function () {
  var chat = document.getElementById('chat');
  if (!chat || chat.getAttribute('data-after') === '') return;
  var form = document.getElementById('chat-form');
  var box = document.getElementById('chat-body');
  var err = document.getElementById('chat-err');
  var token = form ? form.querySelector('[name=csrf_token]').value : '';
  var after = parseInt(chat.getAttribute('data-after') || '0', 10);
  var first = parseInt(chat.getAttribute('data-first') || '0', 10);
  var removeUrl = chat.getAttribute('data-remove-url');
  var pinUrl = chat.getAttribute('data-pin-url');
  var pinsBox = document.getElementById('pins');
  var pinList = document.getElementById('pin-list');
  var busy = false;
  var ePanel = document.getElementById('emoji-panel'), eBtn = document.getElementById('emoji-btn');

  function nearBottom() { return window.innerHeight + window.scrollY >= document.body.scrollHeight - 160; }
  function toBottom() { var b = document.getElementById('bottom'); if (b) b.scrollIntoView({ block: 'end' }); }
  function lastDay() { var d = chat.querySelectorAll('.chat-day'); return d.length ? d[d.length - 1].getAttribute('data-day') : ''; }
  function fmtDay(iso) {
    var p = iso.split('-'); var m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return m[parseInt(p[1], 10) - 1] + ' ' + p[2] + ', ' + p[0];
  }
  function markRemoved(el) {
    el.classList.add('removed');
    var t = el.querySelector('.text'); if (t) t.textContent = 'Message removed';
    el.querySelectorAll('form, a[data-reply], .reply-quote').forEach(function (f) { f.remove(); });
    setPinned(el, false);
  }
  function pinForm(id, pinned) {
    var f = document.createElement('form');
    f.method = 'post'; f.action = pinUrl.replace(/\/0\/pin$/, '/' + id + '/pin');
    var h = document.createElement('input'); h.type = 'hidden'; h.name = 'csrf_token'; h.value = token; f.appendChild(h);
    var b = document.createElement('button'); b.className = 'rm'; b.setAttribute('data-pin', id); b.textContent = pinned ? 'Unpin' : 'Pin'; f.appendChild(b);
    return f;
  }
  function setPinned(el, on) {
    el.classList.toggle('is-pinned', on);
    var tag = el.querySelector('.pin-tag');
    if (on && !tag) { tag = document.createElement('span'); tag.className = 'pin-tag'; tag.textContent = '📌'; el.querySelector('.who').insertBefore(tag, el.querySelector('.who').firstChild); }
    if (!on && tag) tag.remove();
    var b = el.querySelector('button[data-pin]'); if (b) b.textContent = on ? 'Unpin' : 'Pin';
  }
  function renderPins(pins) {
    if (!pinList) return;
    pinList.textContent = '';
    pins.forEach(function (m) {
      var row = document.createElement('div'); row.className = 'pin-item'; row.setAttribute('data-id', m.id);
      var left = document.createElement('div');
      var a = document.createElement('a'); a.href = '#m' + m.id;
      var t = document.createElement('span'); t.className = 'text'; t.textContent = m.body; a.appendChild(t); left.appendChild(a);
      left.appendChild(document.createElement('br'));
      var sm = document.createElement('small'); sm.textContent = (m.mine ? 'You' : m.name) + ' · ' + m.when; left.appendChild(sm);
      row.appendChild(left);
      if (m.can_pin) row.appendChild(pinForm(m.id, true));
      pinList.appendChild(row);
    });
    pinsBox.hidden = !pins.length;
  }
  function removeForm(id) {
    var f = document.createElement('form');
    f.method = 'post'; f.action = removeUrl.replace(/\/0\/remove$/, '/' + id + '/remove');
    var h = document.createElement('input'); h.type = 'hidden'; h.name = 'csrf_token'; h.value = token; f.appendChild(h);
    var b = document.createElement('button'); b.className = 'rm'; b.textContent = 'Remove'; f.appendChild(b);
    f.addEventListener('submit', function (e) { if (!window.confirm('Remove this message?')) e.preventDefault(); });
    return f;
  }
  function avatarEl(id, name, url, initials, color, size) {
    var a;
    if (url) { a = document.createElement('img'); a.src = url; a.alt = ''; a.width = size; a.height = size; a.loading = 'lazy'; }
    else { a = document.createElement('span'); a.textContent = initials || '?'; a.className = 'avatar-initials'; a.style.background = color; a.style.fontSize = Math.round(size * 0.4) + 'px'; a.setAttribute('aria-hidden', 'true'); }
    a.className = 'avatar' + (url ? '' : ' avatar-initials');
    a.style.width = size + 'px'; a.style.height = size + 'px';
    return a;
  }
  function add(m) {
    if (chat.querySelector('.msg[data-id="' + m.id + '"]')) return;
    var empty = document.getElementById('chat-empty'); if (empty) empty.remove();
    if (m.day !== lastDay()) {
      var d = document.createElement('div'); d.className = 'chat-day'; d.setAttribute('data-day', m.day); d.textContent = fmtDay(m.day);
      chat.appendChild(d);
    }
    var el = document.createElement('div');
    el.className = 'msg' + (m.mine ? ' mine' : '') + (m.removed ? ' removed' : '') + (m.mentions_me ? ' mentioned' : '');
    el.setAttribute('data-id', m.id);
    var who = document.createElement('div'); who.className = 'who';
    var n = document.createElement('strong'); n.textContent = m.mine ? 'You' : m.name; who.appendChild(n);
    if (m.role && !m.mine) { var r = document.createElement('span'); r.textContent = m.role; who.appendChild(r); }
    var w = document.createElement('span'); w.textContent = m.when; who.appendChild(w);
    if (!m.removed) {
      var rp = document.createElement('a'); rp.className = 'rm'; rp.href = '?reply=' + m.id + '#chat-form';
      rp.setAttribute('data-reply', m.id); rp.setAttribute('data-reply-name', m.mine ? 'You' : m.name); rp.textContent = 'Reply';
      who.appendChild(rp);
    }
    if (m.can_pin) who.appendChild(pinForm(m.id, m.pinned));
    if (m.can_remove) who.appendChild(removeForm(m.id));
    var t = document.createElement('div'); t.className = 'text';
    if (m.removed) t.textContent = 'Message removed';
    else (m.parts || [{ t: m.body }]).forEach(function (p) {
      if (p.m) { var sp = document.createElement('span'); sp.className = 'mention' + (p.me ? ' me' : ''); sp.textContent = p.t; t.appendChild(sp); }
      else t.appendChild(document.createTextNode(p.t));
    });
    el.id = 'm' + m.id;
    el.appendChild(who);
    if (m.reply && !m.removed) {
      var q = document.createElement(m.reply.id ? 'a' : 'span');
      q.className = 'reply-quote' + (m.reply.removed ? ' gone' : '');
      if (m.reply.id) { q.href = '#m' + m.reply.id; q.setAttribute('data-jump', m.reply.id); }
      var qn = document.createElement('strong'); qn.textContent = m.reply.name ? (m.reply.mine ? 'You' : m.reply.name) : 'Reply';
      q.appendChild(qn); q.appendChild(document.createTextNode(m.reply.text)); el.appendChild(q);
    }
    el.appendChild(t);
    var row = document.createElement('div'); row.className = 'msg-row' + (m.mine ? ' mine' : '');
    if (!m.mine) row.appendChild(avatarEl(m.uid, m.name, m.avatar, m.initials, m.color, 30));
    row.appendChild(el); chat.appendChild(row);
    if (m.pinned) setPinned(el, true);
    if (!first) first = m.id;
  }
  function poll() {
    if (busy || document.hidden) return;
    busy = true;
    var url = chat.getAttribute('data-since-url') + '?after=' + after + '&first=' + first;
    fetch(url, { headers: { 'Accept': 'application/json' }, credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data) return;
        var stick = nearBottom();
        data.messages.forEach(function (m) { add(m); if (m.id > after) after = m.id; });
        data.removed.forEach(function (id) { var el = chat.querySelector('.msg[data-id="' + id + '"]'); if (el && !el.classList.contains('removed')) markRemoved(el); });
        if (data.pinned_ids) chat.querySelectorAll('.msg').forEach(function (el) {
          var on = data.pinned_ids.indexOf(parseInt(el.getAttribute('data-id'), 10)) !== -1;
          if (on !== el.classList.contains('is-pinned')) setPinned(el, on);
        });
        if (data.pins) renderPins(data.pins);
        if (data.messages.length && stick) toBottom();
      })
      .catch(function () {})
      .then(function () { busy = false; });
  }
  if (form) {
    form.addEventListener('submit', function (e) {
      if (e.target !== form) return;
      e.preventDefault();
      var text = box.value.trim(); if (!text) return;
      var fd = new FormData(form);
      err.textContent = '';
      form.querySelector('button.btn').disabled = true;
      if (ePanel) { ePanel.classList.remove('open'); eBtn.setAttribute('aria-expanded', 'false'); }
      fetch(form.action, { method: 'POST', body: fd, headers: { 'Accept': 'application/json', 'X-CSRF-Token': token }, credentials: 'same-origin' })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          if (!res.ok) { err.textContent = res.j.error || 'Not sent. Try again.'; return; }
          box.value = ''; clearReply(); if (typeof caret !== 'undefined') caret = [0, 0]; busy = false; poll(); setTimeout(toBottom, 300);
        })
        .catch(function () { err.textContent = 'Not sent. Check your connection and try again.'; })
        .then(function () { form.querySelector('button.btn').disabled = false; box.focus(); });
    });
    box.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !(mBox && !mBox.hidden) && window.matchMedia('(min-width: 800px)').matches) { e.preventDefault(); form.requestSubmit(); }
    });
  }
  /* pin / unpin without reloading */
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!/\/pin$/.test(f.getAttribute('action') || '')) return;
    e.preventDefault();
    fetch(f.action, { method: 'POST', body: new FormData(f), headers: { 'Accept': 'application/json', 'X-CSRF-Token': token }, credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (res) {
        if (!res) return;
        var id = f.action.match(/\/(\d+)\/pin$/)[1];
        chat.querySelectorAll('.msg').forEach(function (el) {
          var on = res.pins.some(function (p) { return String(p.id) === el.getAttribute('data-id'); });
          if (on !== el.classList.contains('is-pinned')) setPinned(el, on);
        });
        renderPins(res.pins);
        if (res.pinned) window.scrollTo({ top: 0, behavior: 'smooth' });
      });
  });
  /* replies */
  var replyBar = document.getElementById('reply-bar'), replyTo = document.getElementById('reply-to');
  function clearReply() { if (replyBar) { replyBar.hidden = true; replyTo.value = ''; } }
  function flash(el) { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); el.classList.add('flash-hl'); setTimeout(function () { el.classList.remove('flash-hl'); }, 1600); }
  chat.addEventListener('click', function (e) {
    var r = e.target.closest('a[data-reply]');
    if (r && replyBar) {
      e.preventDefault();
      var msg = r.closest('.msg'), txt = (msg.querySelector('.text').textContent || '').replace(/\s+/g, ' ').trim();
      replyTo.value = r.getAttribute('data-reply');
      document.getElementById('reply-name').textContent = r.getAttribute('data-reply-name');
      document.getElementById('reply-text').textContent = txt.length > 90 ? txt.slice(0, 89) + '…' : txt;
      replyBar.hidden = false; box.focus();
      return;
    }
    var j = e.target.closest('[data-jump]');
    if (j) {
      e.preventDefault();
      var target = document.getElementById('m' + j.getAttribute('data-jump'));
      if (target) flash(target);
    }
  });
  var cancel = document.getElementById('reply-cancel');
  if (cancel) cancel.addEventListener('click', function (e) { e.preventDefault(); clearReply(); box.focus(); });
  /* jump to a pinned message: briefly highlight it */
  if (pinList) pinList.addEventListener('click', function (e) {
    var a = e.target.closest('a'); if (!a) return;
    var el = document.getElementById(a.getAttribute('href').slice(1));
    if (!el) { e.preventDefault(); return; }
    el.classList.add('flash-hl'); setTimeout(function () { el.classList.remove('flash-hl'); }, 1600);
  });
  /* emoticons */
  if (eBtn && ePanel && box) {
    eBtn.addEventListener('click', function () {
      var open = ePanel.classList.toggle('open'); eBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    });
    ePanel.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-emoji]'); if (!b) return;
      var em = b.getAttribute('data-emoji');
      var s0 = Math.min(caret[0], box.value.length), s1 = Math.min(caret[1], box.value.length);
      box.value = box.value.slice(0, s0) + em + box.value.slice(s1);
      var pos = s0 + em.length; caret = [pos, pos]; box.setSelectionRange(pos, pos);
    });
    /* remember where the cursor was, since tapping an emoticon takes focus away from the message box */
    var caret = [box.value.length, box.value.length];
    ['input', 'keyup', 'click', 'select', 'focus'].forEach(function (ev) {
      box.addEventListener(ev, function () { caret = [box.selectionStart, box.selectionEnd]; });
    });
    box.addEventListener('blur', function () { caret = [box.selectionStart, box.selectionEnd]; });
  }
  /* @mentions: suggest names while typing "@..." */
  var mBox = document.getElementById('mention-box');
  if (mBox && box) {
    var folks = [];
    try { folks = JSON.parse(mBox.getAttribute('data-people') || '[]'); } catch (err) { folks = []; }
    var mStart = -1, mItems = [], mActive = 0;
    function hideM() { mBox.hidden = true; mStart = -1; mItems = []; }
    function pick(p) {
      var pos = box.selectionStart, before = box.value.slice(0, mStart), after = box.value.slice(pos);
      var ins = '@' + p.name + ' ';
      box.value = before + ins + after.replace(/^\s+/, '');
      var c = before.length + ins.length; box.setSelectionRange(c, c);
      if (typeof caret !== 'undefined') caret = [c, c];
      hideM(); box.focus();
    }
    function showM(list) {
      mBox.textContent = ''; mItems = list; mActive = 0;
      list.forEach(function (p, i) {
        var b = document.createElement('button'); b.type = 'button'; b.setAttribute('role', 'option');
        if (i === 0) b.className = 'active';
        b.appendChild(avatarEl(p.id, p.name, p.avatar, p.initials, p.color, 26));
        var n = document.createElement('span'); n.textContent = p.name; b.appendChild(n);
        b.addEventListener('mousedown', function (e) { e.preventDefault(); pick(p); });
        mBox.appendChild(b);
      });
      mBox.hidden = !list.length;
    }
    function check() {
      var pos = box.selectionStart, upto = box.value.slice(0, pos);
      var m = upto.match(/(^|\s)@([^@\n]{0,30})$/);
      if (!m) { hideM(); return; }
      var q = m[2].toLowerCase();
      var list = folks.filter(function (p) {
        var n = p.name.toLowerCase();
        return !q || n.indexOf(q) === 0 || n.split(/\s+/).some(function (w) { return w.indexOf(q) === 0; }) || (q.length > 2 && n.indexOf(q) !== -1);
      }).slice(0, 6);
      if (!list.length && /\s/.test(q)) { hideM(); return; }
      mStart = pos - m[2].length - 1;
      showM(list);
    }
    box.addEventListener('input', check);
    box.addEventListener('click', check);
    box.addEventListener('blur', function () { setTimeout(hideM, 150); });
    box.addEventListener('keydown', function (e) {
      if (mBox.hidden || !mItems.length) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        mActive = (mActive + (e.key === 'ArrowDown' ? 1 : mItems.length - 1)) % mItems.length;
        Array.prototype.forEach.call(mBox.children, function (b, i) { b.className = i === mActive ? 'active' : ''; });
      } else if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault(); e.stopImmediatePropagation(); pick(mItems[mActive]);
      } else if (e.key === 'Escape') { hideM(); }
    });
  }
  toBottom();
  setInterval(poll, 6000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
})();

/* Account menu: close when clicking elsewhere or pressing Escape. */
(function () {
  var m = document.getElementById('me-menu');
  if (!m) return;
  document.addEventListener('click', function (e) { if (m.open && !m.contains(e.target)) m.open = false; });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && m.open) { m.open = false; m.querySelector('summary').focus(); } });
})();


/* New outside work: several cases in one go (+ Add another case / Remove). */
(function () {
  var wrap = document.getElementById('case-blocks');
  var add = document.getElementById('add-case');
  if (!wrap || !add) return;
  function renumber() {
    var blocks = wrap.querySelectorAll('.case-block');
    blocks.forEach(function (b, i) {
      var t = b.querySelector('.case-n'); if (t) t.textContent = (wrap.getAttribute('data-label') || 'Case') + ' ' + (i + 1);
      var r = b.querySelector('.case-remove'); if (r) r.hidden = blocks.length < 2;
      b.querySelectorAll('[data-id]').forEach(function (el) { el.id = el.getAttribute('data-id') + i; });
      b.querySelectorAll('label[data-for]').forEach(function (l) { l.htmlFor = l.getAttribute('data-for') + i; });
      b.querySelectorAll('input[name="x_case"]').forEach(function (h) { h.value = i; });   // which case each charge belongs to
    });
  }
  add.addEventListener('click', function () {
    var blocks = wrap.querySelectorAll('.case-block');
    var last = blocks[blocks.length - 1];
    var b = last.cloneNode(true);
    b.querySelectorAll('input, textarea').forEach(function (el) { el.value = el.name === 'units' ? '1' : ''; });
    b.querySelectorAll('select').forEach(function (el) { if (el.name !== 'case_type') el.selectedIndex = 0; });
    b.querySelectorAll('.field-error').forEach(function (el) { el.remove(); });
    b.querySelectorAll('.field.error').forEach(function (el) { el.classList.remove('error'); });
    b.querySelectorAll('.extra-row').forEach(function (el) { el.remove(); });
    b.querySelectorAll('.mat-new').forEach(function (el) { el.hidden = true; el.value = ''; });
    b.querySelectorAll('select[name="material"]').forEach(function (el) { el.selectedIndex = 0; });

    wrap.appendChild(b); renumber();
    var f = b.querySelector('select[name="case_type"]'); if (f) f.focus();
  });
  var tpl = document.getElementById('extra-row-tpl');
  document.addEventListener('click', function (e) {
    var a = e.target.closest('.add-extra');
    if (a && tpl) {
      var rows = a.closest('.extras').querySelector('.extra-rows');
      rows.appendChild(tpl.content.cloneNode(true));
      var last = rows.lastElementChild; var inp = last && last.querySelector('[name="x_desc"]'); if (inp) inp.focus();
      return;
    }
    var x = e.target.closest('.extra-remove');
    if (x) { x.closest('.extra-row').remove(); }
  });
  wrap.addEventListener('click', function (e) {
    var r = e.target.closest('.case-remove'); if (!r) return;
    if (wrap.querySelectorAll('.case-block').length < 2) return;
    r.closest('.case-block').remove(); renumber();
  });
  renumber();
})();



/* Material: “+ New material…” shows a box to type it. */
document.addEventListener('change', function (e) {
  var sel = e.target;
  if (!sel.matches || !sel.matches('select[name="material"]')) return;
  var box = sel.parentNode.querySelector('.mat-new');
  if (!box) return;
  box.hidden = sel.value !== '__new__';
  if (!box.hidden) box.focus(); else box.value = '';
});

/* Patient search: suggest names while typing (sent by POST, so names stay out of web addresses) */
(function () {
  document.querySelectorAll('input[data-suggest]').forEach(function (input) { wire(input); });
  function wire(input) {
  // data-suggest-pick="<hidden input id>": picking a name fills this field and the hidden patient id (no page change)
  var pickEl = input.dataset.suggestPick ? document.getElementById(input.dataset.suggestPick) : null;
  var chartEl = input.dataset.suggestChart ? document.getElementById(input.dataset.suggestChart) : null;
  function choose(a) {
    if (!pickEl) { window.location = a.href; return; }
    input.value = a.dataset.name; pickEl.value = a.dataset.id;
    if (chartEl) chartEl.value = a.dataset.chart || '';
    hide();
  }
  if (pickEl) input.addEventListener('input', function () { pickEl.value = ''; if (chartEl) chartEl.value = ''; });
  var box = document.getElementById(input.getAttribute('aria-controls'));
  var form = input.form;
  var token = form && form.querySelector('[name=csrf_token]') ? form.querySelector('[name=csrf_token]').value : '';
  var timer = null, seq = 0, links = [], active = -1;
  function hide() { box.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; }
  function mark(i) {
    links.forEach(function (a, j) { a.className = j === i ? 'active' : ''; a.setAttribute('aria-selected', j === i ? 'true' : 'false'); });
    active = i;
  }
  function show(results, q) {
    box.textContent = ''; links = []; active = -1;
    if (!results.length) {
      var d = document.createElement('div'); d.className = 'none'; d.textContent = 'No patient found for “' + q + '”. Try fewer letters or another part of the name.';
      box.appendChild(d);
    }
    results.forEach(function (r) {
      var a = document.createElement('a'); a.href = r.url; a.setAttribute('role', 'option');
      a.dataset.id = r.id; a.dataset.name = r.name; a.dataset.chart = r.chart_no || '';
      if (pickEl) {
        a.addEventListener('mousedown', function (e) { e.preventDefault(); choose(a); });
        a.addEventListener('click', function (e) { e.preventDefault(); choose(a); });
      }
      var n = document.createElement('span'); n.textContent = r.name; a.appendChild(n);
      var m = document.createElement('small'); m.textContent = [r.chart_no, r.branch].filter(Boolean).join(' · '); a.appendChild(m);
      box.appendChild(a); links.push(a);
    });
    box.hidden = false; input.setAttribute('aria-expanded', 'true');
  }
  function ask() {
    var q = input.value.trim();
    if (q.length < 2) { hide(); return; }
    var mine = ++seq, fd = new FormData(); fd.append('q', q);
    fetch(input.getAttribute('data-suggest'), { method: 'POST', body: fd, credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'X-CSRF-Token': token } })
      .then(function (r) { return r.ok ? r.json() : { results: [] }; })
      .then(function (d) { if (mine === seq && document.activeElement === input) show(d.results || [], q); })
      .catch(function () {});
  }
  input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(ask, 200); });
  input.addEventListener('focus', function () { if (input.value.trim().length >= 2) ask(); });
  input.addEventListener('keydown', function (e) {
    if (box.hidden) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); if (links.length) mark((active + 1) % links.length); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); if (links.length) mark((active - 1 + links.length) % links.length); }
    else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); choose(links[active]); }
    else if (e.key === 'Escape') { hide(); }
  });
  input.addEventListener('blur', function () { setTimeout(hide, 150); });
  }
})();

/* Dental chart: tap the surfaces of the big tooth; they colour in the chosen finding's colour */
(function () {
  var svg = document.getElementById('tooth-preview');
  if (!svg) return;
  var form = svg.closest('form'), toothSel = form.querySelector('[name=tooth]'), condSel = form.querySelector('[name=condition]');
  var regions = {}, fills = {};
  try { regions = JSON.parse(svg.getAttribute('data-regions') || '{}'); fills = JSON.parse(svg.getAttribute('data-fills') || '{}'); } catch (e) { return; }
  var names = { M: 'Mesial', O: 'Occlusal / incisal', D: 'Distal', B: 'Buccal / facial', L: 'Lingual / palatal' };
  function box(k) { return form.querySelector('input[data-surface="' + k + '"]'); }
  function surfaceAt(pos) { var rg = regions[toothSel.value] || regions['11'] || {}; return rg[pos]; }
  function paint() {
    var fill = fills[condSel.value] || 'f-sel';
    svg.classList.remove('m-x', 'm-x-red', 'm-ring', 'm-ring-red', 'm-ring-solid');
    Array.prototype.forEach.call(svg.querySelectorAll('[data-pos]'), function (el) {
      var k = surfaceAt(el.getAttribute('data-pos')), b = box(k);
      el.setAttribute('class', 'seg' + (b && b.checked ? ' ' + fill : ''));
      var t = el.querySelector('title'); if (t) t.textContent = names[k] || k;
    });
    Array.prototype.forEach.call(svg.querySelectorAll('.t-x, .t-ring'), function (el) { el.remove(); });
  }
  svg.addEventListener('click', function (e) {
    var el = e.target.closest('[data-pos]');
    if (!el) return;
    var b = box(surfaceAt(el.getAttribute('data-pos')));
    if (b) { b.checked = !b.checked; paint(); }
  });
  form.addEventListener('change', function (e) { if (e.target === toothSel || e.target === condSel || e.target.hasAttribute('data-surface')) paint(); });
  paint();
})();

/* Dental chart: pick a tooth, choose finding + surfaces; moving to another tooth keeps it as a draft (shown on the chart, dashed).
   One save records every tooth marked. Tapping a marked tooth again brings its draft back into the form. */
(function () {
  var svg = document.getElementById('tooth-preview');
  if (!svg) return;
  var form = svg.closest('form'), toothSel = form.querySelector('[name=tooth]'), condSel = form.querySelector('[name=condition]');
  var batch = form.querySelector('.chart-batch'), list = document.getElementById('chart-pending'), hidden = document.getElementById('chart-items');
  var saveBtn = document.getElementById('chart-save'), noteIn = form.querySelector('[name=note]'), histCard = document.getElementById('tooth-hist');
  var regions = {}, fills = {}, tags = {}, marks = {}, hist = {};
  try {
    regions = JSON.parse(svg.getAttribute('data-regions') || '{}'); fills = JSON.parse(svg.getAttribute('data-fills') || '{}');
    tags = JSON.parse(svg.getAttribute('data-tags') || '{}'); marks = JSON.parse(svg.getAttribute('data-marks') || '{}');
    hist = histCard ? JSON.parse(histCard.getAttribute('data-hist') || '{}') : {};
  } catch (e) { return; }
  batch.hidden = false;
  var drafts = {}, order = [], original = {}, cur = toothSel.value, touched = false, quiet = false;
  function chartTooth(t) { return document.querySelector('.odo a.otooth[href*="tooth=' + t + '#"]'); }
  function boxes() { return form.querySelectorAll('input[data-surface]'); }
  function surfacesNow() { return Array.prototype.filter.call(boxes(), function (b) { return b.checked; }).map(function (b) { return b.getAttribute('data-surface'); }).join(''); }
  function formItem() { return { tooth: cur, condition: condSel.value, surfaces: surfacesNow(), note: (noteIn.value || '').trim() }; }
  function condLabel(c) { var o = condSel.querySelector('option[value="' + c + '"]'); return o ? o.textContent : c; }
  function drawOn(t, item) {
    var a = chartTooth(t); if (!a) return;
    if (!(t in original)) original[t] = a.innerHTML;
    a.innerHTML = original[t];
    if (!item) { a.classList.remove('pending'); return; }
    var s = a.querySelector('svg'), rg = regions[t] || {}, fill = fills[item.condition] || 'f-sel', mk = marks[item.condition] || '';
    if (item.surfaces) {
      Array.prototype.forEach.call(s.querySelectorAll('[data-pos]'), function (el) {
        if (item.surfaces.indexOf(rg[el.getAttribute('data-pos')]) !== -1) el.setAttribute('class', 'seg ' + fill);
      });
    } else {
      Array.prototype.forEach.call(s.querySelectorAll('[data-pos]'), function (el) { el.setAttribute('class', 'seg' + (fills[item.condition] ? ' ' + fill : '')); });
      s.setAttribute('class', 'tsvg' + (mk ? ' m-' + mk : ''));
      Array.prototype.forEach.call(s.querySelectorAll('.t-x, .t-ring'), function (el) { el.remove(); });
      var ns = 'http://www.w3.org/2000/svg';
      if (mk.indexOf('x') === 0) { var x = document.createElementNS(ns, 'path'); x.setAttribute('class', 't-x'); x.setAttribute('d', 'M8 8 L36 36 M36 8 L8 36'); s.appendChild(x); }
      else if (mk.indexOf('ring') === 0) { var c = document.createElementNS(ns, 'circle'); c.setAttribute('class', 't-ring'); c.setAttribute('cx', 22); c.setAttribute('cy', 22); c.setAttribute('r', 21.5); s.appendChild(c); }
    }
    a.querySelector('.otag').textContent = tags[item.condition] || '';
    a.classList.add('pending');
  }
  function all() {   /* every tooth marked, in the order they were done, with the current one as it is in the form */
    var out = order.filter(function (t) { return drafts[t] && t !== cur; }).map(function (t) { return drafts[t]; });
    if (touched) out.push(formItem());
    return out;
  }
  function renderList() {
    list.textContent = '';
    var items = all();
    items.forEach(function (p) {
      var li = document.createElement('li'); li.className = 'row between' + (p.tooth === cur ? ' current' : '');
      var sp = document.createElement('a'); sp.href = '#rec'; sp.textContent = 'Tooth ' + p.tooth + ' · ' + condLabel(p.condition) + (p.surfaces ? ' (' + p.surfaces + ')' : '') + (p.note ? ' · ' + p.note : '');
      sp.addEventListener('click', function (e) { e.preventDefault(); go(p.tooth); });
      var b = document.createElement('button'); b.type = 'button'; b.className = 'btn btn-ghost btn-sm'; b.textContent = '✕'; b.setAttribute('aria-label', 'Remove tooth ' + p.tooth);
      b.addEventListener('click', function () {
        delete drafts[p.tooth]; order = order.filter(function (t) { return t !== p.tooth; });
        if (p.tooth === cur) { Array.prototype.forEach.call(boxes(), function (x) { x.checked = false; }); noteIn.value = ''; quiet = true; condSel.dispatchEvent(new Event('change', { bubbles: true })); quiet = false; touched = false; }
        drawOn(p.tooth, null); renderList();
      });
      li.appendChild(sp); li.appendChild(b); list.appendChild(li);
    });
    batch.querySelector('.chart-none').hidden = items.length > 0;
    saveBtn.textContent = items.length > 1 ? 'Save all to chart (' + items.length + ' teeth)' : 'Save to chart';
  }
  function showHistory(t) {
    if (!histCard) return;
    histCard.textContent = '';
    var h = document.createElement('h2'); h.textContent = 'Tooth ' + t; histCard.appendChild(h);
    var rows = hist[t] || [];
    if (!rows.length) { var p = document.createElement('p'); p.className = 'muted'; p.textContent = 'Nothing recorded for this tooth yet.'; histCard.appendChild(p); }
    var ul = document.createElement('ul'); ul.className = 'list-plain';
    rows.forEach(function (r) {
      var li = document.createElement('li'), st = document.createElement('strong'); st.textContent = r.l; li.appendChild(st);
      if (r.s) li.appendChild(document.createTextNode(' · ' + r.s));
      if (r.n) { li.appendChild(document.createElement('br')); var n = document.createElement('small'); n.textContent = r.n; li.appendChild(n); }
      li.appendChild(document.createElement('br')); var m = document.createElement('small'); m.className = 'muted'; m.textContent = r.d + (r.b ? ' · ' + r.b : ''); li.appendChild(m);
      ul.appendChild(li);
    });
    histCard.appendChild(ul);
    var more = document.createElement('a'); more.href = '?tab=chart&tooth=' + t + '#rec'; more.className = 'btn btn-ghost btn-sm mt-1';
    more.textContent = 'Open full history (photos, delete)'; histCard.appendChild(more);
  }
  /* leave the current tooth (keeping what was chosen) and open tooth t */
  function go(t) {
    if (touched) { drafts[cur] = formItem(); if (order.indexOf(cur) === -1) order.push(cur); }
    cur = t; toothSel.value = t;
    var d = drafts[t];
    Array.prototype.forEach.call(boxes(), function (b) { b.checked = !!(d && d.surfaces.indexOf(b.getAttribute('data-surface')) !== -1); });
    noteIn.value = d ? d.note : '';
    if (d) condSel.value = d.condition;
    quiet = true; condSel.dispatchEvent(new Event('change', { bubbles: true })); quiet = false;   /* repaints the big tooth */
    touched = !!d;
    Array.prototype.forEach.call(document.querySelectorAll('.odo a.otooth.selected'), function (a) { a.classList.remove('selected'); });
    var a = chartTooth(t); if (a) a.classList.add('selected');
    showHistory(t); renderList();
  }
  document.querySelector('.odo').addEventListener('click', function (e) {
    var a = e.target.closest('a.otooth'); if (!a) return;
    e.preventDefault();
    var m = a.getAttribute('href').match(/tooth=(\d+)/); if (m && m[1] !== cur) go(m[1]);
    var r = form.getBoundingClientRect(); if (r.top > window.innerHeight || r.bottom < 0) form.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  toothSel.addEventListener('change', function () { if (!quiet && toothSel.value !== cur) { var t = toothSel.value; toothSel.value = cur; go(t); } });
  /* anything chosen for the tooth: draw it on the chart now */
  function changed() {
    if (quiet) return;
    touched = true; drawOn(cur, formItem()); renderList();
  }
  condSel.addEventListener('change', changed);
  noteIn.addEventListener('input', changed);
  form.addEventListener('change', function (e) { if (e.target.hasAttribute && e.target.hasAttribute('data-surface')) changed(e); });
  svg.addEventListener('click', function (e) { if (e.target.closest('[data-pos]')) setTimeout(changed, 0); });
  form.addEventListener('submit', function () {
    var items = all();
    hidden.value = items.length > 1 || (items.length === 1 && items[0].tooth !== toothSel.value) ? JSON.stringify(items) : '';
    drafts = {}; order = []; touched = false;
  });
  window.addEventListener('beforeunload', function (e) { if (all().length) { e.preventDefault(); e.returnValue = ''; } });
  renderList();
})();

/* Backup restore: send the chosen .zip in pieces (any size), then open the review page. */
(function () {
  var form = document.querySelector('form[data-restore-upload]');
  if (!form) return;
  var CHUNK = 8 * 1024 * 1024;
  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var file = form.querySelector('input[type=file]').files[0];
    if (!file) return;
    var token = form.querySelector('[name=csrf_token]').value;
    var btn = form.querySelector('button'), box = form.querySelector('.rs-progress'), bar = box.querySelector('.rs-bar span'), msg = box.querySelector('[data-restore-msg]');
    var base = form.getAttribute('action').replace(/\/start$/, '');
    function post(url, body, type) {
      var h = { 'X-CSRF-Token': token, 'Accept': 'application/json' };
      if (type) h['Content-Type'] = type;
      return fetch(url, { method: 'POST', body: body, headers: h, credentials: 'same-origin' }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) { if (!r.ok) throw new Error(j.error || ('Error ' + r.status)); return j; });
      });
    }
    function fail(err) { msg.textContent = 'Upload stopped: ' + err.message + ' Try again.'; btn.disabled = false; }
    btn.disabled = true; box.hidden = false; msg.textContent = 'Starting…';
    var fd = new FormData(); fd.append('name', file.name);
    post(form.getAttribute('action'), fd).then(function (j) {
      var id = j.id, offset = 0;
      function next() {
        if (offset >= file.size) {
          msg.textContent = 'Checking the backup…';
          return post(base + '/' + id + '/finish', new FormData()).then(function (j2) { window.location = j2.next; });
        }
        var piece = file.slice(offset, offset + CHUNK);
        return post(base + '/' + id + '/chunk?offset=' + offset, piece, 'application/octet-stream').then(function (j2) {
          offset = j2.size;
          var pct = Math.round(100 * offset / file.size);
          bar.style.width = pct + '%';
          msg.textContent = 'Uploading… ' + pct + '% of ' + (file.size / 1048576).toFixed(1) + ' MB';
          return next();
        });
      }
      return next();
    }).catch(fail);
  });
})();

// Sound alerts: new online booking requests (front desk) and new lab cases
// (people assigned to a lab). Polls small counts-only endpoints (no patient
// details), plays a short generated chime, then says what arrived with the
// computer's own built-in voice. On/off is remembered on this computer only.
(function () {
  var btn = document.getElementById('req-sound');
  if (!btn || !window.fetch) return;
  var uid = btn.getAttribute('data-user');
  var KEY_ON = 'dh-req-sound-' + uid;
  var EVERY = 30000;
  var ctx = null, timer = null, baseTitle = document.title;

  function get(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function set(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* private mode */ } }
  function isOn() { return get(KEY_ON) === '1'; }

  function where(b) {
    if (!b || !b.length) return '';
    return b.length === 1 ? b[0] + ' branch' : b.slice(0, -1).join(', ') + ' and ' + b[b.length - 1];
  }
  var feeds = [];
  if (btn.getAttribute('data-pulse')) {
    feeds.push({
      url: btn.getAttribute('data-pulse'), seen: 'dh-req-seen-' + uid,
      title: 'New online booking request', tag: 'dh-booking-request', notes: [880, 1318.5, 1760],
      text: function (j) {
        var n = j.new || 1, w = where(j.branches);
        return (n === 1 ? 'New online booking request' : n + ' new online booking requests') + (w ? ' for ' + w : '') + '. Please check Online bookings.';
      }
    });
  }
  if (btn.getAttribute('data-lab-pulse')) {
    feeds.push({
      url: btn.getAttribute('data-lab-pulse'), seen: 'dh-lab-seen-' + uid,
      title: 'New lab case', tag: 'dh-lab-case', notes: [659.25, 987.77, 1318.5],
      text: function (j) {
        var n = j.new || 1, w = where(j.branches);
        return (n === 1 ? 'New lab case' : n + ' new lab cases') + (w ? ' from ' + w : '') + '. Please check Branch cases.';
      }
    });
  }
  if (!feeds.length) return;

  function audio() {
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    if (!ctx) ctx = new AC();
    if (ctx.state === 'suspended') ctx.resume();
    return ctx;
  }

  function chime(notes) {
    var a = audio();
    if (!a || a.state !== 'running') { showState(); return false; }
    var t = a.currentTime;
    (notes || [880, 1318.5, 1760]).forEach(function (f, i) {
      var at = i * 0.18, o = a.createOscillator(), gn = a.createGain();
      o.type = 'sine';
      o.frequency.value = f;
      gn.gain.setValueAtTime(0.0001, t + at);
      gn.gain.exponentialRampToValueAtTime(0.35, t + at + 0.02);
      gn.gain.exponentialRampToValueAtTime(0.0001, t + at + 0.6);
      o.connect(gn); gn.connect(a.destination);
      o.start(t + at); o.stop(t + at + 0.65);
    });
    return true;
  }

  // Only voices installed on this computer, so the text never goes to an
  // outside speech service. It says branch names only, never patient names.
  function pickVoice() {
    if (!window.speechSynthesis) return null;
    var vs = window.speechSynthesis.getVoices() || [];
    var pref = [/en-PH/i, /fil/i, /en-US/i, /en-GB/i, /^en/i];
    for (var i = 0; i < pref.length; i++) {
      for (var k = 0; k < vs.length; k++) {
        if (vs[k].localService && pref[i].test(vs[k].lang)) return vs[k];
      }
    }
    for (var m = 0; m < vs.length; m++) { if (vs[m].localService) return vs[m]; }
    return null;
  }
  function say(text) {
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
    var voice = pickVoice();
    if (!voice) return;
    var u = new SpeechSynthesisUtterance(text);
    u.voice = voice; u.lang = voice.lang; u.rate = 0.95; u.volume = 1;
    window.speechSynthesis.speak(u);  // queued, so two alerts play one after the other
  }
  if (window.speechSynthesis) { window.speechSynthesis.getVoices(); }

  function showState() {
    var on = isOn();
    var blocked = on && ctx && ctx.state !== 'running';
    btn.hidden = false;
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    btn.classList.toggle('req-blocked', !!blocked);
    btn.innerHTML = on
      ? (blocked ? '🔇 <span class="req-text">Click to allow sound</span>' : '🔊 <span class="req-text">Sound alerts on</span>')
      : '🔈 <span class="req-text">Sound alerts off</span>';
    var what = feeds.map(function (f) { return f.title.toLowerCase(); }).join(' or ');
    btn.title = on ? 'A sound plays for each ' + what + '. Click to turn it off.'
                   : 'Play a sound for each ' + what;
  }

  function desktop(f, label, link) {
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    try {
      var n = new Notification(f.title, { body: label || 'Open the system to review it.', tag: f.tag });
      n.onclick = function () { window.focus(); window.location = link; n.close(); };
    } catch (e) { /* some browsers only allow this from a service worker */ }
  }

  var nextFree = 0;
  function alertFor(f, j) {
    var nowMs = Date.now(), wait = Math.max(0, nextFree - nowMs);
    nextFree = nowMs + wait + 4500;  // keep two alerts from talking over each other
    setTimeout(function () {
      if (chime(f.notes)) setTimeout(function () { say(f.text(j)); }, 1100);
      desktop(f, j.label, j.url);
      btn.classList.remove('req-new'); void btn.offsetWidth; btn.classList.add('req-new');
      document.title = '(' + (j.new || 1) + ') ' + f.title + ' · ' + baseTitle;
    }, wait);
  }

  function check(f) {
    var seenNow = get(f.seen) || '';
    return fetch(f.url + (seenNow ? '?after=' + encodeURIComponent(seenNow) : ''), { credentials: 'same-origin', cache: 'no-store', headers: { 'Accept': 'application/json' } })
      .then(function (r) {
        var type = r.headers.get('Content-Type') || '';
        if (!r.ok || type.indexOf('application/json') === -1) throw new Error('signed out');
        return r.json();
      })
      .then(function (j) {
        var seen = parseInt(get(f.seen) || '0', 10);
        if (!get(f.seen)) { set(f.seen, String(j.latest)); return; }
        if (j.latest > seen) {
          set(f.seen, String(j.latest));
          if (j.new > 0) alertFor(f, j);
        }
      });
  }
  function checkAll() {
    feeds.forEach(function (f) {
      check(f).catch(function () {
        stop();
        btn.title = 'Sound alerts paused: please sign in again.';
      });
    });
  }

  function start() {
    if (timer) return;
    checkAll();
    timer = setInterval(checkAll, EVERY);
  }
  function stop() { if (timer) { clearInterval(timer); timer = null; } }

  btn.addEventListener('click', function () {
    if (isOn() && (!ctx || ctx.state === 'running')) {
      set(KEY_ON, '0'); stop(); showState(); return;
    }
    set(KEY_ON, '1');
    audio();
    if ('Notification' in window && Notification.permission === 'default') {
      try { Notification.requestPermission(); } catch (e) { /* ignore */ }
    }
    setTimeout(function () { chime(feeds[0].notes); showState(); }, 60);
    setTimeout(function () { say('Sound alerts are on.'); }, 1150);
    start();
  });

  // Browsers keep sound muted until someone clicks or types on the page.
  function unlock(e) {
    if (!isOn() || btn.contains(e.target)) return;
    if (audio()) { setTimeout(showState, 60); }
  }
  document.addEventListener('pointerdown', unlock, true);
  document.addEventListener('keydown', unlock, true);
  window.addEventListener('focus', function () { document.title = baseTitle; });
  document.addEventListener('visibilitychange', function () { if (!document.hidden) document.title = baseTitle; });

  if (isOn()) { audio(); start(); }
  showState();
})();


// Login: show/hide the password, and remember the email on this computer (the email only; the password is
// never stored by the system: the browser's own password manager offers to save it).
(function () {
  var form = document.querySelector('form[data-login]');
  if (!form) return;
  var KEY = 'dh-login-email';
  var email = form.querySelector('input[name=email]');
  var pw = form.querySelector('input[name=password]');
  var remember = form.querySelector('[data-remember-email]');
  var toggle = form.querySelector('[data-pw-toggle]');
  var saved = null;
  try { saved = window.localStorage.getItem(KEY); } catch (e) { /* storage blocked */ }
  if (saved && email && !email.value) {
    email.value = saved;
    if (pw) pw.focus();
  }
  if (remember) remember.checked = !!saved;
  form.addEventListener('submit', function () {
    try {
      if (remember && remember.checked && email && email.value) window.localStorage.setItem(KEY, email.value.trim());
      else window.localStorage.removeItem(KEY);
    } catch (e) { /* storage blocked */ }
  });
  if (toggle && pw) {
    toggle.addEventListener('click', function () {
      var show = pw.type === 'password';
      pw.type = show ? 'text' : 'password';
      toggle.textContent = show ? 'Hide' : 'Show';
      toggle.setAttribute('aria-pressed', show ? 'true' : 'false');
      pw.focus();
    });
    // never leave the password visible when the form is sent
    form.addEventListener('submit', function () { pw.type = 'password'; });
  }
})();


// Patient Uploads tab: send up to 20 files, one request per file (keeps each upload small and shows progress).
(function () {
  var form = document.querySelector('form[data-doc-upload]');
  if (!form || !window.fetch || !window.FormData) return;
  var input = form.querySelector('input[type=file]');
  var list = document.querySelector('[data-doc-progress]');
  var max = parseInt(form.getAttribute('data-max') || '20', 10);
  form.addEventListener('submit', function (ev) {
    var files = Array.prototype.slice.call(input.files || []);
    if (!files.length) return;
    ev.preventDefault();
    if (files.length > max) {
      list.hidden = false;
      list.innerHTML = '';
      var li = document.createElement('li');
      li.className = 'text-danger';
      li.textContent = 'You chose ' + files.length + ' files. Upload up to ' + max + ' at a time.';
      list.appendChild(li);
      return;
    }
    var btn = form.querySelector('button');
    btn.disabled = true;
    list.hidden = false;
    list.innerHTML = '';
    var rows = files.map(function (f) {
      var li = document.createElement('li');
      li.textContent = '⏳ ' + f.name;
      list.appendChild(li);
      return li;
    });
    var failed = 0, i = 0;
    function next() {
      if (i >= files.length) {
        if (!failed) { window.location = form.getAttribute('action').replace(/\/documents$/, '') + '?tab=documents'; return; }
        btn.disabled = false;
        var li = document.createElement('li');
        li.innerHTML = '<a href="?tab=documents">Refresh the list</a> to see the files that were uploaded.';
        list.appendChild(li);
        return;
      }
      var f = files[i], row = rows[i];
      var fd = new FormData();
      fd.append('csrf_token', form.querySelector('input[name=csrf_token]').value);
      fd.append('category', form.querySelector('[name=category]').value);
      fd.append('title', form.querySelector('[name=title]').value);
      if (files.length > 1) fd.append('n', String(i + 1));
      fd.append('files', f, f.name);
      row.textContent = '⬆️ ' + f.name + ' (' + (i + 1) + ' of ' + files.length + ')';
      fetch(form.getAttribute('action'), { method: 'POST', body: fd, credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch', 'Accept': 'application/json' } })
        .then(function (r) { return r.json().catch(function () { return { ok: false, error: r.status === 413 ? 'File too big' : 'Upload failed' }; }); })
        .then(function (j) {
          if (j.ok) { row.textContent = '✅ ' + f.name; }
          else { failed++; row.className = 'text-danger'; row.textContent = '❌ ' + (j.error || ('Could not upload ' + f.name)); }
        })
        .catch(function () { failed++; row.className = 'text-danger'; row.textContent = '❌ ' + f.name + ': connection problem'; })
        .then(function () { i++; next(); });
    }
    next();
  });
})();

// X-ray form: outside-dentist fields, price from the price list, more lines
(function () {
  var req = document.querySelector('[data-xr-requested]');
  if (!req) return;
  function sync() {
    var v = req.value;
    document.querySelectorAll('[data-xr-new]').forEach(function (el) { el.hidden = v !== 'new'; });
    document.querySelectorAll('[data-xr-rebate]').forEach(function (el) { el.hidden = !(v === 'new' || v.indexOf('r:') === 0); });
  }
  req.addEventListener('change', sync);
  sync();
  document.querySelectorAll('[data-xr-type]').forEach(function (sel) {
    sel.addEventListener('change', function () {
      var opt = sel.options[sel.selectedIndex];
      var price = sel.closest('tr').querySelector('input[name^="price_"]');
      if (price && opt) price.placeholder = opt.getAttribute('data-price') || 'enter price';
    });
  });
  var more = document.querySelector('[data-xr-more]');
  if (more) more.addEventListener('click', function () {
    var row = document.querySelector('tr[data-xr-extra][hidden]');
    if (row) row.hidden = false;
    if (!document.querySelector('tr[data-xr-extra][hidden]')) more.hidden = true;
  });
})();

// Merchandise sale form: price from the price list, more lines
(function () {
  var sels = document.querySelectorAll('[data-ms-product]');
  if (!sels.length) return;
  sels.forEach(function (sel) {
    sel.addEventListener('change', function () {
      var opt = sel.options[sel.selectedIndex];
      var price = sel.closest('tr').querySelector('input[name^="price_"]');
      if (price && opt) price.placeholder = opt.getAttribute('data-price') || 'enter price';
    });
  });
  var more = document.querySelector('[data-ms-more]');
  if (more) more.addEventListener('click', function () {
    var row = document.querySelector('tr[data-ms-extra][hidden]');
    if (row) row.hidden = false;
    if (!document.querySelector('tr[data-ms-extra][hidden]')) more.hidden = true;
  });
  // running total: each line (price typed, else the price list) and the sale's total after discount; ₱0 when free
  var box = document.querySelector('[data-ms-summary]');
  var form = sels[0].closest('form');
  function num(v) { var n = parseFloat(String(v || '').replace(/[,₱\s]/g, '')); return isNaN(n) ? null : n; }
  function peso(n) { return '₱' + n.toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function recalc() {
    var items = 0, sub = 0;
    sels.forEach(function (sel) {
      var tr = sel.closest('tr'), cell = tr.querySelector('[data-ms-line-total]');
      var opt = sel.options[sel.selectedIndex], qty = num(tr.querySelector('input[name^="qty_"]').value);
      var priceIn = tr.querySelector('input[name^="price_"]'), price = num(priceIn.value);
      if (price === null && opt) price = num(opt.getAttribute('data-price'));
      if (!sel.value || !qty || qty <= 0 || price === null) { if (cell) cell.textContent = '—'; return; }
      items += qty; sub += qty * price;
      if (cell) cell.textContent = peso(qty * price);
    });
    if (!box) return;
    var free = form.querySelector('[data-ms-free]'), isFree = free && free.checked;
    var disc = isFree ? 0 : Math.min(num((form.querySelector('[name="discount"]') || {}).value) || 0, sub);
    var total = isFree ? 0 : Math.max(sub - disc, 0);
    box.querySelector('[data-ms-sum="items"]').textContent = items;
    box.querySelector('[data-ms-sum="subtotal"]').textContent = peso(sub);
    box.querySelector('[data-ms-sum-row="discount"]').hidden = !disc;
    box.querySelector('[data-ms-sum="discount"]').textContent = '−' + peso(disc);
    box.querySelector('[data-ms-sum="label"]').textContent = isFree ? 'Total (free)' : 'Total to pay';
    box.querySelector('[data-ms-sum="total"]').textContent = peso(total);
    var paid = form.querySelector('[name="pay_amount"]');
    if (paid) paid.placeholder = total ? 'full amount: ' + peso(total) : 'full amount';
  }
  if (form) { form.addEventListener('input', recalc); form.addEventListener('change', recalc); }
  if (more) more.addEventListener('click', recalc);
  recalc();
})();

// Live patient suggestions while typing (top bar search, New appointment → Find the patient)
document.querySelectorAll('[data-suggest]').forEach(function (input) {
  if (input.dataset.suggestPick) return;          // pick-in-place boxes are handled above (no page change)
  var list = document.getElementById(input.getAttribute('aria-controls'));
  if (!list) return;
  var form = input.closest('form');
  var token = form && form.querySelector('[name=csrf_token]') ? form.querySelector('[name=csrf_token]').value : '';
  var timer = null, seq = 0, active = -1;
  function close() { list.hidden = true; list.innerHTML = ''; active = -1; input.setAttribute('aria-expanded', 'false'); }
  function mark(i) {
    var items = list.querySelectorAll('li a');
    items.forEach(function (a, k) { a.classList.toggle('on', k === i); a.setAttribute('aria-selected', k === i ? 'true' : 'false'); });
    active = i;
  }
  function show(rows) {
    list.innerHTML = '';
    if (!rows.length) {
      var li = document.createElement('li'); li.className = 'suggest-none'; li.textContent = 'No match yet — press Search for more';
      list.appendChild(li);
    }
    rows.forEach(function (r, i) {
      var li = document.createElement('li'); var a = document.createElement('a');
      a.href = r.url; a.setAttribute('role', 'option'); a.id = 'q-opt-' + i;
      var b = document.createElement('strong'); b.textContent = r.name; a.appendChild(b);
      var extra = [r.chart || r.chart_no, r.branch].filter(Boolean).join(' · ');
      if (extra) { var s = document.createElement('small'); s.textContent = ' ' + extra; a.appendChild(s); }
      li.appendChild(a); list.appendChild(li);
    });
    list.hidden = false; input.setAttribute('aria-expanded', 'true'); active = -1;
  }
  input.addEventListener('input', function () {
    clearTimeout(timer);
    var q = input.value.trim();
    if (q.length < 2) { close(); return; }
    timer = setTimeout(function () {
      var my = ++seq, fd = new FormData(); fd.append('q', q); fd.append('csrf_token', token);
      fetch(input.getAttribute('data-suggest'), { method: 'POST', body: fd, headers: { 'Accept': 'application/json', 'X-CSRF-Token': token }, credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : []; })
        .then(function (d) { if (my === seq) show(Array.isArray(d) ? d : (d.results || [])); })
        .catch(function () {});
    }, 250);
  });
  input.addEventListener('keydown', function (e) {
    var items = list.querySelectorAll('li a');
    if (list.hidden || !items.length) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); mark(Math.min(items.length - 1, active + 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); mark(Math.max(0, active - 1)); }
    else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); window.location.href = items[active].href; }
    else if (e.key === 'Escape') { close(); }
  });
  document.addEventListener('click', function (e) { if (!input.closest('.suggest-wrap').contains(e.target)) close(); });
});

/* Appointment forms: warn when the chosen dentist isn't scheduled at that branch, day and time (e.g. a reliever).
   Staff can still choose them: confirming ticks "Reliever". */
(function () {
  var sel = document.getElementById('f-dentist');
  if (!sel || !sel.dataset.dentistSchedules) return;
  var form = sel.form, sched = {};
  try { sched = JSON.parse(sel.dataset.dentistSchedules); } catch (e) { return; }
  var box = form.querySelector('[data-off-schedule]'), warn = form.querySelector('[data-off-schedule-warn]');
  var days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  function val(name) { var el = form.querySelector('[name=' + name + ']'); return el ? el.value : ''; }
  function problem() {
    var d = sel.value, s = sched[d];
    if (!d || !s) return '';                      // no dentist, or no schedule set up: nothing to check
    var date = val('date'), time = val('time'), br = val('branch_id');
    if (!date || !br) return '';
    var wd = (new Date(date + 'T00:00:00').getDay() + 6) % 7;
    var win = s[br + ':' + wd] || [];
    var bname = (form.querySelector('[name=branch_id] option:checked') || {}).textContent || 'this branch';
    var who = sel.options[sel.selectedIndex].textContent;
    if (!win.length) return who + ' is not scheduled at ' + bname + ' on ' + days[wd] + '.';
    if (time && !win.some(function (w) { return w[0] <= time && time < w[1]; }))
      return who + ' is not scheduled at ' + bname + ' at ' + time + ' on ' + days[wd] + ' (schedule: ' +
        win.map(function (w) { return w[0] + '–' + w[1]; }).join(', ') + ').';
    return '';
  }
  function show() {
    var p = problem();
    if (warn) { warn.hidden = !p || (box && box.checked); warn.textContent = p ? p + ' Tick “Reliever” if they are covering.' : ''; }
    return p;
  }
  var last = sel.value;
  sel.addEventListener('change', function () {
    var p = problem();
    if (p && !(box && box.checked)) {
      if (window.confirm(p + '\n\nDo you really want to choose this dentist (e.g. as a reliever)?')) { if (box) box.checked = true; }
      else { sel.value = last; }
    }
    last = sel.value;
    show();
  });
  ['date', 'time', 'branch_id'].forEach(function (n) { var el = form.querySelector('[name=' + n + ']'); if (el) el.addEventListener('change', show); });
  if (box) box.addEventListener('change', show);
  form.addEventListener('submit', function (e) {
    var p = problem();
    if (p && box && !box.checked) {
      if (window.confirm(p + '\n\nDo you really want to book this dentist (e.g. as a reliever)?')) box.checked = true;
      else e.preventDefault();
    }
  });
  show();
})();

/* Time clock: ask before a time out that comes soon after time in (likely pressed by mistake). */
(function () {
  var form = document.querySelector('form[data-early-out]');
  if (!form) return;
  form.addEventListener('submit', function (e) {
    var t = (form.dataset.earlyOut || '').split(':'), now = new Date();
    if (t.length < 2) return;
    var mins = now.getHours() * 60 + now.getMinutes() - (parseInt(t[0], 10) * 60 + parseInt(t[1], 10));
    if (mins >= 0 && mins < 240) {
      var h = parseInt(t[0], 10), label = ((h + 11) % 12 + 1) + ':' + t[1] + (h < 12 ? ' AM' : ' PM');
      if (!window.confirm('You timed in at ' + label + ', only ' + (mins < 60 ? mins + ' minutes' : Math.floor(mins / 60) + ' h ' + (mins % 60) + ' min') +
          ' ago. Are you sure you want to TIME OUT now?')) { e.preventDefault(); e.stopImmediatePropagation(); }
    }
  }, true);
})();

/* X-ray payments: the patient signs (or a reason is given), as on bills. On the new X-ray form only when paying now. */
(function () {
  document.querySelectorAll('form[data-sig-required], form:has(fieldset[data-sig-if])').forEach(function (form) {
    form.addEventListener('submit', function (e) {
      var cond = form.querySelector('fieldset[data-sig-if]');
      if (cond) { var amt = document.getElementById(cond.dataset.sigIf); if (!amt || !(parseFloat(amt.value) > 0)) return; }
      var canvas = form.querySelector('[data-sigpad]'), reason = form.querySelector('[name=not_signed_reason]');
      if (!(canvas && canvas.dataset.drawn === '1') && !(reason && reason.value.trim())) {
        e.preventDefault();
        alert('Please ask the patient to sign, or open "Patient can\u2019t sign" and give the reason.');
      }
    });
  });
})();

/* Payment form: the dentist commission is staff-only. It stays folded (no amounts shown), and folds itself
   as soon as the patient starts signing. */
(function () {
  document.querySelectorAll('form').forEach(function (form) {
    var comm = form.querySelector('details[data-comm]'), pad = form.querySelector('canvas[data-sigpad]');
    if (!comm || !pad) return;
    var sum = comm.querySelector('[data-comm-sum]'), sel = comm.querySelector('[data-comm-dentist]');
    function label() {
      if (!sum || !sel) return;
      sum.textContent = sel.value ? 'For ' + sel.options[sel.selectedIndex].textContent.replace(/\s*\(.*\)\s*$/, '') + ' (open to check or change)'
                                  : 'No commission on this payment';
    }
    if (sel) sel.addEventListener('change', label);
    label();
    ['pointerdown', 'touchstart', 'mousedown'].forEach(function (ev) { pad.addEventListener(ev, function () { comm.open = false; }, { passive: true }); });
  });
})();

/* Lists split into groups (e.g. follow-ups per branch): the header box ticks every row of its own table. */
(function () {
  document.querySelectorAll('[data-check-group]').forEach(function (all) {
    var table = all.closest('table');
    all.addEventListener('change', function () {
      table.querySelectorAll('[data-check]').forEach(function (b) { b.checked = all.checked; b.dispatchEvent(new Event('change', { bubbles: true })); });
    });
  });
})();

/* New-patient kiosk: keep the tablet's staff login alive, show the guardian part for under-18s, need a signature,
   and after "Thank you" go back to an empty form for the next patient. */
(function () {
  var main = document.querySelector('[data-kiosk-ping]');
  if (main) {
    var token = document.querySelector('input[name=csrf_token]');
    setInterval(function () {
      var fd = new FormData(); if (token) fd.append('csrf_token', token.value);
      fetch(main.dataset.kioskPing, { method: 'POST', body: fd, credentials: 'same-origin' }).catch(function () {});
    }, 10 * 60 * 1000);
  }
  var done = document.querySelector('[data-kiosk-return]');
  if (done) setTimeout(function () { window.location.replace(done.dataset.kioskReturn); }, (parseInt(done.dataset.seconds, 10) || 15) * 1000);
  var form = document.querySelector('form[data-kiosk-form]');
  if (!form) return;
  var bd = form.querySelector('[name=birth_date]'), box = form.querySelector('[data-guardian-box]');
  function guardian() {
    if (!box || !bd) return;
    var d = bd.value ? new Date(bd.value + 'T00:00:00') : null, minor = false;
    if (d && !isNaN(d)) { var t = new Date(), age = t.getFullYear() - d.getFullYear(); if (t < new Date(t.getFullYear(), d.getMonth(), d.getDate())) age--; minor = age < 18; }
    box.hidden = !minor && !box.querySelector('[name=guardian_name]').value;
  }
  if (bd) bd.addEventListener('change', guardian);
  guardian();
  form.addEventListener('submit', function (e) {
    var pad = form.querySelector('[data-sigpad]');
    if (pad && pad.dataset.drawn !== '1') { e.preventDefault(); alert('Please sign in the box before submitting.'); }
  });
})();

/* Payment form: dentist commission taken from the bill lines (split per dentist), or entered by hand for this payment. */
(function () {
  document.querySelectorAll('[data-comm-split]').forEach(function (box) {
    var form = box.closest('form'), comm = box.closest('details[data-comm]');
    var single = comm.querySelector('[data-comm-single]'), calc = comm.querySelector('[data-comm-calc]');
    var bill = parseInt(box.dataset.bill, 10) || 0, sum = comm.querySelector('[data-comm-sum]');
    function peso(c) { return '₱' + (c / 100).toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
    function paying() {
      var t = 0; form.querySelectorAll('[name=amount]').forEach(function (i) { t += Math.round((parseFloat(i.value) || 0) * 100); }); return t;
    }
    function update() {
      var on = box.querySelector('[data-comm-split-on]').checked, pay = paying(), parts = [];
      if (single) single.hidden = on;
      if (calc) calc.hidden = on;
      box.querySelectorAll('[data-split-full]').forEach(function (td) {
        var full = parseInt(td.dataset.splitFull, 10) || 0, v = bill ? Math.round(full * Math.min(1, pay / bill)) : 0;
        if (pay > 0) v += parseInt(td.dataset.splitFixed, 10) || 0;      // a fixed amount on a line: in full on the first payment
        td.textContent = peso(v); parts.push(td.closest('li').querySelector('strong').textContent);
      });
      if (sum && on) sum.textContent = 'From the bill lines: ' + parts.join(', ') + ' (open to check or change)';
    }
    box.addEventListener('change', update);
    form.addEventListener('input', update);
    update();
  });
})();

/* Help: filter the guides while typing (every word must appear; title matches first) */
(function () {
  var input = document.querySelector('[data-help-search]');
  if (!input) return;
  var items = Array.prototype.slice.call(document.querySelectorAll('[data-help-item]'));
  var none = document.querySelector('[data-help-none]');
  var results = document.querySelector('[data-help-results]'), btn = document.querySelector('[data-help-btn]');
  if (results) results.hidden = true;
  if (btn) btn.hidden = true;
  var skip = { how: 1, to: 1, 'do': 1, i: 1, a: 1, the: 1, paano: 1, mag: 1 };
  function run() {
    var words = input.value.toLowerCase().trim().split(/\s+/).filter(function (w) { return w && !skip[w]; });
    var shown = 0;
    items.forEach(function (li) {
      var t = li.getAttribute('data-text');
      var ok = words.every(function (w) { return t.indexOf(w) !== -1; });
      li.hidden = !ok; if (ok) shown++;
    });
    document.querySelectorAll('[data-help-cat]').forEach(function (c) {
      c.hidden = !c.querySelector('[data-help-item]:not([hidden])');
    });
    if (none) none.hidden = shown > 0;
  }
  input.addEventListener('input', run);
  input.form.addEventListener('submit', function (e) {
    var first = document.querySelector('[data-help-item]:not([hidden]) a');
    if (first && input.value.trim()) { e.preventDefault(); window.location = first.href; }
  });
  run();
})();

/* Payment form: the note for the cashier is staff-only and folds as soon as the patient starts signing. */
(function () {
  document.querySelectorAll('details[data-staff-note]').forEach(function (note) {
    var pad = note.closest('form') && note.closest('form').querySelector('canvas[data-sigpad]');
    if (!pad) return;
    ['pointerdown', 'touchstart', 'mousedown'].forEach(function (ev) { pad.addEventListener(ev, function () { note.open = false; }, { passive: true }); });
  });
})();

/* Payroll: send the queued payslip emails a few at a time, then reload to show each status. */
(function () {
  var el = document.querySelector('[data-ps-progress][data-autostart]');
  if (!el) return;
  var tokenEl = document.querySelector('[name=csrf_token]');
  var token = tokenEl ? tokenEl.value : '';
  el.hidden = false;
  function step() {
    var fd = new FormData(); fd.append('csrf_token', token);
    fetch(el.dataset.next, { method: 'POST', body: fd, headers: { 'Accept': 'application/json', 'X-CSRF-Token': token }, credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (d.left > 0) { el.textContent = 'Sending… ' + d.left + ' left. Keep this page open.'; step(); }
        else { el.textContent = 'Done.'; window.location.replace(window.location.pathname + '#payslip-mail'); window.location.reload(); }
      })
      .catch(function () { el.textContent = 'Sending stopped (connection problem). Reload the page to continue.'; });
  }
  step();
})();

/* Online booking: remember which common term the patient picked (e.g. "Pasta (tooth filling)") for the clinic. */
(function () {
  document.querySelectorAll('[data-term-select]').forEach(function (sel) {
    var out = (sel.form || document).querySelector('[data-term-out]');
    if (!out) return;
    function sync() { var o = sel.options[sel.selectedIndex]; out.value = (o && o.dataset.term) || ''; }
    sel.addEventListener('change', sync);
    sync();
  });
})();

/* Consent form: the text the patient reads follows the dentist, treatment and teeth the staff fill in. */
(function () {
  var form = document.querySelector('form.consent-sign');
  if (!form) return;
  function put(key, val) { form.querySelectorAll('[data-fill="' + key + '"]').forEach(function (s) { s.textContent = val || '…'; }); }
  var d = form.querySelector('#dentist_id');
  if (d) d.addEventListener('change', function () { put('dentist', d.value ? d.options[d.selectedIndex].text : ''); });
  form.querySelectorAll('[data-fill-input]').forEach(function (el) {
    if (el.type === 'checkbox') {
      el.addEventListener('change', function () { form.querySelectorAll('[data-fill="' + el.dataset.fillInput + '"]').forEach(function (s) { s.textContent = el.checked ? '☑' : '☐'; }); });
      return;
    }
    el.addEventListener('input', function () { put(el.dataset.fillInput, el.value.trim()); });
  });
  form.addEventListener('submit', function (e) {
    var pad = form.querySelector('canvas[data-sigpad]');
    if (pad && pad.dataset.drawn !== '1') { e.preventDefault(); alert('Please sign inside the box first.'); }
  });
})();


/* Merchandise sale: "Free (no charge)" hides the price and payment fields and asks for the reason. */
(function () {
  var box = document.querySelector('[data-ms-free]');
  if (!box) return;
  var form = box.form;
  function sync() {
    form.querySelectorAll('[data-ms-paid-only]').forEach(function (el) { el.hidden = box.checked; });
    form.querySelectorAll('[data-ms-free-only]').forEach(function (el) { el.hidden = !box.checked; el.querySelector('input').required = box.checked; });
    form.querySelectorAll('input[name^="price_"]').forEach(function (el) { el.disabled = box.checked; el.placeholder = box.checked ? 'free' : 'from price list'; });
  }
  box.addEventListener('change', sync); sync();
})();

/* "tick all" for a form whose checkboxes sit elsewhere on the page (form="id" attribute) */
document.querySelectorAll('[data-tick-all]').forEach(function (b) {
  b.addEventListener('click', function () {
    var boxes = document.querySelectorAll('input[type=checkbox][form="' + b.dataset.tickAll + '"]');
    var all = Array.prototype.every.call(boxes, function (x) { return x.checked; });
    boxes.forEach(function (x) { x.checked = !all; });
  });
});
/* Consent forms with tick boxes: a "Details" box shows only when its tick box is ticked. */
(function () {
  var form = document.querySelector('form.consent-sign');
  if (!form) return;
  form.querySelectorAll('input[name^="d_"]').forEach(function (d) {
    var box = form.querySelector('input[type=checkbox][name="x_' + d.name.slice(2) + '"]');
    if (!box) return;
    var field = d.closest('.field');
    function sync() { field.hidden = !box.checked && !d.value; }
    box.addEventListener('change', sync); sync();
  });
})();

/* Double-click protection: every form that saves something gets a one-time code, and its buttons lock for a few
   seconds after the first click. The server saves a code only once, so a second click never makes a second record. */
(function () {
  function code() {
    var a = new Uint8Array(16); (window.crypto || window.msCrypto).getRandomValues(a);
    return Array.prototype.map.call(a, function (b) { return ('0' + b.toString(16)).slice(-2); }).join('');
  }
  function stamp(form) {
    var i = form.querySelector('input[name="_once"]');
    if (!i) { i = document.createElement('input'); i.type = 'hidden'; i.name = '_once'; form.appendChild(i); }
    i.value = code();
  }
  function unlock(form) {
    form.removeAttribute('data-sending');
    form.querySelectorAll('[data-locked]').forEach(function (b) { b.disabled = false; b.removeAttribute('data-locked'); });
    stamp(form);                                   // a later, deliberate click is a new submission
  }
  document.querySelectorAll('form').forEach(function (f) {
    if ((f.getAttribute('method') || '').toLowerCase() === 'post') stamp(f);
  });
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if ((form.getAttribute('method') || '').toLowerCase() !== 'post') return;
    if (form.hasAttribute('data-sending')) { e.preventDefault(); return; }
    if (e.defaultPrevented) return;                // cancelled (e.g. "Are you sure?" answered No, or the form isn't complete)
    if (!form.querySelector('input[name="_once"]')) stamp(form);
    form.setAttribute('data-sending', '');
    setTimeout(function () {                       // after the browser has taken the clicked button's value
      form.querySelectorAll('button, input[type=submit]').forEach(function (b) {
        if (!b.disabled && (b.type || 'submit') === 'submit') { b.disabled = true; b.setAttribute('data-locked', ''); }
      });
    }, 0);
    setTimeout(function () { unlock(form); }, 6000); // e.g. a download that stays on the page
  });
  window.addEventListener('pageshow', function (ev) {
    if (ev.persisted) document.querySelectorAll('form[data-sending]').forEach(unlock);   // came back with the Back button
  });
})();

/* Outsourced design: fill the form from a lab case, the designer's price list, the rush fee, and the running total */
(function () {
  var GUESS = [[/implant/i, /implant/i], [/smile|full crown/i, /smile|full crown/i], [/dsd|smile design/i, /dsd|smile design/i],
               [/veneer|inlay|onlay/i, /veneer|inlay|onlay/i], [/crown|bridge|zirconia|endocrown/i, /crown and bridge|crown & bridge|crown/i]];
  document.querySelectorAll('[data-design-form]').forEach(function (form) {
    var data = {}; try { data = JSON.parse((form.querySelector('[data-design-services]') || {}).textContent || '{}'); } catch (e) {}
    var src = form.querySelector('[data-design-source]'), vendor = form.querySelector('[data-design-vendor]'), svc = form.querySelector('[data-design-service]');
    var rate = form.querySelector('[data-design-rate]'), units = form.querySelector('[data-design-units]'), out = form.querySelector('[data-design-total]');
    var rush = form.querySelector('[data-design-rush]'), rushBox = form.querySelector('[data-design-rushbox]'), rushFee = form.querySelector('[data-design-rushfee]');
    var caseIn = form.querySelector('[data-design="case"]');
    function peso(n) { return '₱' + n.toLocaleString('en-PH', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
    function current() { var list = data[vendor && vendor.value] || []; return list.filter(function (x) { return String(x.id) === svc.value; })[0]; }
    function total() {
      if (!out) return;
      var r = parseFloat((rate.value || '').replace(/,/g, '')), u = parseInt(units.value, 10);
      var f = rush && rush.checked ? (parseFloat((rushFee.value || '').replace(/,/g, '')) || 0) : 0;
      out.textContent = (r >= 0 && u > 0) ? u + ' unit' + (u === 1 ? '' : 's') + ' × ' + peso(r) + (f ? ' + rush ' + peso(f) : '') + ' = ' + peso(r * u + f) : '';
    }
    function fillServices(keep) {
      var list = data[vendor && vendor.value] || [], sel = keep || svc.dataset.selected || '';
      svc.innerHTML = '';
      var o0 = document.createElement('option'); o0.value = ''; o0.textContent = vendor && vendor.value ? (list.length ? '— Choose —' : 'No price list yet') : '— Choose the designer first —'; svc.appendChild(o0);
      list.forEach(function (x) { var o = document.createElement('option'); o.value = x.id; o.textContent = x.name + ' · ' + peso(x.rate) + '/unit'; if (String(x.id) === String(sel)) o.selected = true; svc.appendChild(o); });
    }
    function guess() {
      var list = data[vendor && vendor.value] || [], c = caseIn && caseIn.value || '';
      if (!c || svc.value) return;
      for (var i = 0; i < GUESS.length; i++) {
        if (!GUESS[i][0].test(c)) continue;
        var hit = list.filter(function (x) { return GUESS[i][1].test(x.name); })[0];
        if (hit) { svc.value = String(hit.id); applyService(); return; }
      }
    }
    function applyService() {
      var x = current(); if (!x) return;
      if (!rate.dataset.touched) rate.value = x.rate.toFixed(2);
      if (rushFee && !rushFee.dataset.touched) rushFee.value = x.rush ? x.rush.toFixed(2) : '';
      total();
    }
    if (svc) { fillServices(); svc.addEventListener('change', applyService); }
    if (src) src.addEventListener('change', function () {
      var o = src.selectedOptions[0];
      if (!o || !o.value) return;
      ['patient', 'dentist', 'clinic', 'case', 'teeth', 'units', 'material'].forEach(function (k) {
        var el = form.querySelector('[data-design="' + k + '"]');
        if (el && o.dataset[k] !== undefined && o.dataset[k] !== '') el.value = o.dataset[k];
      });
      guess(); total();
    });
    if (vendor) vendor.addEventListener('change', function () { svc.dataset.selected = ''; fillServices(); guess(); });
    if (caseIn) caseIn.addEventListener('change', guess);
    if (rate) rate.addEventListener('input', function () { rate.dataset.touched = '1'; total(); });
    if (rushFee) rushFee.addEventListener('input', function () { rushFee.dataset.touched = '1'; total(); });
    if (rush) rush.addEventListener('change', function () { if (rushBox) rushBox.hidden = !rush.checked; if (rush.checked && !rushFee.value) applyService(); total(); });
    if (units) units.addEventListener('input', total);
    total();
  });
})();

/* Searchable list: <input data-select-search="#select-id"> filters that select's options as you type (every word must
   match; also searches an option's data-search). The list is rebuilt, so it works on iPhone too. One match is picked. */
(function () {
  document.querySelectorAll('[data-select-search]').forEach(function (box) {
    var sel = document.querySelector(box.getAttribute('data-select-search'));
    if (!sel) return;
    var countEl = box.parentNode.querySelector('[data-select-search-count]');
    var all = Array.prototype.slice.call(sel.options), first = all[0] && !all[0].value ? all[0] : null;
    var items = all.filter(function (o) { return o !== first; });
    function norm(t) { return (t || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, ''); }
    var hay = items.map(function (o) { return norm(o.textContent + ' ' + (o.dataset.search || '')); });
    function run() {
      var words = norm(box.value).split(/\s+/).filter(Boolean), keep = sel.value, shown = [];
      items.forEach(function (o, i) { if (words.every(function (w) { return hay[i].indexOf(w) !== -1; })) shown.push(o); });
      sel.innerHTML = '';
      if (first) sel.appendChild(first);
      shown.forEach(function (o) { sel.appendChild(o); });
      if (words.length && shown.length === 1) {
        if (sel.value !== shown[0].value) { sel.value = shown[0].value; sel.dispatchEvent(new Event('change', { bubbles: true })); }
      } else if (shown.some(function (o) { return o.value === keep; })) {
        sel.value = keep;
      } else if (first) { sel.value = ''; }
      if (countEl) countEl.textContent = words.length ? (shown.length ? shown.length + ' match' + (shown.length === 1 ? '' : 'es') + (shown.length === 1 ? ': filled in below' : ': pick one from the list') : 'No match') : '';
    }
    box.addEventListener('input', run);
    box.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); if (sel.options.length > 1 && !sel.value) { sel.selectedIndex = first ? 1 : 0; sel.dispatchEvent(new Event('change', { bubbles: true })); } } });
  });
})();

/* Bill → Add commission: choosing the procedure fills in the dentist, what it's for, the base (amount − lab fee − already
   recorded) and the line's own % or fixed amount */
(function () {
  var sel = document.querySelector('[data-mc-item]');
  if (!sel) return;
  var form = sel.closest('form');
  sel.addEventListener('change', function () {
    var o = sel.selectedOptions[0];
    if (!o || !o.value) return;
    var set = function (name, v) { var el = form.querySelector('[name="' + name + '"]'); if (el && v !== undefined && v !== '') el.value = v; };
    set('dentist_id', o.dataset.dentist); set('description', o.dataset.desc);
    if (o.dataset.amount) { set('amount', o.dataset.amount); } else { set('base', o.dataset.base); set('pct', o.dataset.pct); }
  });
})();

/* Progress note → + Add lab case: on when opened, off with "Remove lab case"; "For the procedure" lists the services typed above */
(function () {
  document.querySelectorAll('[data-pn-lab]').forEach(function (box) {
    var form = box.closest('form'), on = box.querySelector('[data-pn-lab-on]'), sel = box.querySelector('[data-pn-lab-for]');
    function fill() {
      var keep = sel.value || sel.dataset.selected || '';
      var opts = [];
      form.querySelectorAll('[data-pn-line]').forEach(function (tr) {
        var d = (tr.querySelector('[data-pn-desc]') || {}).value || '', t = (tr.querySelector('[data-pn-tooth]') || {}).value || '';
        d = d.trim(); t = t.trim();
        if (d) opts.push({ v: d + '|' + t, label: d + (t ? ' (#' + t + ')' : '') });
      });
      sel.innerHTML = '';
      var o0 = document.createElement('option'); o0.value = ''; o0.textContent = opts.length ? '— Choose —' : '— Add the service above first —'; sel.appendChild(o0);
      opts.forEach(function (x) { var o = document.createElement('option'); o.value = x.v; o.textContent = x.label; if (x.v === keep) o.selected = true; sel.appendChild(o); });
      if (opts.length === 1 && !sel.value) sel.value = opts[0].v;
    }
    box.addEventListener('toggle', function () { on.value = box.open ? '1' : ''; if (box.open) fill(); });
    box.querySelector('[data-pn-lab-off]').addEventListener('click', function () { on.value = ''; box.open = false; });
    form.addEventListener('change', function (e) { if (e.target.closest('[data-pn-line]')) fill(); });
    sel.addEventListener('focus', fill);
    sel.addEventListener('change', function () {
      var teeth = box.querySelector('[name="lab_teeth"]'), t = (sel.value.split('|')[1] || '').trim();
      if (teeth && !teeth.value && t) teeth.value = t;
    });
    fill();
  });
})();

/* Dentist performance: show the date boxes only for "Custom dates" */
(function () {
  var sel = document.querySelector('[data-dp-period]');
  if (!sel) return;
  sel.addEventListener('change', function () {
    document.querySelectorAll('[data-dp-custom]').forEach(function (el) { el.hidden = sel.value !== 'custom'; });
  });
})();

/* Absences & leave: show the date boxes only for "Custom dates" */
(function () {
  var sel = document.querySelector('[data-ab-period]');
  if (!sel) return;
  sel.addEventListener('change', function () { document.querySelectorAll('[data-ab-custom]').forEach(function (el) { el.hidden = sel.value !== 'custom'; }); });
})();

/* Progress note: several recalls, each for a procedure or reason (one follow-up per recall) */
(function () {
  document.querySelectorAll('[data-pn-recalls]').forEach(function (box) {
    var add = box.querySelector('[data-pn-recall-add]'), list = box.querySelector('datalist');
    function rows() { return box.querySelectorAll('[data-pn-recall]'); }
    function wire(row) {
      row.querySelector('[data-pn-recall-del]').addEventListener('click', function () {
        if (rows().length > 1) { row.remove(); } else { row.querySelectorAll('input').forEach(function (i) { i.value = ''; }); }
      });
    }
    rows().forEach(wire);
    add.addEventListener('click', function () {
      var last = rows()[rows().length - 1], row = last.cloneNode(true);
      row.querySelectorAll('input').forEach(function (i) { i.value = ''; });
      last.after(row); wire(row); row.querySelector('input').focus();
    });
    box.addEventListener('focusin', function (e) {   // suggest the procedures typed in this note
      if (e.target.name !== 'recall_reason' || !list) return;
      var form = box.closest('form'), seen = {};
      list.innerHTML = '';
      form.querySelectorAll('[name=line_desc]').forEach(function (i) {
        var v = (i.value || '').trim();
        if (v && !seen[v]) { seen[v] = 1; var o = document.createElement('option'); o.value = v; list.appendChild(o); }
      });
    });
  });
})();
