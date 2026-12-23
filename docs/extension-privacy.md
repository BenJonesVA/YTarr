# YTarr browser extension: privacy policy

The YTarr extension connects your browser to a YTarr server: software that you, or someone you
know, runs. The extension's developer does not run that server and receives none of your data.

## What it handles

- **The videos you open on YouTube.** The extension sends the video's ID to your YTarr server to
  show whether the server already has that video. The server doesn't store or log these checks.
- **The videos you choose to send.** The video's address goes to your YTarr server, which downloads
  it or files a request for it.
- **Your YouTube cookies.** In the Chrome Web Store version this is off until you turn it on. While
  it is on, the extension sends this browser's youtube.com cookies to your YTarr server when you
  turn it on, every 6 hours, and when you sign in or out of YouTube. They give access to your
  YouTube account. The server stores them encrypted and uses them only to read your Home feed,
  subscriptions, liked videos and history, to recommend channels to you.
- **Your connection.** The server's address and an access token are kept in the browser's extension
  storage, with the result of the last send. The browser's name (such as "Chrome") is sent to your
  server.

Copies downloaded from a YTarr server's Profile page share cookies from the start, as that page
says.

## What it doesn't do

It works on no site but YouTube, has no analytics or ads, and sends nothing to anyone except the
YTarr server you connect it to. Your data is never sold, used for advertising or credit decisions,
or transferred to anyone else. Whoever runs your YTarr server can control what it stores, so connect
only to a server you trust.

The use of information received from Google APIs and Chrome extension APIs adheres to the
[Chrome Web Store User Data Policy](https://developer.chrome.com/docs/webstore/program-policies/),
including the Limited Use requirements.

## Stopping and deleting

- **Stop sharing cookies** in the extension's settings stops sending them. Remove the copy your
  server holds on your YTarr Profile page.
- **Disconnect** cancels the extension's access to the server and clears its storage. Removing the
  extension from the browser also clears its storage.

Questions: open an issue at <https://github.com/BenJonesVA/YTarr/issues>.
