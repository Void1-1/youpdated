// Split Add to Youpdated buttons (website/buttons.py): "CLI" copies the command-line tool's command
document.addEventListener('click', function (event) {
  var button = event.target.closest('[data-yp-copy]');
  if (!button) return;
  var text = button.getAttribute('data-yp-copy');
  var label = button.getAttribute('data-yp-label') || button.textContent;
  button.setAttribute('data-yp-label', label);

  var show = function (message) {
    button.textContent = message;
    clearTimeout(button.ypTimer);
    button.ypTimer = setTimeout(function () {
      button.textContent = label;
    }, 1500);
  };
  // Without the clipboard API (an http page), a selected textarea and the old copy command
  var fallback = function () {
    var area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (e) {}
    area.remove();
    show(ok ? 'Copied' : 'Copy failed');
  };
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(function () {
      show('Copied');
    }, fallback);
  } else {
    fallback();
  }
});
