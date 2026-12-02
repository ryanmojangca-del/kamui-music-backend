# KAMUI experimental music backend

This is a **prototype**, not a verified fix. The existing Music interface is preserved using the included patched `kamuimusic` module. The `/api/play` endpoint returns a link to `/api/audio`, which tries to retrieve a YouTube video with yt-dlp and convert it to MP3. Search still uses the original proxy's working `/api/search`, so search is not independent of the old service. No original proxy backend source was available.

**Limitations:** Cloud IP addresses can be blocked, audio URLs or extractors can break, requests can time out, and no successful Vercel or in-game test has been performed. Only videos with known duration of at most 4 minutes are accepted, at 96 kbps, to stay within Vercel response limits. Some videos may still fail. Use only content you have permission to download, and comply with the relevant service terms. YouTube API policies place additional restrictions on YouTube API clients: https://developers.google.com/youtube/terms/developer-policies

**Security and costs:** This service performs a download and conversion on your Vercel account. Calls use a shared key; that key exists in your running client and can be copied by anyone who has your main script. The key is a basic deterrent, not strong access control or rate limiting. Do not share the configured main script. Monitor usage, and disable or remove the project if you notice abuse. Avoid putting the key in GitHub or chat. Vercel may impose plan limits or charges. Never upload browser cookies, YouTube passwords, or access tokens to this repository.

## 1. Upload the code to GitHub

1. Create a new **public** GitHub repository (for example, `kamui-music-backend`). A public repository lets the original script load your `kamuimusic` file by raw URL. Do not include your API key in this repository.
2. Upload everything from this folder, preserving the `api` folder. Your repository root must contain:

```
api/audio.py
api/play.py
api/search.py
kamuimusic
requirements.txt
vercel.json
README.md
```

3. Commit the files. Once uploaded, the raw module URL will look like `https://raw.githubusercontent.com/YOUR_USER/YOUR_REPO/main/kamuimusic`. If your branch is not `main`, use its actual branch name. Open the raw URL and verify you see Lua code, not an error.

## 2. Deploy to Vercel

1. On Vercel choose **Add New → Project**, connect GitHub and import your new repository. Leave the framework preset as **Other** if prompted.
2. Under environment variables add `KAMUI_API_KEY` with a long random value that you generate and keep private. Apply it to Production. You can set `PUBLIC_BASE_URL` after the first deploy.
3. Deploy. Copy the HTTPS **production URL** that Vercel gives you, without a trailing `/`.
4. In Project → Settings → Environment Variables, set `PUBLIC_BASE_URL` to that production URL, for example `https://YOUR-PROJECT.vercel.app`, with no path or trailing slash. Confirm `KAMUI_API_KEY` is also set for Production. Redeploy to apply both variables.
5. If Vercel reports a function-duration or deployment error, check the project logs and plan limits. The `api/audio.py` function requests a 70-second maximum. This package has not been deployed or tested on Vercel.

Vercel Python `/api` routing documentation: https://vercel.com/docs/functions/runtimes/python/api-directory

## 3. Point your main KAMUI script at it

Open the original `kamui_with_borders_toggle_perf.lua` in a text editor. Immediately before `_G.KAMUI_Modules = {`, insert:

```lua
_G.KAMUI_MusicApiUrl = 'https://YOUR-PROJECT.vercel.app'
_G.KAMUI_MusicApiKey = 'YOUR_PRIVATE_KEY'
```

Replace both placeholders with your production URL and the *same* key configured in Vercel. Keep this configured main file private. Then, inside `_G.KAMUI_Modules`, change only the `Music =` URL to the raw GitHub URL for the included `kamuimusic` file. Save the main script and run it as usual. The module is still downloaded when opening the Music tab; this package does not automatically alter your existing GitHub files.

## 4. Test

- Open Music → YouTube Search, search for a short video you have permission to use, select it and press Download.
- If search fails, the old search proxy might be down; this prototype reuses it.
- If download fails, in Vercel open the project → Logs or Functions and check `api/audio`. Common failure categories include upstream YouTube blocking, extraction errors, timeouts, conversion errors, or duration/response-size limits. The UI may only display the HTTP status.
- If you see 403, check that both keys match and are applied to Production; then redeploy after changing environment variables.
- If `/api/play` reports configuration failure, ensure `PUBLIC_BASE_URL` is set to the exact HTTPS production origin and redeploy.
- If the download succeeds, test playback in-game; conversion success alone does not guarantee Roblox or your executor will accept the file.

Never paste keys or sensitive logs into chat. Redact them first.
