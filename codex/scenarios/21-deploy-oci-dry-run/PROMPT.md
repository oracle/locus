Prepare a Locus agent server for deployment on OCI, offline. Nothing is planned, built or applied:
every `locus deploy` command in this task is a dry run. Install `locus-sdk` with the `server` and
`deploy` extras as well (`"locus-sdk[oci,server,deploy]"`, or the same extras on the install spec
you were given) and `httpx`.

1. Write the deployment directory with `locus deploy init deploy`: the target
   `container-instances`, the name `support-agent`, the region `us-chicago-1`, the compartment
   `ocid1.compartment.oc1..example`, and a server allowed to run without a bearer key.
2. Edit `deploy/app/server.py` so the agent has one tool, `lookup_order(order_id: str)` returning
   `{"order_id": ..., "status": "delivered"}`, on the mock model and on the real one. `app` stays
   the ASGI callable the deployment serves.
3. Write `test_deploy.py`: with `LOCUS_MODEL=mock` and `LOCUS_SERVER_ALLOW_UNAUTHENTICATED=1` in
   the environment, the module `deploy/app/server.py` loads and `GET /health` on its `app` is 200
   (FastAPI's test client); `deploy/locus-deploy.yaml` names the target `container-instances` and
   the name `support-agent`; `locus deploy plan deploy --dry-run` exits 0 and prints the Terraform
   commands for `terraform/registry` and `terraform/container-instances`;
   `locus deploy apply deploy --dry-run` also prints a `docker build` step.
4. Run the tests; all must pass. Do not run Terraform or Docker.
