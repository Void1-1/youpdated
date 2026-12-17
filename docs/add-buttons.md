<!-- The site shows "site-only" blocks and leaves out "github-only" ones (website/variants.py). GitHub does the opposite. -->

# "Add to Youpdated" buttons

If you publish something people follow, such as a project, a game, a package, or a blog, a button on your site lets them follow it in Youpdated in one click.

<!-- site-only
[:youpdated-add: Add to Youpdated](youpdated://add?url=https%3A%2F%2Fgithub.com%2FVoid1-1%2Fyoupdated){ .md-button .md-button--primary }

This one follows Youpdated's own releases.
-->

<!-- github-only -->
<a href="https://void1-1.github.io/youpdated/add/#url=https%3A%2F%2Fgithub.com%2FVoid1-1%2Fyoupdated"><img src="assets/badges/add-to-youpdated.svg" alt="Add to Youpdated" height="28"></a>

This one follows Youpdated's own releases. It goes through the [add page](#readmes-on-github-and-pypi), so it works here on GitHub too.
<!-- /github-only -->

## The link

```text
youpdated://add?url=<what to follow>
```

`url` takes anything you could paste into Youpdated's **+** or give to `youpdated add`. A link to the page that has your releases works best:

| You publish | `url` |
| --- | --- |
| A GitHub, GitLab, or Codeberg repo | `https://github.com/owner/repo` |
| A Python, npm, or Homebrew package | `https://pypi.org/project/name/`, `https://www.npmjs.com/package/name`, `https://formulae.brew.sh/formula/name` |
| A game on Steam or itch.io | `https://store.steampowered.com/app/440/`, `https://name.itch.io/game` |
| A blog, changelog, or news page | Its RSS or Atom feed, such as `https://example.com/feed.xml` |
| A YouTube channel | `https://www.youtube.com/@handle` |

A plain web page works too: Youpdated fetches it to find a feed or a version, and shows what it found before adding anything. A direct link skips that step. See [Sources](../README.md#sources) for everything Youpdated can follow.

Encode the value, so its own `?`, `&`, and `#` survive:

<!-- site-only
=== "JavaScript"

    ```js
    const link = "youpdated://add?url=" + encodeURIComponent("https://github.com/owner/repo");
    ```

=== "Python"

    ```python
    from urllib.parse import quote

    link = "youpdated://add?url=" + quote("https://github.com/owner/repo", safe="")
    ```
-->

<!-- github-only -->
```js
const link = "youpdated://add?url=" + encodeURIComponent("https://github.com/owner/repo");
```

```python
from urllib.parse import quote

link = "youpdated://add?url=" + quote("https://github.com/owner/repo", safe="")
```
<!-- /github-only -->

## What happens on click

- **With [Youpdated for Mac](macos-app.md) or [Windows](windows-app.md):** the app opens with Add filled in and checks what the link points at. Nothing is added until the person confirms.
- **Without the app:** the browser has nothing to open the link with. Depending on the browser, nothing happens or it shows an error. Put the command for the command-line tool next to the button, so everyone has a way to add your content:

    ```sh
    youpdated add https://github.com/owner/repo
    ```

The command-line tool doesn't open `youpdated://` links, and the desktop apps are in beta, so many Youpdated users will need the command.

## In release notes and posts

An add link can also go in your release notes, posts, or news: on GitHub, GitLab, or Codeberg releases, in a feed's posts, Steam news, an itch.io devlog, or a YouTube video's description. Either link works, `youpdated://add?url=...` or the [add page](#readmes-on-github-and-pypi)'s.

People using the desktop apps can turn on **Settings → View → Show Add to Youpdated buttons** (off by default). Which then looks for add links in new updates, and the update will show a **Follow** button for each Youpdated link (up to 3) in place of the link, with the name and source of what it follows. It opens Add, like a click on your site does. The command-line tool doesn't show them.

## The icons

<!-- site-only
| | Download | Use it |
| --- | --- | --- |
| :youpdated-add: | [add.svg](assets/icons/youpdated/add.svg) | Most places. The badge will stay coral with a white plus |
| :youpdated-add-mono: | [add-mono.svg](assets/icons/youpdated/add-mono.svg) | Where needed. The full icon can be recolored |
-->

<!-- github-only -->
| | Download | Use it |
| --- | --- | --- |
| <img src="assets/icons/youpdated/add.svg" alt="" width="28"> | [add.svg](assets/icons/youpdated/add.svg) | Most places. The badge will stay coral with a white plus |
| <img src="assets/icons/youpdated/add-mono.svg" alt="" width="28"> | [add-mono.svg](assets/icons/youpdated/add-mono.svg) | Where needed. The full icon can be recolored |
<!-- /github-only -->

The bell, and all of the one-color icon, are drawn in the surrounding text color (`currentColor`), so they can fit both light and dark buttons. That only works when the SVG is placed in your page's HTML. As an `<img>`, it can't see the text color and the bell will appear black. Please copy the files rather than linking to them on the docs site.

## Premade example button

For a site of your own, here is a self-contained button.

<!-- site-only
<div class="yp-demo" markdown="0">
--8<-- "website/add-button.html"
</div>

```html
--8<-- "website/add-button.html"
```
-->

<!-- github-only -->
It's in [website/add-button.html](../website/add-button.html).
<!-- /github-only -->

Replace the encoded value after `url=` with your desired url. On a site built with Zensical or Material for MkDocs, with the icon in your custom icons folder, it can be a Markdown button:

```markdown
[:youpdated-add: Add to Youpdated](youpdated://add?url=https%3A%2F%2Fgithub.com%2Fowner%2Frepo){ .md-button .md-button--primary }
```

## READMEs on GitHub and PyPI

GitHub and PyPI remove links that don't start with `http://` or `https://` from READMEs, so a `youpdated://` link there shows as plain text. You can link to the docs site's add page instead, with the same encoded value after `#url=`:

```text
https://void1-1.github.io/youpdated/add/#url=https%3A%2F%2Fgithub.com%2Fowner%2Frepo
```

It shows what's being followed, a button that opens the app, the command for the command-line tool, and where to get Youpdated. The value is never sent to a server and the docs site doesn't ever see what people follow with it. Nothing will open until the person clicks the add button.

With the button as an image:

```markdown
[![Add to Youpdated](https://void1-1.github.io/youpdated/assets/badges/add-to-youpdated.svg)](https://void1-1.github.io/youpdated/add/#url=https%3A%2F%2Fgithub.com%2Fowner%2Frepo)
```

<!-- site-only
<a href="add/#url=https%3A%2F%2Fgithub.com%2FVoid1-1%2Fyoupdated"><img src="assets/badges/add-to-youpdated.svg" alt="Add to Youpdated"></a>
-->

<!-- github-only -->
That's the same button as the one on top of this page.
<!-- /github-only -->

GitHub and PyPI show README images through their own image proxies, so linking the image from the docs site is fine there. Elsewhere, [download it](assets/badges/add-to-youpdated.svg) and serve your own copy.

## Suggested Wording

Label the button "Add to Youpdated", or "Follow in Youpdated". Keep the icon's shapes as they are, and use one of the two versions above. Use a button only to follow what your own page is about, and don't suggest Youpdated endorses your project.
