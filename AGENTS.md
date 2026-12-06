# Macro Monitor

- Preserve the existing public dashboard and feeds; work on a separate branch/worktree. Do not publish, merge into main, spend money or expose credentials without explicit permission.
- Keep observations, publication times, retrieval times, model outputs and provider coverage distinct. Never invent financial data or turn OI/prints into observed dealer positions.
- Use existing collectors and UTC timestamps; retain last dated valid observation on failure. Respect provider licensing and quotas. No trading execution.
- Run related tests, snapshot validation and actual browser checks when changing UI. Record limitations and distinguish fixtures from live results.
- Do not touch unrelated projects in this repository. Use source-refresh groups and cache instead of repeatedly collecting all sources.
