# Live updates – one-page setup (for the owner, no coding needed)

**What this does.** When you start a NEW career, the game downloads one small file (about 0.4 MB, `live-pack.json`) with the latest
managers, club moves and positions from Wikipedia. A robot on GitHub rebuilds that file every week, so nobody has to run anything.
If the phone is offline, the file is broken or the site is down, the game quietly uses the update built into the app (or, failing that,
the data installed with the app). Existing saves are never changed. The New career screen shows one line such as
*"Squad data: 4 Dec 2026 · downloaded online just now"*, or *"· built into the app"*, or *"· installed database (no update used)"*.

**What it costs.** Nothing. GitHub is free for this. No credit card, no paid service, no football API key.

## What you need
- A free GitHub account (https://github.com/signup). Your GitHub user name becomes part of the address.
- About 20 minutes once. After that it runs by itself.

## Setup (once)
1. **Make the account** on github.com and verify the e-mail.
2. **Make a repository**: "New repository", name it `hfm-live-pack`, choose **Public** (free Pages hosting needs public), leave "Add a README" unticked.
3. **Put the files in.** Two ways:
   - *Easiest:* tell the assistant your GitHub user name and sign in once when it asks (it shows a short code that you type on github.com).
     It then uploads the folder `hfm-live-pack-repo` for you. (It will ask your OK before doing anything on your account.)
   - *By hand, from a computer:* open the new repository, "uploading an existing file", and drag in everything inside `hfm-live-pack-repo`
     **including the hidden `.github` folder**. Click "Commit changes".
   Only this small folder is uploaded (6 MB). Never the whole game folder, and never the signing key.
4. **Turn on the web page:** repository → Settings → Pages → *Build and deployment* → Source: **GitHub Actions**.
5. **Start the first build:** repository → Actions → "Rebuild live data pack" → Run workflow. Wait about 10–20 minutes for a green tick.
   If it shows red, open it and send the assistant a screenshot; the previous file (if any) stays online.
6. **Check it:** open `https://<your-user-name>.github.io/hfm-live-pack/live-pack.json` in a browser. You should see a long line of text starting with `{"kind":"hfm-live-pack"`.
7. **Tell the assistant that address.** It puts it into the game (`FM.LIVE_URL` at the top of `www/js/live180.js`) and makes ONE new install of the game.
   From that install on, every new career downloads the newest file. Until then the app uses only its built-in update.

## After setup
- A new file is built **every Monday** (about 05:00 in Lagos). You can also press "Run workflow" any time to get fresh data now.
- GitHub adds a one-line "Weekly pack build" entry to the repository each time. That is normal: it stops GitHub from switching the schedule off after 60 quiet days.
- If a weekly build fails (Wikipedia down, odd data), nothing is replaced. GitHub e-mails you; pressing "Run workflow" again usually fixes it.
- The file only updates clubs and players already in the game. New leagues need a new database in a new app version (the assistant then refreshes the folder and uploads it again).
  Older installed apps keep working with newer files: they skip anything about clubs they do not have.

## Things you should know
- **Public repository.** Anyone can see the files in it, including a trimmed player list (names, clubs, positions, birth dates; no ratings) and the EA ratings file the game already uses for brand-new players. The published pack also contains ratings for those new players. If you are not comfortable with that, say so before step 2.
- **No password or key is stored anywhere.** The weekly robot uses GitHub's own built-in permission.
- **Other free hosts** work with the same file: Cloudflare Pages, Netlify (both need their own free account and are set up differently), or the "raw" link of a GitHub repository (`https://raw.githubusercontent.com/<user>/hfm-live-pack/main/live-pack.json`; no Pages step, but updates show up a few minutes late). GitHub Pages is the recommended one because the weekly robot is already written for it.
- If you stop using it, delete the repository; the game keeps working from its built-in update.

## For the assistant (technical notes)
- Builder: `scripts/build_live_pack.py` (`--fresh --out FILE --log-dir DIR`, env `HFM_CONTACT` for the User-Agent, `HFM_CACHE`); it exits with code 2 and writes nothing if the result looks wrong.
- Validator: `node scripts/validate_live_pack.js pack.json db.json live180.js` runs the app's own `check` + `merge`.
- Make or refresh the upload folder: `python3 scripts/make_pack_repo.py` → `../hfm-live-pack-repo` (trimmed db, builder, validator, live180.js, workflow). Re-run it after any database or live180.js change, then re-upload.
- Compatibility: `scripts/live_pack_compat.json` `minDb` = oldest installed `db.meta.built` a pack must support; the pack also lists all club ids (`clubIds`). The app accepts newer database builds and drops records for clubs it lacks; unknown ids or a pack older than the installed database are rejected. Each move carries `f` (club in the builder's database) and is skipped when the installed database disagrees.
- A pack's `dataAsOf` must not be older than the installed database's `meta.built`, so after changing the database, rebuild the pack the same day or later.
- App side: both the hosted and the built-in pack are checked and the newer valid one is used; 12 s download limit, 8 MB size cap, cache-busting `?cb=` query, `https` addresses only.
