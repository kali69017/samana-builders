/*
 * Turn long <select> menus into type-to-filter comboboxes.
 *
 * Why this is one shared file rather than per-page code: the ERP renders
 * dropdowns from 173 widget declarations across 29 templates, and several of
 * them are long enough to be unusable — 160 projects, 157 customers, 82 plots,
 * 53 agents. Copying an implementation into each template would mean fixing
 * every bug that many times.
 *
 * How it behaves:
 *   - The <select> is kept and stays the field that posts. This writes a value
 *     into it and fires `change`, so every existing handler keeps working.
 *   - The <select> is hidden only once the combobox is wired up, so a browser
 *     without JavaScript — or with this file failing to load — still shows a
 *     working native control instead of nothing at all.
 *   - optgroups are preserved: the plot picker groups plots under their
 *     project, and flattening that would lose the only thing telling two
 *     identically-numbered plots apart.
 *
 * What it deliberately leaves alone:
 *   - Short menus. A native select of 8 options opens faster than any
 *     replacement, and on a phone it opens the OS picker, which is better than
 *     anything written here. The threshold is MIN_OPTIONS below.
 *   - Multi-selects, which need a different interaction altogether.
 *   - Anything marked `data-search="off"`.
 * Force it on a short menu with `data-search="on"`.
 */
