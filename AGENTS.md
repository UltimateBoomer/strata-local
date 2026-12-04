# Notes for agents

- This repository is the local deployment of our PolyStrata fork (the image recipe, configs and scripts); the fork's
  source is a separate checkout, `../PolyStrata` by default (`STRATA_SRC`), on its `inkling-amd` branch. The image is
  built from that checkout's working tree, so an uncommitted change to the engines or the server there is what
  `make up` deploys.
- `config/` is not read by the server as it is: `scripts/run_configs.py` turns it into one PolyStrata run config per
  model at each start (`serve.py`). Test a model change with long prompts too: a prompt-reading fault can leave short
  prompts working.
- Shut down the deployment before performing any build: an image build here, or a build of the fork's engine for
  testing. It runs on this machine (pc26) either as the compose server (`make down`, back with `make up`) or as the
  Quadlet unit (`systemctl --user stop strata-local-server`, back with `systemctl --user start strata-local-server`);
  check which with `podman ps` and `systemctl --user status strata-local-server`.
- `CONTAINER_CONNECTION` (README: Remote host) points `make`, `podman` and `podman compose` at another machine.
  It is not exported by default, but `.env` (gitignored) sets this machine's deployment values — the connection,
  `DEPLOY_ADDRESS`, `STRATA_BIND_ADDRESS`, `HIP_ARCHITECTURES` — and `make` reads that file (`-include .env`, with
  `MAKEFLAGS += -e` so a real environment variable or a `make VAR=...` still wins). The scripts you run by hand read
  the same file through `scripts/deploy-env.sh`; the container never sees it. To aim at the local Podman instead, run
  `make VAR=` with the empty value (`make up CONTAINER_CONNECTION=`).
