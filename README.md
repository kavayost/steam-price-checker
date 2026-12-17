# Steam Price Checker

Search a game and see which region sells it for the least.

**Online:** https://kavayost.github.io/steam-price-checker/

## Files

| File | What it is |
|---|---|
| `index.html` | The page, served by GitHub Pages |
| `worker.js` | The relay that asks Steam for prices, run as a Cloudflare Worker |
| `update.py` | Saves all prices once a day |
| `.github/workflows/site.yml` | Tells GitHub when to run it and publish the site |
| `publish.cmd` | Double-click to upload your changes |

`publish.cmd` updates the page only. After changing `worker.js`, also paste it into
the Worker's code editor on Cloudflare and press Deploy.
