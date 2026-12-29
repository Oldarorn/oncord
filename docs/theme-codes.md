<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
# Writing a theme by hand

"Copy Theme" on the Themes page makes one line of text out of your colours and gradients. You can also write or change one yourself:

    oncord-theme dark text=#f3ecff links=#ff9ebc buttons=#b8436b servers=#5a1020-#102a60 messages=#2f1b4e-#6a2549-#7d3f2b/180

To use it, copy it and click "Paste Theme", or right-click a message that has it and pick "Use This Theme" under oncord.

1. Start with `oncord-theme`.
2. Then say which of Discord's own themes it's made for: `dark`, `light`, `darker` or `midnight`. You can leave this out.
3. Then add `part=colour` for each part you want to change, with spaces between.

A colour is six digits, as in CSS. Two to four of them with `-` between make a gradient. It goes down to the right. For another
direction add `/180` (down), `/90` (right) or `/45` (up to the right).

| Part | What it is | Gradient? |
|---|---|---|
| `chat` | behind the messages, the member list and threads | no |
| `lists` | the server list and the channel list | no |
| `panel` | your account panel and Settings | no |
| `bar` | where you type | no |
| `text` | messages, names and titles | no |
| `faded` | times, channel names and small print | no |
| `links` | web addresses | no |
| `buttons` | main buttons, and switches that are on | no |
| `mentions` | your @name | no |
| `servers`, `channels`, `account`, `messages`, `members`, `threads` | one part alone, over the ones above | yes |
| `all` | a gradient behind all of Discord, in the place of the first four | only |

Capital letters, line breaks and backticks around it don't matter. What oncord doesn't know is left out, and if a part is there
twice the last one counts. A message can have several themes: the first one with colours is used. Only what you can see in the
message counts, so nothing after a link with a name (`[name](address)`) or in a spoiler does.

Your pictures, CSS file and ClientTheme's colours are never in the text, and stay as they are when you use one.

## Light and dark

Discord can go from dark to light later, also by itself with "Same as Device Theme". A theme that couldn't be read then keeps the
backgrounds it needs: those Discord has when you use it, or those of the theme it's made for. So your Discord stays dark (or
light) until you click Undo. Colours that you pick on the Themes page yourself aren't changed or refused. If you only pick a
light text on a dark Discord, it's hard to read once Discord goes light: the page then says so under the colour.

## What a theme can't do

It comes from strangers, so oncord only takes the names above and numbers from it. It can't hold CSS, a path or an address, and
nothing is loaded or sent because of one. Only a click uses it. oncord checks the text of menus, Settings, its own notices and
red warnings against what is behind it, in all four of Discord's themes, and doesn't use a theme that hides one. It asks for a
second click if other text would be hard to read, if links look like normal text, or if normal text looks like a red warning.
That is a check of the colours oncord knows Discord uses, not of every corner of Discord.

## The way back

- "Undo" on the Themes page, or "Undo Theme" where you picked "Use This Theme". It still works after a restart.
- By keyboard, on the Themes page: Tab goes from button to button, and Enter clicks. In Discord 2.0.102204 on Linux this is all of
  it: Ctrl + comma, 6 times Shift + Tab, 10 times down, Enter, 9 times Tab, Enter. Other versions can have more or fewer rows.
- Without Discord: open `.config/oncord/settings.json` in your home folder with a text editor and change `"QuickCSS": true` to
  `"QuickCSS": false`. Discord's own colours are back a moment after you save. Yours are kept, and so is Undo.

For whoever changes the code: `core/theme_codes.py` reads the text and imports nothing but `re`, `core/theme_share.py` checks what
it gave once more. The names never change their meaning, as people keep their themes. `tests/test_theme_codes.py` holds all this.
