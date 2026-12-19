# Top 10 Ranked: Stremio / Nuvio addon

Global streaming Top 10 movies and series, **today** and **this week**, with numbered 1-10 posters.

**Install:** use the private link you were given (it ends in `/manifest.json`).

- **Source:** FlixPatrol's worldwide charts (the same source TOP Streaming and TOP X use). Every platform's Top 10 (Netflix, Prime Video, Disney+, HBO Max, Apple TV+, Paramount+ and more) is combined with points (#1 = 10 ... #10 = 1) into one global order.
- **Today** refreshes every 3 hours. **This week** is the last full Monday-Sunday week and changes every Monday.
- Every update re-renders the posters with their new rank. The poster links include the chart date, so apps load the new numbers.
- **Backup:** add a repository secret `TMDB_API_KEY` (Settings → Secrets and variables → Actions) to fall back to TMDB trending if FlixPatrol is unavailable.
