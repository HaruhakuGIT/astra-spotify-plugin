# Music Control: setup and settings

**English** | [Русский](GUIDE.ru.md)

## Requirements

- **Astra 0.2.8 or newer**;
- **Spotify Premium** — without it, pause, seek, volume and other player commands
  do not work (search and reading work on a free account too);
- **the Spotify app** — installed and signed in to the same account. If it is
  closed, the plugin launches it itself — the **Launch Spotify automatically**
  setting (enabled by default). If Spotify is installed in a non-standard
  location, set the path in **Spotify.exe path**;
- **your own app in Spotify for Developers** — this is where the Client ID comes
  from.

## Step 1. Prepare Spotify

1. Install and launch the Spotify app.
2. Sign in to the same account you will connect to Astra.
3. Make sure the account has Premium: **Settings → Account** or
   [spotify.com/account](https://www.spotify.com/account/).

If Spotify is closed, the plugin says “Spotify is not running — open the app” —
this is a hint, not an error.

## Step 2. Get a Client ID

The Client ID is a free key by which Spotify recognises your plugin. You do not need
to know how to code: fill in one form and copy one string. The key is not secret.
The Client secret next to it is **not needed**, so do not copy it.

1. Open [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard)
   and sign in with the same account that has Premium.
2. Click **Create app**.
3. Fill in the fields:
   - **App name** — any name, for example `Astra Control`;
   - **App description** — any description, for example `Spotify control for Astra`;
   - **Redirect URI** — paste exactly this, character for character:

     ```
     http://127.0.0.1:8888/callback
     ```

   - **Which API/SDKs are you planning to use?** — check **Web API**.
4. Accept the terms and click **Save**.
5. Open the created app → **Settings**.
6. Copy the **Client ID** — a long string of letters and digits.

> Why you need your own app instead of a shared one: Spotify limits how many
> requests one key can make. With a shared key the plugin would break for everyone
> at once under load; with your own you depend on nobody.

## Step 3. Install the plugin and enter the Client ID

1. Open the Astra Workshop, find **Music Control for Astra** and click **Install**.
   If the plugin is already installed, update it to the latest version.
2. Open the settings of **Music Control for Astra**.
3. Paste the string you copied in step 2 into the **Client ID** field.
4. You can leave the other fields untouched — the defaults suit most users.

Check the **Redirect URI** field: it must contain
`http://127.0.0.1:8888/callback` — exactly as in the Spotify dashboard.
If you changed the address in the dashboard, change it here too.

You can leave **Device name** empty: the plugin finds the computer itself — first
by the Windows name, then by the “Computer” type.

## Step 4. Sign in to Spotify

1. Make sure the Spotify app is running.
2. Ask Astra: **“sign in to Spotify”**.
3. A browser window opens. Allow access.
4. The tab closes by itself, and the plugin remembers the sign-in.

If sign-in did not finish by itself (for example, another program got in the way),
Astra gives you a link. Open it, allow access, copy the full address you were
redirected to, and send it to Astra — the plugin will finish sign-in manually.

## Checking that everything works

1. **Status:** “what's the Spotify status” — the account, Premium and the device
   list should appear.
2. **Reading:** “what's playing”, “what devices”, “find the track …”.
3. **Control:** pause, next track, seek, volume — everything should be audible in
   the Spotify client.
4. **Playlists:** create a test playlist, add two tracks, remove one.
5. **Auto-launch:** close Spotify and ask it to play music — the plugin should
   open Spotify and start playback. Pause with the client closed still answers
   “Spotify is not running — open the app”.

## Plugin settings

| Setting | Purpose | Default |
|---|---|---|
| **Client ID** | identifier of your Spotify app. Required | — |
| **Redirect URI** | return address after sign-in. Must match the Spotify dashboard | `http://127.0.0.1:8888/callback` |
| **Device name** | how to find your computer among Spotify devices. Empty — auto-detect | `auto` |
| **Device ID** | exact device id. Empty — auto-detect | `auto` |
| **Default playlist** | where to add the current track when no playlist is specified | — |
| **Volume after start** | set the volume when playback starts | leave unchanged |
| **Shuffle after start** | enable shuffle on start | off |
| **Repeat after start** | `off`, `track` or `context` | leave unchanged |
| **Auto-transfer to device** | if nothing is playing, transfer playback to your computer | on |
| **Launch Spotify automatically** | if Spotify is closed, open it before playback | on |
| **Spotify.exe path** | if Spotify cannot be found automatically — specify the file or folder | auto |
| **Launch wait, sec** | how many seconds to wait for Spotify to appear in devices | 60 sec |
| **Search market** | country code (`RU`, `US`) for search. Empty — same as the account | — |
| **Search limit** | how many results to return by default, at most 10 | 10 |
| **Public playlist by default** | make new playlists visible to others | off |
| **Show in Astra's player** | show and control Spotify in Astra's music widget and Dynamic Island | on |
| **Login timeout, sec** | how long to wait for the browser response before offering manual entry | 90 sec |

You can leave **Device name** and **Device ID** empty: the plugin finds the
computer itself — first by the Windows name, then by the “Computer” type. Set them
only if you have several computers and the plugin picks the wrong one.

If Spotify is closed, the plugin finds the installed version (regular or from the
Microsoft Store), launches it and waits up to 60 seconds for the computer to
appear among the devices. This works only for commands that start music; pause
and seek do not open a closed client. If Spotify is playing on a phone or a
home audio device, the plugin does not take over the audio and does not launch
anything.

## Limitations

These are Spotify limitations, not plugin limitations:

- audio does not go through the API — the Spotify client itself plays it;
- recommendations, “Made For You”, audio features and similar artists are closed
  to new apps;
- no lyrics, podcasts, Canvas or social features;
- the API does not launch the client by itself — the plugin works around this by
  launching Spotify and waiting for the device; this only works on Windows;
- player control requires Premium;
- an app in Spotify development mode may be limited to a small number of users —
  that is enough for personal use.

## Security

Tokens are stored in Windows Credential Manager, in the
`astra-music-control/spotify` entry. Windows encrypts it for your user; it cannot
be read on another computer or under another user. Programs running under your
own Windows account can read it, as with any local storage.

Tokens are not returned in tool responses, do not get into plugin settings and are
not written to logs.

Updating from 0.3.1 or older: the sign-in moves over from the old file by itself,
no need to sign in again.

**Before removing the plugin**, tell Astra “sign out of Spotify”: this erases the
saved sign-in. Otherwise the entry stays in Credential Manager; you can delete it
there by hand.

For threat-model details and technical details, see
[`docs/TECHNICAL.md`](TECHNICAL.md).

## Troubleshooting

| Message | What to do |
|---|---|
| “Enter the Client ID in the plugin settings” | step 2, then the plugin settings |
| “You need to sign in to Spotify again” | tell Astra “sign in to Spotify” |
| “Spotify is not running — open the app” | open Spotify and sign in to the same account |
| “Spotify is not running and was not found on this computer” | install Spotify or specify the path to `Spotify.exe` in the settings |
| “Could not launch Spotify” | check the path in the settings and try opening Spotify manually |
| “Spotify is running but did not appear as a device” | wait up to a minute; if it repeats, increase **Launch wait, sec** |
| “This action requires Premium” | check your Spotify Premium subscription |
| “The Spotify request quota is used up” | your Client ID hit its limit — try later; turning off **Show in Astra's player** saves requests |
| “Too many requests to Spotify” | wait a bit and try again |
| “Spotify is not responding — check your internet connection” | check the network and try again |
| “Could not find that device” | open Spotify and make sure the client is running in the same account |
| The browser did not return a response during sign-in | port 8888 is busy — use manual link entry |
| The plugin does not load | check that the plugin is enabled in Astra settings and restart Astra |
| The browser opened but access was not granted | sign in to Spotify in the browser with the same account |
