# Publishing the extension on the Chrome Web Store

Build the upload from `backend/`:

```
uv run python -m ytarr.services.extension > ytarr-store.zip
```

It is the same extension as the Profile page's download, with two differences: no connection inside
(people connect with a code from their Profile), and cookie sharing is off until they turn it on.
Raise `version` in `extension/manifest.json` before each upload.

Everything below is for the store's forms. Keep it accurate: say what the extension does, including
the downloads and the cookies. If the store rejects it, don't disguise it; people can still use the
Profile page's download.

## Listing

- **Visibility:** Unlisted
- **Category:** Tools
- **Privacy policy:** <https://github.com/BenJonesVA/YTarr/blob/main/docs/extension-privacy.md>
- **Homepage:** <https://github.com/BenJonesVA/YTarr>

**Description**

> YTarr is free, open-source software you run on your own server to follow YouTube channels and keep
> their videos in your library. This extension connects your browser to your YTarr server. It does
> nothing without one.
>
> - A YTarr button on YouTube videos sends the video to your server to download, or to request if
>   you aren't an admin there. It also shows whether your server already has the video.
> - Right-click a YouTube link and choose Send to YTarr.
> - Optional, and off until you turn it on: share your YouTube sign-in (your youtube.com cookies)
>   with your server, so it can recommend channels from your Home feed, subscriptions, likes and
>   history. These cookies give access to your YouTube account, so share them only with a server you
>   trust.
>
> When you open a YouTube video, its ID is sent to your server to check whether it's there. Nothing is
> sent to the developer or anyone else. Download only videos you have the right to.
>
> To connect: in YTarr, open Profile, choose Connect with a code, and paste the code in the
> extension's settings.

## Privacy practices

**Single purpose:** Connects YouTube in this browser to the user's own YTarr server, to send it
videos and, if they choose, let it make recommendations from their YouTube account.

| Permission | Justification |
| --- | --- |
| `storage` | Keeps the server's address, the access token and the last result. |
| `alarms` | Contacts the server every 6 hours, and retries when it can't be reached. |
| `contextMenus` | Adds "Send to YTarr" to the menu for YouTube links and videos. |
| `cookies` (optional) | Only after the user turns on cookie sharing: reads youtube.com cookies and sends them to the user's own server, which uses them to read their Home feed, subscriptions, likes and history. |
| `*://*.youtube.com/*` | Adds the button to video pages, knows which video is open, and reads YouTube's cookies if sharing is on. |
| `http://*/*`, `https://*/*` (optional) | Every user has their own YTarr server at their own address, so it can't be listed ahead of time. When connecting, the extension asks for that one address only. |

**Remote code:** none.

**Data collected:** tick *authentication information* (the cookies and the server token) and *web
history* (the IDs of YouTube videos opened). The three certifications (not sold, not used for
unrelated purposes, not used for credit) are true.

## Notes for reviewers

Reviewers need a server to try it on. Run a demo YTarr with a throwaway account, and put its address,
username and password in the test instructions, with the connection steps above. Don't give them an
account on a real library.
