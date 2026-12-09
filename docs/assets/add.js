// The /add/ page (add.md): an https stand-in for youpdated://add?url=..., for READMEs and
// other places that drop links to other schemes
(function () {
  // The value as one argument in sh, PowerShell, and Command Prompt
  // Anyone can write a link to this page, so the command must be safe to paste into any terminal
  var shellQuote = function (value) {
    if (value[0] === '-') return null;
    var isUrl = /^https?:\/\//i.test(value);
    if (value.indexOf('%') >= 0) {
      if (!isUrl) return null;
      try {
        decodeURIComponent(value);
      } catch (e) {
        return null;
      }
    }
    var unsafe = /[^\p{L}\p{M}\p{N}\-._~:/?#[\]@&'()*+,;=%]/gu;
    if (isUrl)
      value = value.replace(unsafe, function (c) {
        return c === '!' ? '%21' : encodeURIComponent(c);
      });
    else if (value.replace(/ /g, '').search(unsafe) >= 0) return null;
    if (/%cd%/i.test(value)) return null;
    return /^[A-Za-z0-9][A-Za-z0-9_%+=:./@-]*$/.test(value)
      ? value
      : '"' + value + '"';
  };

  var fill = function () {
    var page = document.querySelector('.yp-add');
    if (!page) return;
    var part = function (name) {
      return page.querySelector('[data-yp-add="' + name + '"]');
    };

    var value = (
      new URLSearchParams(location.hash.slice(1)).get('url') || ''
    ).trim();
    var ok =
      value.length > 0 &&
      value.length <= 2000 &&
      !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(value);
    part('ready').hidden = !ok;
    part('missing').hidden = ok;
    if (!ok) return;

    part('value').textContent = value;
    part('open').href = 'youpdated://add?url=' + encodeURIComponent(value);
    var quoted = shellQuote(value);
    part('command').hidden = quoted === null;
    var command = quoted === null ? '' : 'youpdated add ' + quoted;
    part('command').querySelector('code').textContent = command;
    part('open').title = command;
  };

  document$.subscribe(fill);
  window.addEventListener('hashchange', function () {
    if (new URLSearchParams(location.hash.slice(1)).has('url')) fill();
  });
})();
