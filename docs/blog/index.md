<!--
  News: status updates and what's coming next. Posts go in docs/blog/posts/, one file each, and go live once on main, without waiting for a release (see .github/workflows/docs.yml). Unlike other pages they need front matter:

  ---
  date: 2026-12-05
  title: The post's title
  description: A sentence or two on what the post is about, for search results and link previews
  ---

  Put the title there, not in a "#" heading, so the feed's entries don't repeat it. The description isn't shown on the page or in the feed. A long post can end the excerpt this page lists with an HTML comment holding only the word "more". The feed carries whole posts.

  A follow-up to an earlier post adds "follows: <that post's title>", and is listed under it here, with the two moved up to the follow-up's place (overrides/blog.html). Always name the first post, even for a second follow-up. To link the two from each post's sidebar, give each a "links:" list holding the other's path, like "- blog/posts/encryption-overhaul.md".

  A youpdated://add?url=... link on a line of its own shows as the Add to Youpdated button, bare or as [Label](youpdated://add?url=...) (website/buttons.py). Its tooltip is the youpdated add command. With { .cli } on the link, or on the line under a bare one, the button gets a divider and "CLI", which copies that command. Several add links in one paragraph, with nothing else in it, are buttons on one line, which can also hold other buttons written with { .md-button }, like the RSS one below; there { .cli } on a link splits only that one. Inside a sentence, either kind is a smaller button in the line; a bare one there ends at the first space, so encode spaces as %20 or use [label](...). [](youpdated://add?url=...) with no label is labeled Add to Youpdated. In the feed the button links to the site's /add/ page instead, since feed readers drop youpdated:// links, and "CLI" becomes the command as text (website/feed.py).
-->

# News

Status updates, and what's coming next for Youpdated.

[Add to Youpdated](youpdated://add?url=https://void1-1.github.io/youpdated/news.xml){ .cli }
[:lucide-rss: RSS feed](../news.xml){ .md-button }

The button opens Youpdated for [Mac](../macos-app.md) or [Windows](../windows-app.md), which shows the feed before adding it. With the command-line tool:

```sh
youpdated add https://void1-1.github.io/youpdated/news.xml
```

## Posts { .yp-news__posts }
