// The /add/ page (add.md): an https stand-in for youpdated://add?url=..., for READMEs and
// other places that drop links to other schemes
document$.subscribe(function () {
  var page = document.querySelector(".yp-add")
  if (!page) return
  var part = function (name) { return page.querySelector('[data-yp-add="' + name + '"]') }

  var value = (new URLSearchParams(location.hash.slice(1)).get("url") || "").trim()
  var ok = value.length > 0 && value.length <= 2000 && !/[\u0000-\u001f\u007f]/.test(value)
  part("ready").hidden = !ok
  part("missing").hidden = ok
  if (!ok) return

  // As text: the value is whatever the link says
  part("value").textContent = value
  part("open").href = "youpdated://add?url=" + encodeURIComponent(value)
  // Quoted for the shell unless it's plainly safe
  var quoted = /^[\w@%+=:,./~-]+$/.test(value) ? value : "'" + value.replace(/'/g, "'\\''") + "'"
  part("command").querySelector("code").textContent = "youpdated add " + quoted
  // The same command as the button's tooltip, like the site's other add buttons
  part("open").title = "youpdated add " + quoted
})
