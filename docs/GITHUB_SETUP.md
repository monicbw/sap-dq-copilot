# Putting this project on GitHub

1. Create an account at https://github.com/signup. Use a professional username (e.g. your name), because recruiters will see it.
2. Install GitHub CLI: `winget install GitHub.cli`, then run `gh auth login` (choose GitHub.com → HTTPS → browser login).
3. Set your git identity (once):
   ```powershell
   git config --global user.name "Your Name"
   git config --global user.email "you@example.com"
   ```
4. Ask Claude Code: **"init git, commit, and create a public GitHub repo for this project"**.
5. Add a screenshot of the dashboard to the README, and pin the repo on your GitHub profile.

Before pushing, check that `data/` contains only synthetic files and `output/` is ignored (`.gitignore` already does this).
