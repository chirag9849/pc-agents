# Your own agents site

This guide puts a copy of the homepage and the agent pages on your own Cloudflare account, so you can open them
from your phone. It is optional: the agents work without it.

What you get:
- An address like `https://my-agents.<your-account>.workers.dev`.
- Visitors see masked copies: titles, names and amounts are blurred.
- You sign in with your own password to see the details and to tap actions (done, snooze, mute, note).
- Phone pings through the free ntfy app, if you subscribe to the topic it prints.

Nothing goes to the author or to anyone else. The site lives only in your Cloudflare account.

## What you need
- The agents installed and running on your PC (see the README). The site shows what they write.
- Python 3.12 or newer, with the Guardian's virtual environment made (the publisher uses its packages).
- Node.js 20 or newer, with `npm` and `npx` (https://nodejs.org).
- A free Cloudflare account (https://dash.cloudflare.com/sign-up). The free plan is enough: one Worker, one
  Durable Object and a cron every 10 minutes.
- A password of 10 to 200 characters for the site.

## Set it up
From the repo folder, on Windows:
```
cd _shared\cloud
"..\..\Outlook and Tasks Guardian skill\.venv\Scripts\python" deploy_friend.py --plan
"..\..\Outlook and Tasks Guardian skill\.venv\Scripts\python" deploy_friend.py
```
On Linux or macOS, use `../../Outlook and Tasks Guardian skill/.venv/bin/python`.

`--plan` prints the 13 steps and runs none of them. The second line asks for a site name (lower case letters,
digits and dashes, for example `my-agents`) and a password, then:
1. checks Node.js and npx;
2. installs Cloudflare's `wrangler` tool in this folder (`npm install`);
3. runs `npx wrangler login`: your browser opens and you approve;
4. checks the sign-in (`npx wrangler whoami`);
5. writes `wrangler.toml` from `wrangler.toml.example` with your site name;
6. builds the pages (`build.py` makes `public/`);
7. deploys the Worker (`npx wrangler deploy`);
8. sets three secrets on the Worker: `PUSH_TOKEN` (random), `SITE_PASSWORD` (yours) and `NTFY_TOPIC` (random);
9. writes `secret.json` next to `publisher.py` (your site's address and push token; git-ignored, never leaves your PC);
10. sends a first update (`publisher.py --once`);
11. prints the address and the ntfy topic.

Success looks like this: the last lines show your `https://...workers.dev` address, and opening it shows the
homepage with your agents' cards.

## Keep it up to date
The publisher pushes new ledger lines every few seconds and each agent's state every ten seconds, while it runs:
```
"..\..\Outlook and Tasks Guardian skill\.venv\Scripts\python" publisher.py
```
To start it hidden at every sign-in on Windows:
```
powershell -ExecutionPolicy Bypass -File install_publisher.ps1
```
After you change the site's pages or `src/index.js`, run `build.py` and `npx wrangler deploy` again.
Running `deploy_friend.py` again keeps your token and topic and asks for the password again.

## Phone pings
Install the free ntfy app and subscribe to the topic that step 11 printed. Anyone who knows the topic can read it,
so keep it to yourself.

## If something goes wrong
- "Node.js 20 or newer is needed": install Node.js, open a new terminal, run it again.
- The browser sign-in did not finish: run `npx wrangler login` in this folder, then `deploy_friend.py` again.
- The site name is taken on your account: pick another name.
- The homepage is empty: the agents or the publisher are not running. Run `publisher.py --once` and read its output.
- Some networks block `*.workers.dev`. Then open the site from another network, or add a custom domain to the
  Worker in your Cloudflare dashboard.

## Remove it
1. `Unregister-ScheduledTask -TaskName "Sub-Agents - Cloud Publisher" -Confirm:$false` (PowerShell), if you installed it.
2. Delete the Worker in your Cloudflare dashboard (Workers and Pages).
3. Delete `_shared/cloud/secret.json`.
