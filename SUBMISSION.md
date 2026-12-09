# Submission checklist

1. `git init && git add . && git commit -m "MedSupply Intelligence v7.6.0"`; push to a **public** repo with exactly **one branch** (`main`). Confirm repo size < 10 MB (`du -sh --exclude=node_modules --exclude=.git .`; about 0.5 MB).
2. Deploy: see "Deploying to Google Cloud Run" in README. Open `<url>/health` and `<url>/` to confirm.
3. Fill the form: Challenge, GitHub URL, Cloud Run URL, LinkedIn post URL.
4. Do a dry run on the deployed URL first: Run scenario, reject a transfer, ask the assistant.
