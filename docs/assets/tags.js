// Groups the tags in the search filters by category (tag_categories in zensical.toml)
(function () {
  var data = document.getElementById('yp-tag-categories');
  if (!data) return;
  var places = new Map();
  JSON.parse(data.textContent).forEach(function (category) {
    category.tags.forEach(function (tag) {
      places.set(tag, { order: places.size, category: category.name });
    });
  });

  var STYLE =
    // "Tags" above the first category
    'h4:has(~ [data-yp-tags]) { display: none }' +
    '[data-yp-category]::before {' +
    '  content: attr(data-yp-category); display: block; padding: 12px 8px 4px;' +
    '  font-size: 12px; font-weight: 700; opacity: .5 }';

  var place = function (item) {
    var label = item.querySelector('button > span');
    return (
      (label && places.get(label.textContent)) || {
        order: places.size,
        category: 'Other',
      }
    );
  };

  var sorted = function (list) {
    return Array.from(list.children).sort(function (a, b) {
      return a.style.order - b.style.order;
    });
  };

  // The theme's arrow keys go by count
  var onKey = function (event) {
    if (event.altKey || event.ctrlKey || event.metaKey || event.isComposing)
      return;
    var items = sorted(event.currentTarget);
    var at = items.indexOf(event.target.closest('li'));
    var to = {
      ArrowDown: at + 1,
      ArrowUp: at - 1,
      Home: 0,
      End: items.length - 1,
    }[event.key];
    if (at < 0 || to === undefined) return;
    event.preventDefault();
    event.stopPropagation();
    items[Math.max(0, Math.min(to, items.length - 1))]
      .querySelector('button')
      .focus();
  };

  var arrange = function (root) {
    var list = root.querySelector('ol[role=toolbar]');
    if (!list || !list.children.length) return;
    Array.from(list.children).forEach(function (item) {
      item.style.order = place(item).order;
    });
    var last;
    sorted(list).forEach(function (item) {
      var category = place(item).category;
      if (category !== last) item.setAttribute('data-yp-category', category);
      else item.removeAttribute('data-yp-category');
      last = category;
    });
    if (!list.hasAttribute('data-yp-tags')) {
      list.setAttribute('data-yp-tags', '');
      list.addEventListener('keydown', onKey, true);
    }
    if (list.contains(root.activeElement)) return;
    var next =
      list.querySelector('[aria-pressed=true]') ||
      sorted(list)[0].querySelector('button');
    if (next) next.dispatchEvent(new FocusEvent('focusin'));
  };

  var found = new WeakSet();
  var find = function () {
    Array.from(document.body.children).forEach(function (host) {
      var root = host.shadowRoot;
      if (!root || found.has(root)) return;
      found.add(root);
      var style = document.createElement('style');
      style.textContent = STYLE;
      root.appendChild(style);
      new MutationObserver(function () {
        arrange(root);
      }).observe(root, { childList: true, subtree: true });
      arrange(root);
    });
  };
  new MutationObserver(find).observe(document.body, { childList: true });
  find();
})();