(function () {
    'use strict';

    // Below this, the native control wins. The ERP's menus cluster at either
    // end — most are 2-9 options, the painful ones are 28-160 — so the exact
    // value is not delicate.
    var MIN_OPTIONS = 10;

    // Rendering every row of a long menu on each keystroke is wasted work.
    var MAX_RENDERED = 50;

    var counter = 0;

    function textOf(option) {
        return (option.textContent || '').trim();
    }

    function optionsOf(select) {
        // Flat list, each remembering the group it came from.
        var out = [];
        Array.prototype.forEach.call(select.options, function (option) {
            var parent = option.parentElement;
            out.push({
                value: option.value,
                text: textOf(option),
                group: parent && parent.tagName === 'OPTGROUP'
                    ? (parent.label || '') : '',
                disabled: option.disabled,
                blank: option.value === ''
            });
        });
        return out;
    }

    function shouldEnhance(select) {
        if (select.multiple) return false;
        if (select.disabled) return false;
        if (select.dataset.searchable === 'done') return false;
        var flag = select.dataset.search;
        if (flag === 'off') return false;
        if (flag === 'on') return true;
        return select.options.length >= MIN_OPTIONS;
    }

    function enhance(select) {
        if (!shouldEnhance(select)) return;
        select.dataset.searchable = 'done';

        var id = 'ss-' + (++counter);
        var model = optionsOf(select);

        var wrap = document.createElement('div');
        wrap.className = 'ss-combo';

        var input = document.createElement('input');
        input.type = 'text';
        input.className = select.className || 'form-control';
        input.id = id + '-input';
        input.autocomplete = 'off';
        input.setAttribute('role', 'combobox');
        input.setAttribute('aria-expanded', 'false');
        input.setAttribute('aria-autocomplete', 'list');
        input.setAttribute('aria-controls', id + '-list');
        input.placeholder = select.dataset.searchPlaceholder || 'Type to search';

        var list = document.createElement('ul');
        list.className = 'ss-list';
        list.id = id + '-list';
        list.setAttribute('role', 'listbox');
        list.hidden = true;

        wrap.appendChild(input);
        select.parentNode.insertBefore(wrap, select);

        // The list lives on <body>, not next to the input.
        //
        // Every card in this ERP carries `animate-fade-up`, whose keyframes
        // set a transform — and a transform creates a stacking context, so a
        // z-index on the list only ever competed with its own card's
        // contents. The card below simply painted over it, which is how the
        // role filter on the users page came out half hidden behind "System
        // Users". Raising the z-index cannot fix that, and neither can
        // `position: fixed`: a transformed ancestor becomes the containing
        // block for fixed descendants too. Leaving the card is the fix.
        document.body.appendChild(list);

        // Point the select's own <label> at the input, so clicking the label
        // focuses the control the user can actually see.
        //
        // Named labelEl, not label: `var label` in this scope would overwrite
        // the `label()` function declared below — var hoists and the
        // assignment wins, so every later call threw "label is not a
        // function" and the box kept showing whatever had been typed.
        if (select.id) {
            var labelEl = document.querySelector('label[for="' + select.id + '"]');
            if (labelEl) labelEl.htmlFor = input.id;
        }

        var activeIndex = -1;
        var shown = [];

        function place() {
            var rect = input.getBoundingClientRect();
            var below = window.innerHeight - rect.bottom;
            list.style.width = rect.width + 'px';
            list.style.left = (rect.left + window.pageXOffset) + 'px';
            // Open upwards when the bottom of the window is closer than the
            // list is tall, so the choices are not off the screen.
            if (below < 180 && rect.top > below) {
                list.style.top = 'auto';
                list.style.bottom =
                    (window.innerHeight - rect.top - window.pageYOffset + 2) + 'px';
            } else {
                list.style.bottom = 'auto';
                list.style.top = (rect.bottom + window.pageYOffset + 2) + 'px';
            }
        }

        function track() {
            if (!list.hidden) place();
        }

        function close() {
            list.hidden = true;
            list.innerHTML = '';
            window.removeEventListener('scroll', track, true);
            window.removeEventListener('resize', track);
            input.setAttribute('aria-expanded', 'false');
            input.removeAttribute('aria-activedescendant');
            activeIndex = -1;
            shown = [];
        }

        function label(option) {
            return option.group ? option.group + ' — ' + option.text : option.text;
        }

        function highlight(text, query) {
            if (!query) return document.createTextNode(text);
            var at = text.toLowerCase().indexOf(query);
            if (at === -1) return document.createTextNode(text);
            var frag = document.createDocumentFragment();
            frag.appendChild(document.createTextNode(text.slice(0, at)));
            var mark = document.createElement('mark');
            mark.textContent = text.slice(at, at + query.length);
            frag.appendChild(mark);
            frag.appendChild(document.createTextNode(text.slice(at + query.length)));
            return frag;
        }

        function setActive(index) {
            var nodes = list.querySelectorAll('.ss-option');
            if (!nodes.length) return;
            if (index < 0) index = nodes.length - 1;
            if (index >= nodes.length) index = 0;
            Array.prototype.forEach.call(nodes, function (node, i) {
                node.setAttribute('aria-selected', i === index ? 'true' : 'false');
            });
            activeIndex = index;
            var active = nodes[index];
            input.setAttribute('aria-activedescendant', active.id);
            if (active.offsetTop < list.scrollTop) {
                list.scrollTop = active.offsetTop;
            } else if (active.offsetTop + active.offsetHeight >
                       list.scrollTop + list.clientHeight) {
                list.scrollTop = active.offsetTop + active.offsetHeight - list.clientHeight;
            }
        }

        function choose(option) {
            select.value = option.value;
            input.value = option.blank ? '' : label(option);
            close();
            // Assigning .value in script does not fire change, and plenty of
            // this app's behaviour hangs off a select's change handler — the
            // dependent phase and plot menus, for two.
            select.dispatchEvent(new Event('change', { bubbles: true }));
        }

        function open(query) {
            var matches = model.filter(function (option) {
                if (option.blank) return false;
                if (!query) return true;
                return label(option).toLowerCase().indexOf(query) !== -1;
            });
            list.innerHTML = '';
            if (!matches.length) {
                var empty = document.createElement('li');
                empty.className = 'ss-empty';
                empty.textContent = 'No matches';
                list.appendChild(empty);
                reveal();
                shown = [];
                return;
            }
            shown = matches.slice(0, MAX_RENDERED);
            var lastGroup = null;
            shown.forEach(function (option, index) {
                if (option.group && option.group !== lastGroup) {
                    var head = document.createElement('li');
                    head.className = 'ss-group';
                    head.textContent = option.group;
                    list.appendChild(head);
                    lastGroup = option.group;
                }
                var item = document.createElement('li');
                item.className = 'ss-option';
                item.id = id + '-option-' + index;
                item.setAttribute('role', 'option');
                item.setAttribute('aria-selected', 'false');
                if (option.disabled) item.classList.add('ss-disabled');
                item.appendChild(highlight(option.text, query));
                if (!option.disabled) {
                    // mousedown, not click: blur fires first and would close
                    // the list before a click could land on it.
                    item.addEventListener('mousedown', function (event) {
                        event.preventDefault();
                        choose(option);
                    });
                }
                list.appendChild(item);
            });
            if (matches.length > shown.length) {
                var more = document.createElement('li');
                more.className = 'ss-empty';
                more.textContent = (matches.length - shown.length) +
                    ' more - keep typing to narrow it down';
                list.appendChild(more);
            }
            reveal();
            activeIndex = -1;
        }

        function reveal() {
            list.hidden = false;
            input.setAttribute('aria-expanded', 'true');
            place();
            // The list no longer moves with the field, so follow it. Capture
            // phase: the scroll may happen in any pane, not just the window.
            window.addEventListener('scroll', track, true);
            window.addEventListener('resize', track);
        }

        function syncFromSelect() {
            var current = model.filter(function (option) {
                return option.value === select.value;
            })[0];
            input.value = current && !current.blank ? label(current) : '';
        }

        input.addEventListener('input', function () {
            var query = input.value.trim().toLowerCase();
            if (query === '' && select.value !== '') {
                // Emptying the box clears the choice; otherwise a dependent
                // menu keeps showing children of something nobody has chosen.
                select.value = '';
                select.dispatchEvent(new Event('change', { bubbles: true }));
            }
            open(query);
        });

        input.addEventListener('focus', function () {
            open(input.value.trim().toLowerCase());
        });

        // Clicking a box that already has focus fires no `focus` event, so
        // after picking something, clicking it again did nothing at all — the
        // one way back to the list was to click elsewhere first.
        input.addEventListener('click', function () {
            if (list.hidden) open(input.value.trim().toLowerCase());
        });

        input.addEventListener('keydown', function (event) {
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                if (list.hidden) open(input.value.trim().toLowerCase());
                event.preventDefault();
                setActive(activeIndex + (event.key === 'ArrowDown' ? 1 : -1));
            } else if (event.key === 'Enter') {
                if (!list.hidden && activeIndex >= 0 && shown[activeIndex]) {
                    // Only swallow Enter while it is picking something, so it
                    // still submits the form the rest of the time.
                    event.preventDefault();
                    choose(shown[activeIndex]);
                }
            } else if (event.key === 'Escape') {
                close();
            }
        });

        input.addEventListener('blur', function () {
            window.setTimeout(function () {
                close();
                // Typing something that matches nothing must not look like a
                // choice: put back whatever the select actually holds.
                syncFromSelect();
            }, 150);
        });

        // Anything that sets the select directly — other scripts, a dependent
        // menu being rebuilt — keeps the visible box honest.
        select.addEventListener('change', function () {
            if (document.activeElement !== input) syncFromSelect();
        });

        // The options of a dependent menu are replaced wholesale after its
        // parent changes, so the model has to be rebuilt from the new ones.
        var observer = new MutationObserver(function () {
            model = optionsOf(select);
            if (document.activeElement !== input) syncFromSelect();
        });
        observer.observe(select, { childList: true, subtree: true });

        select.hidden = true;
        select.setAttribute('aria-hidden', 'true');
        select.tabIndex = -1;
        syncFromSelect();
    }

    function scan(root) {
        var scope = root || document;
        Array.prototype.forEach.call(scope.querySelectorAll('select'), enhance);
    }

    document.addEventListener('DOMContentLoaded', function () {
        scan(document);
        // Formsets add rows after load (project phases, for one).
        var added = new MutationObserver(function (records) {
            records.forEach(function (record) {
                Array.prototype.forEach.call(record.addedNodes, function (node) {
                    if (node.nodeType !== 1) return;
                    if (node.tagName === 'SELECT') enhance(node);
                    else scan(node);
                });
            });
        });
        added.observe(document.body, { childList: true, subtree: true });
    });

    // Exposed so a page can re-run it after building markup of its own.
    window.enhanceSelects = scan;
})();
