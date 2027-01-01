// ============================================================
        // THEME SWITCHER — per-user server preference
        // ============================================================
        (function() {
            var serverTheme = window.SAMANA_THEME || 'professional-blue';
            var isAuthed = window.SAMANA_IS_AUTHED === true;
            var savedTheme = isAuthed ? serverTheme : (localStorage.getItem('samana-theme') || serverTheme);
            document.documentElement.setAttribute('data-theme', savedTheme);

            document.querySelectorAll('.theme-btn').forEach(function(btn) {
                btn.addEventListener('click', function() {
                    setTheme(this.getAttribute('data-theme'));
                });
            });

            function setTheme(theme) {
                document.documentElement.classList.add('theme-transitioning');
                document.documentElement.setAttribute('data-theme', theme);
                localStorage.setItem('samana-theme', theme);

                document.querySelectorAll('.theme-btn').forEach(function(b) {
                    b.classList.toggle('active', b.getAttribute('data-theme') === theme);
                });

                setTimeout(function() {
                    document.documentElement.classList.remove('theme-transitioning');
                }, 500);

                // Persist to server
                try {
                    var xhr = new XMLHttpRequest();
                    xhr.open('POST', '/api/save-theme/', true);
                    xhr.setRequestHeader('Content-Type', 'application/json');
                    xhr.setRequestHeader('X-CSRFToken', getCookie('csrftoken'));
                    xhr.send(JSON.stringify({theme: theme}));
                } catch(e) {}
            }

            function getCookie(name) {
                var v = document.cookie.match('(^|;)\\s*' + name + '\\s*=\\s*([^;]+)');
                return v ? v.pop() : '';
            }

            document.querySelectorAll('.theme-btn').forEach(function(b) {
                if (b.getAttribute('data-theme') === savedTheme) b.classList.add('active');
            });
        })();

        // ============================================================
        // SIDEBAR TOGGLE (mobile)
        // ============================================================
        function toggleSidebar() {
            const sidebar = document.querySelector('.sidebar');
            const overlay = document.querySelector('.sidebar-overlay');
            sidebar.classList.toggle('active');
            if (overlay) overlay.classList.toggle('active');
        }

        function closeSidebar() {
            const sidebar = document.querySelector('.sidebar');
            const overlay = document.querySelector('.sidebar-overlay');
            sidebar.classList.remove('active');
            if (overlay) overlay.classList.remove('active');
        }

        // ============================================================
        // AUTO-HIDE ALERTS
        // ============================================================
        document.addEventListener('DOMContentLoaded', function() {
            document.querySelectorAll('.toast').forEach(function(toast) {
                setTimeout(function() {
                    toast.classList.add('removing');
                    setTimeout(function() { toast.remove(); }, 400);
                }, 4000);
            });
        });

        // ============================================================
        // ANIMATED COUNTERS
        // ============================================================
        function animateCounter(el) {
            const target = parseInt(el.getAttribute('data-target'));
            if (!target || isNaN(target)) return;
            const duration = 1000;
            const start = 0;
            const startTime = performance.now();

            function update(currentTime) {
                const elapsed = currentTime - startTime;
                const progress = Math.min(elapsed / duration, 1);
                // Ease out cubic
                const eased = 1 - Math.pow(1 - progress, 3);
                const current = Math.floor(start + (target - start) * eased);
                el.textContent = current.toLocaleString();
                if (progress < 1) {
                    requestAnimationFrame(update);
                } else {
                    el.textContent = target.toLocaleString();
                }
            }
            requestAnimationFrame(update);
        }

        // Intersection Observer for counters
        document.addEventListener('DOMContentLoaded', function() {
            const counterObserver = new IntersectionObserver(function(entries) {
                entries.forEach(function(entry) {
                    if (entry.isIntersecting) {
                        animateCounter(entry.target);
                        counterObserver.unobserve(entry.target);
                    }
                });
            }, { threshold: 0.5 });

            document.querySelectorAll('.stat-value[data-target]').forEach(function(el) {
                counterObserver.observe(el);
            });
        });

        // ============================================================
        // USER MENU (accessible disclosure)
        // ============================================================
        // The trigger used to toggle a CSS class inline and nothing else, so
        // `aria-expanded` never existed and the menu's state was invisible to
        // assistive tech (FE-A11Y-05). Keeping the attribute next to the class
        // change is the only way the two cannot drift.
        function toggleUserMenu(trigger) {
            const menu = document.getElementById('userMenu');
            if (!menu) return;
            const open = menu.classList.toggle('open');
            trigger.setAttribute('aria-expanded', open ? 'true' : 'false');
        }

        function closeUserMenu() {
            const menu = document.getElementById('userMenu');
            if (!menu || !menu.classList.contains('open')) return;
            menu.classList.remove('open');
            const trigger = menu.querySelector('.user-menu-trigger');
            if (trigger) {
                trigger.setAttribute('aria-expanded', 'false');
                trigger.focus();
            }
        }

        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') closeUserMenu();
        });

        document.addEventListener('click', function(e) {
            const menu = document.getElementById('userMenu');
            if (menu && menu.classList.contains('open') && !menu.contains(e.target)) {
                // Click-away: close without stealing focus back.
                menu.classList.remove('open');
                const trigger = menu.querySelector('.user-menu-trigger');
                if (trigger) trigger.setAttribute('aria-expanded', 'false');
            }
        });

        // ============================================================
        // TABLE SORTING
        // ============================================================
        document.addEventListener('DOMContentLoaded', function() {
            document.querySelectorAll('table.sortable').forEach(function(table) {
                const headers = table.querySelectorAll('thead th');
                headers.forEach(function(header, index) {
                    if (header.classList.contains('no-sort')) return;
                    header.style.cursor = 'pointer';
                    header.innerHTML += ' <span class="sort-icon">&#8597;</span>';

                    // A sortable header is a control, so it has to behave like
                    // one (FE-A11Y-04). It was click-only: not reachable by
                    // keyboard, and a screen reader announced no sort state, so
                    // the whole feature was unusable without a mouse.
                    header.setAttribute('role', 'button');
                    header.setAttribute('tabindex', '0');
                    header.setAttribute('aria-sort', 'none');

                    header.addEventListener('click', function() {
                        sortTable(table, index, header);
                    });
                    header.addEventListener('keydown', function(e) {
                        // Enter and Space are what `role="button"` promises.
                        if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
                            e.preventDefault();   // Space would scroll the page
                            sortTable(table, index, header);
                        }
                    });
                });
            });
        });

        function sortTable(table, colIndex, header) {
            const tbody = table.querySelector('tbody');
            if (!tbody) return;
            const rows = Array.from(tbody.querySelectorAll('tr'));
            const isAsc = header.classList.contains('sorted-asc');

            // Clear sorting. `aria-sort` is reset alongside the classes so the
            // announced state cannot drift from the visible one.
            table.querySelectorAll('thead th').forEach(function(th) {
                th.classList.remove('sorted', 'sorted-asc', 'sorted-desc');
                if (th.hasAttribute('aria-sort')) th.setAttribute('aria-sort', 'none');
            });

            rows.sort(function(a, b) {
                // data-sort wins: "5 Marla · 151.25 sq yd" holds two numbers,
                // which the digit filter below would run together.
                const aCell = a.cells[colIndex], bCell = b.cells[colIndex];
                const aVal = aCell?.dataset.sort || aCell?.textContent.trim() || '';
                const bVal = bCell?.dataset.sort || bCell?.textContent.trim() || '';
                const aNum = parseFloat(aVal.replace(/[^0-9.-]/g, ''));
                const bNum = parseFloat(bVal.replace(/[^0-9.-]/g, ''));
                if (!isNaN(aNum) && !isNaN(bNum)) {
                    return isAsc ? bNum - aNum : aNum - bNum;
                }
                return isAsc ? bVal.localeCompare(aVal) : aVal.localeCompare(bVal);
            });

            if (isAsc) {
                header.classList.add('sorted', 'sorted-desc');
                header.setAttribute('aria-sort', 'descending');
            } else {
                header.classList.add('sorted', 'sorted-asc');
                header.setAttribute('aria-sort', 'ascending');
            }

            rows.forEach(function(row) { tbody.appendChild(row); });
        }

        // ============================================================
        // FORM SUBMIT WITH LOADING SPINNER
        // ============================================================
        document.addEventListener('DOMContentLoaded', function() {
            document.querySelectorAll('form').forEach(function(form) {
                form.addEventListener('submit', function() {
                    const submitBtn = form.querySelector('button[type="submit"]');
                    if (submitBtn && !submitBtn.classList.contains('no-loading')) {
                        submitBtn.classList.add('loading');
                        const spinner = submitBtn.querySelector('.spinner');
                        if (!spinner) {
                            const s = document.createElement('span');
                            s.className = 'spinner';
                            submitBtn.insertBefore(s, submitBtn.firstChild);
                        }
                    }
                });
            });
        });

        // ============================================================
        // TABS
        // ============================================================
        function switchTab(tabGroup, tabName) {
            const container = tabGroup.closest('.tabs') || tabGroup.parentElement;
            const tabs = container.querySelectorAll('.tab');
            const contents = container.parentElement.querySelectorAll('.tab-content');

            tabs.forEach(function(t) { t.classList.remove('active'); });
            tabGroup.classList.add('active');

            contents.forEach(function(c) {
                c.classList.remove('active');
                if (c.id === tabName || c.getAttribute('data-tab') === tabName) {
                    c.classList.add('active');
                }
            });
        }

        // ============================================================
        // TOAST HELPER
        // ============================================================
        function showToast(message, type) {
            type = type || 'info';
            const container = document.getElementById('toastContainer');
            if (!container) return;
            const toast = document.createElement('div');
            toast.className = 'toast';
            const colors = {
                success: 'var(--accent-green)',
                error: 'var(--accent-red)',
                warning: 'var(--accent-amber)',
                info: 'var(--primary)'
            };
            toast.style.background = colors[type] || colors.info;
            toast.style.color = 'white';
            // Built as DOM nodes, NOT innerHTML. `message` reaches here from
            // server data (customer names, plot numbers, error text), so
            // concatenating it into innerHTML is a stored-XSS sink — verified
            // live-executing an injected `<img onerror>`. `textContent` makes
            // the payload inert without escaping anything by hand.
            const label = document.createElement('span');
            label.textContent = message;

            const close = document.createElement('button');
            close.type = 'button';
            close.className = 'close-btn';
            close.setAttribute('aria-label', 'Dismiss notification');
            close.textContent = '×';
            close.style.cssText = 'margin-left:auto; background:none; border:none; color:white; cursor:pointer; font-size:18px;';
            close.addEventListener('click', function() { toast.remove(); });

            toast.replaceChildren(label, close);
            // Announce to screen readers without stealing focus.
            toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
            toast.setAttribute('aria-live', type === 'error' ? 'assertive' : 'polite');
            container.appendChild(toast);
            setTimeout(function() {
                toast.classList.add('removing');
                setTimeout(function() { toast.remove(); }, 400);
            }, 4000);
        }

        // ============================================================
        // CONFIRM DIALOG HELPER
        // ============================================================
        function showConfirm(message, onConfirm) {
            // Built as DOM nodes rather than innerHTML: `message` carries
            // server data (a plot number, a customer name) and was previously
            // concatenated straight in, which is a stored-XSS sink.
            //
            // Also carries the dialog semantics it never had — role, aria-modal,
            // a label, Escape-to-close and a focus trap. Without them a keyboard
            // or screen-reader user could tab out of a modal asking them to
            // confirm a destructive action and never find their way back.
            const lastFocused = document.activeElement;

            const overlay = document.createElement('div');
            overlay.className = 'modal-overlay';

            const modal = document.createElement('div');
            modal.className = 'modal';
            modal.setAttribute('role', 'dialog');
            modal.setAttribute('aria-modal', 'true');
            modal.setAttribute('aria-labelledby', 'confirmTitle');
            modal.setAttribute('aria-describedby', 'confirmBody');

            const icon = document.createElement('div');
            icon.className = 'modal-icon';
            icon.setAttribute('aria-hidden', 'true');
            icon.textContent = '⚠️';

            const title = document.createElement('h3');
            title.id = 'confirmTitle';
            title.textContent = 'Confirm Action';

            const body = document.createElement('p');
            body.id = 'confirmBody';
            body.textContent = message;

            const actions = document.createElement('div');
            actions.className = 'modal-actions';

            const yes = document.createElement('button');
            yes.type = 'button';
            yes.className = 'btn btn-danger';
            yes.id = 'confirmYes';
            yes.textContent = 'Yes, Proceed';

            const no = document.createElement('button');
            no.type = 'button';
            no.className = 'btn btn-secondary';
            no.id = 'confirmNo';
            no.textContent = 'Cancel';

            actions.append(yes, no);
            modal.append(icon, title, body, actions);
            overlay.appendChild(modal);
            document.body.appendChild(overlay);

            function close() {
                document.removeEventListener('keydown', onKeydown, true);
                if (overlay.parentNode) document.body.removeChild(overlay);
                if (lastFocused && lastFocused.focus) lastFocused.focus();
            }

            function onKeydown(e) {
                if (e.key === 'Escape') {
                    e.preventDefault();
                    close();
                    return;
                }
                if (e.key !== 'Tab') return;
                // Trap focus between the two buttons.
                const focusable = [yes, no];
                const first = focusable[0];
                const last = focusable[focusable.length - 1];
                if (e.shiftKey && document.activeElement === first) {
                    e.preventDefault();
                    last.focus();
                } else if (!e.shiftKey && document.activeElement === last) {
                    e.preventDefault();
                    first.focus();
                }
            }

            yes.addEventListener('click', function() {
                close();
                if (onConfirm) onConfirm();
            });
            no.addEventListener('click', close);
            overlay.addEventListener('click', function(e) {
                if (e.target === overlay) close();
            });
            document.addEventListener('keydown', onKeydown, true);
            // Default to Cancel, so a stray Enter does not confirm a deletion.
            no.focus();
        }

        // ============================================================
        // SEARCH FILTER FOR TABLES
        // ============================================================
        function filterTable(inputId, tableId) {
            const input = document.getElementById(inputId);
            const table = document.getElementById(tableId);
            if (!input || !table) return;
            const filter = input.value.toLowerCase();
            const rows = table.querySelectorAll('tbody tr');
            rows.forEach(function(row) {
                const text = row.textContent.toLowerCase();
                row.style.display = text.includes(filter) ? '' : 'none';
            });
        }

        // ============================================================
        // FORMAT CURRENCY
        // ============================================================
        function formatCurrency(amount) {
            return 'Rs. ' + Number(amount).toLocaleString('en-IN');
        }

        // ============================================================
        // FLOATING LABEL FALLBACK (reliable across all browsers)
        // ============================================================
        function syncFloatingLabels() {
            document.querySelectorAll('.floating-group').forEach(function(group) {
                var control = group.querySelector('input, textarea, select');
                if (!control) return;
                group.classList.toggle('filled', control.value.trim() !== '');
            });
        }
        document.addEventListener('input', syncFloatingLabels);
        document.addEventListener('change', syncFloatingLabels);
        document.addEventListener('DOMContentLoaded', syncFloatingLabels);
        if (document.readyState !== 'loading') syncFloatingLabels();

        console.log('Samana Builders ERP — Theme System Active');
        console.log('Current theme:', document.documentElement.getAttribute('data-theme'));

    // ============================================================
    // PREVENT TOP-JUMP ON PLACEHOLDER ANCHORS
    // Any <a href="#"> must never force the page back to the top.
    // ============================================================
    document.addEventListener('click', function (e) {
        var a = e.target && e.target.closest ? e.target.closest('a[href="#"]') : null;
        if (a) e.preventDefault();
    });

    // ============================================================
    // PRESERVE SIDEBAR SCROLL POSITION ACROSS PAGE LOADS
    // The left sidebar (.sidebar-nav) has its own scrollbar; it must
    // not snap back to the top after clicking a menu item navigates.
    // ============================================================
    var SIDEBAR_SCROLL_KEY = 'samana_sidebar_scroll';
    function saveSidebarScroll() {
        var nav = document.querySelector('.sidebar-nav');
        if (!nav) return;
        if (nav.scrollTop > 0) {
            sessionStorage.setItem(SIDEBAR_SCROLL_KEY, String(nav.scrollTop));
        } else {
            sessionStorage.removeItem(SIDEBAR_SCROLL_KEY);
        }
    }
    function restoreSidebarScroll() {
        var nav = document.querySelector('.sidebar-nav');
        if (!nav) return;
        var y = parseInt(sessionStorage.getItem(SIDEBAR_SCROLL_KEY) || '0', 10);
        if (y > 0) {
            nav.scrollTop = y;
        }
        // If the newly active item is outside the visible area, bring it into view.
        // This prevents the sidebar staying stuck at the bottom after clicking a
        // top item while it was scrolled down.
        var active = nav.querySelector('a.nav-link.active');
        if (active) {
            var navRect = nav.getBoundingClientRect();
            var linkRect = active.getBoundingClientRect();
            var linkTop = linkRect.top - navRect.top + nav.scrollTop;
            var linkBottom = linkTop + linkRect.height;
            if (linkTop < nav.scrollTop || linkBottom > nav.scrollTop + nav.clientHeight) {
                nav.scrollTop = linkTop - (nav.clientHeight - linkRect.height) / 2;
            }
        }
    }
    window.addEventListener('beforeunload', saveSidebarScroll);
    document.addEventListener('DOMContentLoaded', function () {
        restoreSidebarScroll();
        document.querySelectorAll('.sidebar-nav a.nav-link').forEach(function (link) {
            link.addEventListener('click', saveSidebarScroll);
        });
    });

