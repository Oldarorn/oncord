<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
# QuickCSS

The easy way is oncord's Themes page: take a ready-made set, or click a square and pick a colour. The first pick switches QuickCSS on.
Picked colours are kept in settings.json and never written to the CSS file. Where both set a colour, the picked one wins;
"Reset" brings back the file's. The file in turn wins over themes, and themes over ClientTheme.

"Copy Theme" makes one line of text out of your colours and gradients, to send to someone. "Paste Theme" uses one, and "Undo"
brings the look before it back, also after a restart. A message with such a text has "Use This Theme" in its right-click menu
under oncord. You can read the text and [write one yourself](../../docs/theme-codes.md). Your pictures, CSS file and
ClientTheme's colours aren't in it.

If you can't read Discord any more, whatever the colours came from: open `.config/oncord/settings.json` in your home folder and change
`"QuickCSS": true` to `"QuickCSS": false`. Discord's own colours are back a moment after you save, and yours are kept. There are
[ways inside Discord](../../docs/theme-codes.md#the-way-back) too, also by keyboard.

## The CSS file

"Edit CSS File" on the same page opens `quickcss.css`. Discord's native app has no CSS, so only the colour variables count. Selectors, fonts, sizes and images are ignored.

    :root {
      --background-primary: #1e1f22;      /* the names Vencord themes use */
      --text-default: rgb(240 240 240);   /* or Phoenix's own */
    }

`quick_css_tokens.txt` lists Phoenix's names. Colours can be hex, `rgb()`, `hsl()`, a CSS colour name, `transparent` or
`var(--name)`. If two lines set the same colour, the later one wins.

What Discord draws over the chat (menus, profiles, the emoji and sticker window, dialogs) goes with the chat's colour unless the
file sets it: `--background-floating`, or Phoenix's `--background-surface-high`, `--background-surface-higher` and `--modal-background`.

## One part of the window

The server and the channel list share a colour, and so do the chat, the member list and threads. Each can have one of its own:
click it under "One part of Discord" on the Themes page, or use these in `quickcss.css` or a theme file:

    :root {
      --oncord-server-list: #1e1f22;     /* on the far left, and the bar at the top */
      --oncord-channel-list: #2b2d31;    /* also your direct messages */
      --oncord-chat: #313338;            /* also a forum's list of posts, and Friends */
      --oncord-member-list: #2b2d31;
      --oncord-threads: #2f3136;         /* threads and forum posts open beside the chat */
      --oncord-account-panel: #232428;   /* the box with your name, bottom left */
      --channeltextarea-background: #383a40;   /* the chat bar */
    }

A part without one keeps the colour it shares. These are never see-through. Text has the same colour in the whole window, so
don't mix very light and very dark parts. What sets a shared colour later (a pick over the file, the file over a theme) also
covers the parts set before it. An older oncord ignores these names.

Still shared: a forum's list of posts goes with the chat, the bar at the top with the server list, and a thread's chat bar with
the chat's.

"Start Editing" on the Themes page closes Settings. A click on a part of Discord then opens them again with that part's settings on
top. Esc stops it, and so does a call that rings. oncord clicks beside Settings and on the gear for you, so this needs a Discord
it knows. If it can't see the gear it doesn't click: open Settings, Themes yourself then, and the part is on top there.

On the Themes page a part can also have its own gradient or picture. They go over what all of Discord has, and a gradient goes
over a colour. With a light Discord theme a dark gradient is drawn light, and with a dark theme a light one dark, so text shows
on it. "See-through" says how much of the picture behind all of Discord shows in that part: 0 % is none. The server list's
picture isn't in the bar at the top. "Reset This Part" takes away all that the part has of its own.

## Gradients

Pick one under Gradient on the Themes page, or put it in `quickcss.css` or a theme file:

    :root {
      --background-primary: #1f2c63;     /* for an oncord without gradients */
      --background-secondary: #1b2757;
      --oncord-gradient: linear-gradient(135deg, #0b3038, #1f2c63 50%, #43206a);
    }

It lies behind the whole window. Two to six colours, an angle or `to right`, and percentages if you like. The file's colours
for the chat, the lists, the chat bar, single parts and what is drawn over them don't count then. Its other colours do, and so
does what you picked for a single part.
Colours that would make text hard to read are drawn darker or lighter. Only you see it.

## Your own picture

Choose Picture on the Themes page puts a PNG, JPG or WebP picture (up to 30 MB) behind all of Discord. Under Strength you set how
much of it you see: the fainter it is, the easier Discord is to read. The chat bar, menus, pop-ups and Settings have none, so they
stay easy to read. oncord makes a big picture smaller once and keeps it in its own folder, without what your camera wrote into it.
It's never sent to Discord. Remove deletes it. A backup of your settings doesn't have the picture in it.

## If you can't read anything any more

A theme can make every text invisible. To get out without seeing anything in Discord:

1. Quit Discord.
2. Open oncord's folder: `%USERPROFILE%\.config\oncord` on Windows, `~/.config/oncord` on Linux and Mac.
3. Make a new folder in it called `no-themes`, and open Discord.

While it's there, oncord reads no theme and no CSS file, and your own colours and pictures aren't shown. Nothing is deleted. Switch
a theme on, pick a colour or click "Edit CSS File" on the Themes page and it's gone again: your colours, pictures and CSS file are
back, and all other themes are off. If you delete the folder yourself, everything is as it was before.

oncord does the same by itself if it stopped in the middle of reading a theme, and tells you.

A theme file can have up to 1 MB and `quickcss.css` up to 4 MB. One that takes longer than a few seconds to read isn't used.

## With a Nitro theme

Your gradient and background colours are drawn instead of Discord's own Nitro theme. The theme stays saved in your account, and
shows again wherever you have no colour of your own. Behind your own picture you see its first colour.
