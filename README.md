# Global economic indicators

A dashboard of inflation, policy rates and unemployment for Australia, the US, the UK, China, France and Japan, plus one market ETF per country. GitHub Actions refreshes the data by itself and GitHub Pages hosts the page. No API keys are needed.

## What refreshes, and how often

| What | Source | How often |
|---|---|---|
| Inflation (AU, CN, UK, US) | OECD data API | Daily check at 21:15 UTC |
| Inflation (France, HICP) | Eurostat API | Daily |
| Unemployment (AU, FR, JP, UK, US) | OECD data API | Daily |
| Policy rates (all six) | BIS data API | Daily |
| ETF prices (EWA, SPY, EWU, MCHI, EWQ, EWJ) | Yahoo Finance, Stooq as backup | Every 30 min, 13:00–21:30 UTC, Mon–Fri |
| Japan inflation, China unemployment, estimates table | `manual.json`, edited by hand | When you edit it |

When a source fails, the page keeps the last good figures and labels them "not refreshed".

## Setup

1. Create a new **public** repository on GitHub, for example `econ-dashboard`. GitHub Pages and Actions are free for public repositories, and anyone with the address can see the page.
2. Upload `index.html`, `data.json`, `prices.json`, `manual.json`, `README.md` and the `scripts` folder with **Add file → Upload files**.
3. Add the two workflow files. Use **Add file → Create new file**, type `.github/workflows/update-data.yml` as the name, paste in the file's contents, and commit. Do the same for `.github/workflows/update-prices.yml`. (The web uploader often skips folders that start with a dot.)
4. Go to **Settings → Actions → General → Workflow permissions**, choose **Read and write permissions**, and save.
5. Go to **Settings → Pages**. Under **Build and deployment**, pick **Deploy from a branch**, then **main** and **/ (root)**, and save.
6. Open the **Actions** tab. Click **Update economic data**, then **Run workflow**. Do the same for **Update ETF prices**. Each run takes about a minute.
7. Your page is at `https://YOUR-USERNAME.github.io/econ-dashboard/`. It can take a couple of minutes to appear the first time.

## Updating the hand-kept figures

Edit `manual.json` on GitHub (the pencil icon). To add Japan's November inflation, for example, add `"2026-11": 2.4` (with the real figure) to Japan's `values`. The next daily run puts it on the page. You can also press **Run workflow** to do it straight away.

## Notes

- The US policy rate is the midpoint of the Fed's target range. France uses the ECB deposit rate. China uses the 1-year Loan Prime Rate.
- The ETFs are all listed in New York and priced in US dollars, so they also move with each currency and trade only during US hours.
- Yahoo Finance's feed is unofficial and can change without notice. If it stops, the backup gives end-of-day prices, and the price script would need updating.
- GitHub can run scheduled jobs a few minutes late when it's busy.