// ============================================================
// TOPBAR: sync page title + close user menu on outside click
// ============================================================
document.addEventListener('DOMContentLoaded', function() {
    var h1 = document.querySelector('.page-header h1');
    var title = document.querySelector('.topbar-title');
    if (h1 && title) title.textContent = h1.textContent.trim();

    // Close user menu on outside click
    document.addEventListener('click', function(e) {
        var menu = document.getElementById('userMenu');
        if (menu && menu.classList.contains('open') && !menu.contains(e.target)) {
            menu.classList.remove('open');
        }
    });

    // ============================================================
    // AUTO COLLAPSE: any table with more than 5 rows shows the
    // first 5 + a "View More / View Less" toggle in its card header.
    // Wires existing toggle buttons as well as creating new ones,
    // so templates can pre-mark tables (class="pr-collapsible")
    // and pre-place a button (id="*Toggle") without extra JS.
    // ============================================================
    document.querySelectorAll('table.sortable tbody').forEach(function(body) {
        var rows = body.querySelectorAll('tr').length;
        if (rows <= 5) return;
        if (body.dataset.collapseWired) return; // already bound

        var card = body.closest('.card');
        var header = card ? card.querySelector('.card-header') : null;

        // reuse an existing toggle button inside the card header if present
        var btn = header ? header.querySelector('.table-collapse-toggle, [id$="Toggle"]') : null;
        if (!btn) {
            btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-sm btn-ghost table-collapse-toggle';
            btn.textContent = 'View More';
            if (header) {
                var actions = header.querySelector('.card-actions');
                if (actions) {
                    actions.appendChild(btn);
                } else {
                    var wrap = document.createElement('div');
                    wrap.className = 'card-actions';
                    wrap.appendChild(btn);
                    header.appendChild(wrap);
                }
            } else if (card) {
                var container = body.closest('.table-container') || body;
                container.parentNode.insertBefore(btn, container);
            }
        }

        // only collapse if not already marked
        if (!body.classList.contains('pr-collapsible')) {
            body.classList.add('pr-collapsible');
        }

        btn.addEventListener('click', function() {
            var expanded = body.classList.toggle('expanded');
            btn.textContent = expanded ? 'View Less' : 'View More';
        });
        body.dataset.collapseWired = '1';
    });
});

// ============================================================
// NUMERIC INPUTS: DON'T CHANGE VALUE ON MOUSE WHEEL
// ============================================================
// A focused <input type="number"> increments/decrements when the wheel is used
// over it, which silently corrupts amounts while the user is just scrolling the
// page. erp.css already hides the spinner arrows; this removes the wheel
// behaviour too. Blurring (rather than preventDefault) keeps the listener
// passive so scrolling stays smooth, and also stops the arrow-key increment
// surprise once the field has lost focus.
document.addEventListener('wheel', function (e) {
    var el = document.activeElement;
    if (el && el.type === 'number' && el === e.target) {
        el.blur();
    }
}, { passive: true });
