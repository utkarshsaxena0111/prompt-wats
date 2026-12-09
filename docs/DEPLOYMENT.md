# Deployment checklist

> Historical deployment guidance. Do not deploy the integrated candidate until its frontend, container and proxy-boundary gates have been approved. The Docker entrypoint now uses `--no-proxy-headers`; verify actual peer addresses and rate-limit behavior on authorized infrastructure before enabling any proxy trust.

## Recommended quick deployment: Render Blueprint

1. Create a **public** GitHub repository for this project.
2. Upload/extract the project contents and commit them on one branch (for example `main`). Keep `.git`, `.venv`, `node_modules`, `web/dist`, caches and ZIP archives out of the repository.
3. In Render, select **New → Blueprint**, connect the repository, and apply the included `render.yaml`.
4. Wait for the Docker build and deployment. The service health check is `/health`.
5. Open the Render service URL and run the default 4-facility / 3-medicine / 14-day scenario.
6. Verify the displayed planner status is `multiperiod_optimal` or `multiperiod_incumbent`; check that the plan is FEFO replay- and donor-certified. Test assistant, transfer rejection and re-optimization.

## Local checks before submission

```bash
python -m pytest -q
python -m compileall -q src tests
python scripts/benchmark.py --seeds 1 --facilities 3 --medicines 2 --horizon 14 --out reports/v7.4-benchmark-9.csv
```

If Docker and npm are available:

```bash
cd web
npm ci
npm run build
cd ..
docker build -t medsupply-intelligence .
docker run --rm -p 8000:10000 medsupply-intelligence
```

Open `http://localhost:8000`; verify `http://localhost:8000/health` returns `{"status":"ok"}`.

## Deployment caveats

- This workspace did not have Docker available, and npm dependency installation timed out. A successful frontend build and container build are therefore not claimed here.
- A hosted deployment requires the project owner's GitHub and Render accounts. No hosted URL is claimed until the owner completes those steps.
- Scenario state is in process memory. Use one service instance for the hackathon demo; restarts clear sessions.
- This is a simulated decision-support demonstrator, not a clinical production system. Do not enter patient-identifiable data.
